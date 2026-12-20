import unittest
from io import BytesIO
from unittest.mock import patch

from airbridge.status_web import (
    ClientWebRelay, CpuUsage, SystemUsage, WifiClient, aircockpit_url, configured_aircockpit_url,
    discover_aircockpit, memory_usage, read_client_web_relays, render_page, render_settings, vendor_for_mac, wifi_clients,
)
from airbridge.update_source import latest_revision
from airbridge.update_admin import available_jobs


class StatusPageTests(unittest.TestCase):
    def test_update_actions_need_known_installed_version_or_pending_packages(self):
        state = '{"installed_revision":null,"latest_revision":"' + "a" * 40 + '","pending_packages":14}'
        with patch("pathlib.Path.read_text", return_value=state):
            self.assertEqual(available_jobs(), {"/system"})
        with patch("pathlib.Path.read_text", return_value=state.replace("null", '"' + "b" * 40 + '"')):
            self.assertEqual(available_jobs(), {"/airbridge", "/system"})

    def test_latest_revision_uses_first_commit_in_atom_feed(self):
        atom = (
            '<feed xmlns="http://www.w3.org/2005/Atom"><id>repository</id>'
            f'<entry><id>tag:github.com,2008:Grit::Commit/{"a" * 40}</id></entry>'
            f'<entry><id>tag:github.com,2008:Grit::Commit/{"b" * 40}</id></entry>'
            '</feed>'
        )
        with patch("airbridge.update_source.urlopen", return_value=BytesIO(atom.encode())):
            self.assertEqual(latest_revision(), "a" * 40)
        with patch("airbridge.update_source.urlopen", return_value=BytesIO(b"unavailable")):
            self.assertIsNone(latest_revision())

    def test_update_panel_keeps_unavailable_and_zero_distinct(self):
        unknown = render_page([], "", updates={"pending_packages": None, "latest_revision": "a" * 40}).decode()
        self.assertIn("versione installata non registrata", unknown)
        self.assertIn("Controllo APT non disponibile", unknown)
        available = render_page([], "", updates={
            "pending_packages": 0, "installed_revision": "b" * 40, "latest_revision": "a" * 40,
        }).decode()
        self.assertIn("Aggiornamento disponibile", available)
        self.assertIn("Nessun pacchetto aggiornabile", available)

    def test_local_build_is_labelled_with_public_base_without_enabling_application_update(self):
        state = {"base_revision": "a" * 40, "latest_revision": "b" * 40, "pending_packages": 0}
        page = render_page([], "", updates=state).decode()
        self.assertIn("Versione locale · base GitHub aaaaaaa · GitHub ora a bbbbbbb", page)
        with patch("pathlib.Path.read_text", return_value='{"base_revision":"' + "a" * 40 + '","latest_revision":"' + "b" * 40 + '"}'):
            self.assertNotIn("/airbridge", available_jobs())

    def test_explicit_aircockpit_url_takes_precedence(self):
        url = "http://192.168.10.32:3002/"
        with patch("airbridge.status_web.configured_aircockpit_url", return_value=url), patch(
            "airbridge.status_web.discover_aircockpit"
        ) as browse:
            self.assertEqual(aircockpit_url("192.168.10.198"), url)
        browse.assert_not_called()
        page = render_page([], "2026-12-03 20:00:00", cockpit_url=url).decode()
        self.assertIn(f'href="{url}">Apri AIRcockpit</a>', page)
        self.assertNotIn("Apri AIRcockpit", render_page([], "").decode())

    def test_configured_cockpit_link_rejects_non_web_url_and_credentials(self):
        for value in ("javascript:alert(1)", "http://user:password@192.168.10.32/", "http://example.test:99999/"):
            with self.subTest(value=value), patch("pathlib.Path.read_text", return_value=value):
                self.assertIsNone(configured_aircockpit_url())

    def test_discovery_uses_resolved_aircockpit_on_ethernet_subnet(self):
        with patch("airbridge.status_web.command", side_effect=[
            "2: eth0 inet 192.168.10.198/24 scope global eth0",
            (
                "+;eth0;IPv4;AIRcockpit;_aircockpit._tcp;local\n"
                "=;wlan0;IPv4;Other;_aircockpit._tcp;local;other.local;192.168.10.1;3002;\n"
                "=;eth0;IPv4;Offsite;_aircockpit._tcp;local;offsite.local;192.168.11.32;3002;\n"
                "=;eth0;IPv4;Wrong;_http._tcp;local;wrong.local;192.168.10.3;3002;\n"
                "=;eth0;IPv4;AIRcockpit;_aircockpit._tcp;local;web.local;192.168.10.32;3100;"
            ),
        ]):
            self.assertEqual(discover_aircockpit("192.168.10.198", 0), "http://192.168.10.32:3100/")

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
            [WifiClient("Extender TP-Link", "IP non rilevato", None)],
        )

    def test_status_values_are_escaped_and_page_refreshes(self):
        page = render_page([("ASIAIR", "<unknown>")], "2026-11-30 19:00:00").decode()
        self.assertIn("2026-11-30 19:00:00 UTC", page)
        self.assertIn("&lt;unknown&gt;", page)
        self.assertNotIn("<unknown>", page)
        self.assertIn('http-equiv="refresh" content="15"', page)

    def test_alpaca_service_and_official_reference(self):
        page = render_page([("Relay Alpaca", "Attivo")], "", language="en").decode()
        self.assertIn("Alpaca relay", page)
        self.assertIn('class="led green" aria-hidden="true"></span>Active', page)
        self.assertIn('src="/status-assets/alpaca-logo.png"', page)
        self.assertIn("https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html", page)

    def test_wifi_link_requires_configured_settings_endpoint(self):
        admin_url = "https://127.0.0.1:8443/"
        self.assertNotIn("Impostazioni Wi-Fi", render_settings("", None, None, "it").decode())
        page = render_settings("Wi-Fi integrato", admin_url + "wifi", admin_url, "it").decode()
        self.assertIn('href="https://127.0.0.1:8443/wifi">Impostazioni Wi-Fi', page)
        self.assertIn('href="/settings?lang=en"', page)
        self.assertIn('href="https://127.0.0.1:8443/">Gestisci aggiornamenti', page)

    def test_english_status_keeps_indicators_and_localizes_update_counts(self):
        page = render_page(
            [("DHCP", "Attivo"), ("Radio hotspot", "Adattatore USB · RTL88x2bu")], "",
            updates={"pending_packages": 7}, language="en",
        ).decode()
        self.assertIn('<html lang="en">', page)
        self.assertIn('class="led green" aria-hidden="true"></span>Active', page)
        self.assertIn("USB adapter · RTL88x2bu", page)
        self.assertIn("7 package updates available", page)
        self.assertIn('href="/settings">Settings', page)
        self.assertNotIn("?lang=", page)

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

    def test_system_usage_shows_measured_cpu_and_memory_independently(self):
        memory = "MemTotal: 1048576 kB\nMemFree: 131072 kB\nMemAvailable: 786432 kB\n"
        ticks = [(100 + 100 * i, 50 + 75 * i) for i in range(11)]
        cpu = CpuUsage()
        with patch("airbridge.status_web.cpu_ticks", side_effect=[*ticks, (1200, 800), None]):
            for _ in range(10):
                cpu.sample()
            self.assertIsNone(cpu.percent)
            cpu.sample()
            self.assertEqual(cpu.percent, 25.0)
            with patch("pathlib.Path.read_text", return_value=memory):
                usage = SystemUsage(cpu.percent, memory_usage())
            cpu.sample()
            self.assertEqual(cpu.percent, 32.5)
            cpu.sample()
            self.assertIsNone(cpu.percent)

        page = render_page([], "", usage=usage).decode()
        self.assertIn('aria-label="CPU · media 10 s" max="100" value="25.0"', page)
        self.assertIn('aria-label="Memoria RAM" max="100" value="25.0"', page)
        self.assertIn("256 / 1024 MiB", page)
        page = render_page([], "", usage=usage._replace(memory=None)).decode()
        self.assertIn("<dt>Memoria RAM</dt><dd>Non disponibile</dd>", page)
        self.assertIn('aria-label="CPU · media 10 s" max="100" value="25.0"', page)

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

    def test_lan_status_shows_hotspot_address_as_plain_text(self):
        clients = [WifiClient("Extender", "192.168.77.33", None)]
        page = render_page([], "2026-12-03 20:00:00", clients).decode()
        self.assertIn('<span class="address">192.168.77.33</span>', page)
        self.assertNotRegex(page, r'href="https?://192\.168\.77\.33')

    def test_explicit_relay_renders_lan_link_and_configured_name(self):
        mac = "02:11:22:33:44:55"
        neighbors = (
            '[{"dst":"192.168.77.41","lladdr":"02:11:22:33:44:55","state":["REACHABLE"]},'
            '{"dst":"192.168.77.10","lladdr":"02:11:22:33:44:55","state":["REACHABLE"]}]'
        )
        clients = wifi_clients(
            f"Station {mac}", neighbors, "192.168.77.10",
            labels={mac: "TP-Link RE330"}, web_relays={mac: ClientWebRelay(8081, "192.168.77.41")},
        )
        page = render_page([], "", clients, lan_ip="10.0.0.198").decode()
        self.assertIn("<strong>TP-Link RE330</strong>", page)
        self.assertIn('<span class="address">192.168.77.41</span>', page)
        self.assertNotIn('<span class="address">192.168.77.10</span>', page)
        self.assertIn('href="http://10.0.0.198:8081/">Apri gestione</a>', page)
        self.assertNotIn("…44:55", page)

    def test_reads_new_and_earlier_relay_configuration(self):
        state = '{"02:11:22:33:44:55":{"port":8081,"address":"192.168.77.41"},"02:11:22:33:44:56":8082}'
        with patch("pathlib.Path.read_text", return_value=state):
            self.assertEqual(read_client_web_relays(), {
                "02:11:22:33:44:55": ClientWebRelay(8081, "192.168.77.41"),
                "02:11:22:33:44:56": ClientWebRelay(8082),
            })
