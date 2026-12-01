import importlib.util
import ipaddress
import json
import tempfile
from unittest.mock import patch
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('build', Path(__file__).parents[1] / 'scripts/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class ConversionTests(unittest.TestCase):
    def test_jarvis_route_is_mobile_only(self):
        rules = json.loads((build.ROOT / 'source/routing.json').read_text())['rules']
        domain_sets = {line.split(',')[1] for line in rules if line.startswith('DOMAIN-SET,')}
        def fixture(url):
            return ['example.com'] if url in domain_sets else ['DOMAIN,example.com']

        with tempfile.TemporaryDirectory() as tmp, patch.object(build, 'load_set', side_effect=fixture):
            output = Path(tmp)
            build.build('test/rules', output)
            phone = (output / 'Shadowrocket.conf').read_text()
            router = (output / 'OpenClash.yaml').read_text()
        first = phone.split('[Rule]\n', 1)[1].splitlines()[0]
        self.assertEqual(first, 'IP-CIDR,192.168.8.230/32,TAILSCALE,no-resolve')
        self.assertNotIn('TAILSCALE', router)
        self.assertIn('tun-included-routes = 192.168.8.230/32', phone)
        excluded = next(x for x in phone.splitlines() if x.startswith('tun-excluded-routes ='))
        networks = [ipaddress.ip_network(x.strip()) for x in excluded.split('=', 1)[1].split(',')]
        lan = ipaddress.ip_network('192.168.0.0/16')
        jarvis = ipaddress.ip_address('192.168.8.230')
        self.assertFalse(any(jarvis in network for network in networks))
        bypass = ipaddress.collapse_addresses(n for n in networks if n.subnet_of(lan))
        self.assertEqual(sum(n.num_addresses for n in bypass), lan.num_addresses - 1)

    def test_nested_rules(self):
        source = 'AND,((PROTOCOL,UDP),(DST-PORT,19302-19309),(GEOIP,CN)),DIRECT'
        self.assertEqual(build.convert_expression(source), 'AND,((NETWORK,udp),(DST-PORT,19302-19309),(GEOIP,CN)),DIRECT')

    def test_unknown_matcher_stops_build(self):
        with self.assertRaises(ValueError):
            build.convert_expression('UNSUPPORTED,example.com,DIRECT')

    def test_cycle_stops_build(self):
        with self.assertRaises(ValueError):
            build.groups_for_mihomo(['a = select,b', 'b = select,a'])

    def test_default_and_timeout(self):
        group = build.groups_for_mihomo(['a = select,DIRECT,PROXY,policy-select-name=PROXY,timeout=5'])[1]
        self.assertEqual(group['proxies'], ['PROXY', 'DIRECT'])
        self.assertEqual(group['timeout'], 5000)

    def test_other_region_re2(self):
        groups = build.groups_for_mihomo(['US = url-test,policy-regex-filter=US|美国', 'Other = url-test,policy-regex-filter=^((?!(US|美国)).)*$'])
        self.assertNotIn('filter', groups[-1])
        self.assertIn('US|美国', groups[-1]['exclude-filter'])


if __name__ == '__main__':
    unittest.main()
