import unittest
from unittest.mock import patch

from airbridge.status_web import WifiClient, read_web_links, render_page, vendor_for_mac, wifi_clients


class StatusPageTests(unittest.TestCase):
    def test_only_associated_clients_are_listed_and_missing_ip_is_allowed(self):
        stations = (
            "Station 02:00:00:00:00:01\n\tsignal: -62 [-62] dBm\n"
            "Station 02:00:00:00:00:02\n"
        )
        neighbors = """[
            {"dst":"192.168.77.10","lladdr":"02:00:00:00:00:01","state":["REACHABLE"]},
            {"dst":"192.168.77.20","lladdr":"02:00:00:00:00:03","state":["STALE"]}
        ]"""
        self.assertEqual(
            wifi_clients(stations, neighbors, "192.168.77.10"),
            [WifiClient("ASIAIR", "192.168.77.10", -62), WifiClient("MAC locale …00:02", "IP non rilevato", None)],
        )
        self.assertIsNone(wifi_clients(None, None, "192.168.77.10"))
        self.assertEqual(wifi_clients("", neighbors, "192.168.77.10"), [])

    def test_longest_vendor_prefix_and_local_override(self):
        vendors = {"001122": "Large", "0011223": "Medium", "001122334": "Small", "021122": "Unreliable"}
        self.assertEqual(vendor_for_mac("00:11:22:33:44:55", vendors), "Small")
        self.assertEqual(vendor_for_mac("00:11:22:30:ff:ff", vendors), "Medium")
        self.assertEqual(vendor_for_mac("00:11:22:40:00:00", vendors), "Large")
        self.assertEqual(vendor_for_mac("02:11:22:33:44:55", vendors), "MAC locale")
        self.assertEqual(
            wifi_clients(
                "Station 02:11:22:33:44:55", None, "192.168.77.10",
                vendors=vendors, labels={"02:11:22:33:44:55": "Extender TP-Link"},
            ),
            [WifiClient("Extender TP-Link …44:55", "IP non rilevato", None)],
        )

    def test_status_values_are_escaped_and_page_refreshes(self):
        page = render_page([("ASIAIR", "<unknown>")], "2026-11-30 19:00:00").decode()
        self.assertIn("2026-11-30 19:00:00 UTC", page)
        self.assertIn("&lt;unknown&gt;", page)
        self.assertNotIn("<unknown>", page)
        self.assertIn('http-equiv="refresh" content="15"', page)

    def test_signal_bars_and_leds_keep_numeric_and_text_status(self):
        page = render_page(
            [("DHCP", "Attivo"), ("Stato di rete ASIAIR", "Non raggiunto via ARP")],
            "2026-12-03 20:00:00",
            [WifiClient("Telefono", "192.168.77.21", -62), WifiClient("Extender", "IP non rilevato", None)],
        ).decode()
        self.assertIn('class="led green"', page)
        self.assertIn('class="led red"', page)
        self.assertIn("Non raggiunto via ARP", page)
        self.assertIn("-62 dBm", page)
        self.assertEqual(page.count('class="bar lit"'), 3)
        self.assertEqual(page.count('class="bars"'), 1)
        self.assertNotIn("Segnale non rilevato", page)

    def test_driver_metrics_are_optional_and_keep_zero_traffic(self):
        stations = (
            "Station 02:00:00:00:00:01\n"
            "\trx bytes:\t0\n\ttx bytes:\t2048\n\ttx packets:\t12\n"
            "\ttx bitrate:\t58.5 MBit/s MCS 6\n\trx bitrate:\t1.0 MBit/s\n"
            "Station 02:00:00:00:00:02\n\tsignal:\t0 dBm\n\tsignal avg:\t-70 dBm\n"
        )
        clients = wifi_clients(stations, None, "192.168.77.10")
        self.assertIsNone(clients[0].signal_dbm)
        self.assertEqual(clients[1].signal_dbm, -70)
        page = render_page([], "2026-12-03 20:00:00", clients).decode()
        self.assertEqual(page.count('class="metrics"'), 1)
        self.assertIn("0 B", page)
        self.assertIn("2,0 KiB · 12 pacchetti", page)
        self.assertIn("58,5 Mbit/s", page)
        self.assertIn("1,0 Mbit/s", page)

    def test_device_links_only_probe_hotspot_clients(self):
        clients = [
            WifiClient("Extender", "192.168.77.33", None),
            WifiClient("Raspberry", "192.168.77.1", None),
            WifiClient("Altro", "10.0.0.1", None),
            WifiClient("Senza IPv4", "IP non rilevato", None),
        ]
        with patch("airbridge.status_web.probe_web_links", return_value=("https://192.168.77.33/",)) as probe:
            links = read_web_links(clients, "192.168.77.1")
        probe.assert_called_once()
        self.assertEqual(probe.call_args.args[:2], ("192.168.77.33", "192.168.77.1"))
        page = render_page([], "2026-12-03 20:00:00", clients, links).decode()
        self.assertIn('href="https://192.168.77.33/"', page)
        self.assertIn("percorso di rete", page)
        self.assertNotIn('href="http://10.0.0.1/"', page)
