import unittest
from ipaddress import IPv4Network
from unittest.mock import patch

from airbridge.install_network import choose_lan, choose_wifi
from airbridge.update_admin import ethernet_network


def addressed(name):
    return {"ifname": name, "flags": ["UP"], "addr_info": [{"scope": "global"}]}


class InstallNetworkTests(unittest.TestCase):
    def test_prefers_wired_default_route_without_eth0(self):
        addresses = [addressed("enp2s0"), addressed("enp3s0"), addressed("wlp1s0")]
        routes = [{"dev": "wlp1s0"}, {"dev": "enp2s0"}]
        self.assertEqual(choose_lan(addresses, routes, {"wlp1s0"}), "enp2s0")
        self.assertEqual(choose_lan(addresses, routes, {"wlp1s0"}, "enp3s0"), "enp3s0")
        with self.assertRaisesRegex(ValueError, "must be up, non-wireless"):
            choose_lan(addresses, routes, {"wlp1s0"}, "wlp1s0")

    def test_reports_ambiguous_adapters_and_handles_defaultless_lan(self):
        self.assertEqual(choose_lan([addressed("enp2s0")], [], set()), "enp2s0")
        with self.assertRaisesRegex(ValueError, "--lan"):
            choose_lan([addressed("enp2s0"), addressed("enp3s0")], [], set())
        with self.assertRaisesRegex(ValueError, "--wifi"):
            choose_wifi(["wlp1s0", "wlx001122aabbcc"])
        self.assertEqual(choose_wifi(["wlp1s0", "wlx001122aabbcc"], "wlx001122aabbcc"), "wlx001122aabbcc")

    def test_admin_uses_saved_lan_and_only_matching_ipv4(self):
        addresses = b'[{"addr_info":[{"local":"192.168.10.2","prefixlen":24}]}]'
        with (
            patch("airbridge.update_admin.configured_interface", return_value="enp2s0"),
            patch("airbridge.update_admin.subprocess.check_output", return_value=addresses) as ip,
        ):
            self.assertEqual(ethernet_network("192.168.10.2"), IPv4Network("192.168.10.0/24"))
            self.assertIsNone(ethernet_network("192.168.11.2"))
        self.assertIn("enp2s0", ip.call_args.args[0])
