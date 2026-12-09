from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from ipaddress import IPv4Network
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from airbridge import hotspot_switch
from airbridge.update_admin import make_admin_handler, wifi_settings


class HotspotSwitchTests(unittest.TestCase):
    def test_names_current_adaptor_and_requires_an_explicit_destination(self):
        with (
            patch("airbridge.update_admin.hotspot_interface", return_value="wlan0"),
            patch("airbridge.update_admin.hotspot_adapters", return_value=[
                ("wlan0", "Wi-Fi integrato · Broadcom"), ("wlan1", "Adattatore USB · Realtek & co."),
            ]),
            patch("airbridge.update_admin.WIFI_HELPER") as helper,
        ):
            helper.is_file.return_value = True
            page = wifi_settings()
        self.assertIn("Radio configurata: Wi-Fi integrato · Broadcom", page)
        self.assertNotIn('value="wlan0"', page)
        self.assertIn('value="" selected disabled', page)
        self.assertIn('value="wlan1">Adattatore USB · Realtek &amp; co.', page)

    def test_wifi_needs_lan_and_same_origin_but_updates_still_need_password(self):
        body = "interface=wlan1"
        origin = "https://127.0.0.1:8443"
        host = {"Host": "127.0.0.1:8443"}
        form = {**host, "Content-Type": "application/x-www-form-urlencoded"}
        for network, allowed in [("127.0.0.0/8", True), ("192.168.10.0/24", False)]:
            with self.subTest(network=network):
                handler = make_admin_handler("127.0.0.1", b"admin:test-secret", IPv4Network(network))
                with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
                    worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .05})
                    worker.start()
                    try:
                        with (
                            patch("airbridge.update_admin.wifi_settings", return_value="<h1>Wi-Fi</h1>"),
                            patch("airbridge.update_admin.hotspot_interface", return_value="wlan0"),
                            patch("airbridge.update_admin.subprocess.run") as command,
                        ):
                            command.return_value.returncode = 0
                            cases = [
                                ("GET", "/wifi", None, host, 200 if allowed else 403),
                                ("GET", "/wifi?lang=it", None, host, 200 if allowed else 403),
                                ("GET", "/wifi", None, {"Host": "external.test"}, 403),
                                ("GET", "/", None, host, 401),
                                ("POST", "/system", None, {**host, "Origin": origin}, 401),
                                ("POST", "/wifi", body, form, 403),
                                ("POST", "/wifi", body, {**form, "Origin": "https://external.test"}, 403),
                                ("POST", "/wifi", "interface=wlan0", {**form, "Origin": origin}, 409 if allowed else 403),
                                ("POST", "/wifi", body, {**form, "Origin": origin}, 303 if allowed else 403),
                            ]
                            for method, path, payload, headers, expected in cases:
                                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                                try:
                                    connection.request(method, path, body=payload, headers=headers)
                                    with connection.getresponse() as response:
                                        self.assertEqual(response.status, expected)
                                        if expected == 303:
                                            self.assertEqual(response.getheader("Location"), "/wifi?salvato")
                                            self.assertEqual(response.getheader("Content-Length"), "0")
                                        page = response.read()
                                        if expected == 200:
                                            language = "it" if "lang=it" in path else "en"
                                            self.assertEqual(response.getheader("Content-Language"), language)
                                            self.assertIn(("Impostazioni Wi-Fi" if language == "it" else "Wi-Fi settings").encode(), page)
                                finally:
                                    connection.close()
                            self.assertEqual(command.call_count, int(allowed))
                    finally:
                        server.shutdown()
                        worker.join()

    def test_switch_updates_bound_services_and_rolls_back_on_activation_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail), TemporaryDirectory() as temporary:
                root = Path(temporary)
                dhcp, firewall, setting = (root / name for name in ("dhcp", "firewall", "setting"))
                dhcp.write_text("interface=wlan0\n", encoding="utf-8")
                firewall.write_text('iifname "wlan0" oifname "eth0"\n', encoding="utf-8")
                profile, active = "wlan0", "wlan0"

                def nmcli(*args, **kwargs):
                    nonlocal profile, active
                    if args[1] == "connection.interface-name":
                        return profile
                    if args[1] == "GENERAL.CONNECTION":
                        return "airbridge-hotspot" if args[-1] == active else "--"
                    if "show" in args:
                        raise subprocess.CalledProcessError(1, args)
                    if "connection.interface-name" in args:
                        profile = args[-1]
                    elif "down" in args:
                        active = ""
                    elif "up" in args:
                        if fail and args[-1] == "wlan1":
                            raise subprocess.CalledProcessError(1, args)
                        active = args[-1]
                    return ""

                with (
                    patch.multiple(hotspot_switch, DHCP=dhcp, FIREWALL=firewall, INTERFACE_FILE=setting),
                    patch.object(hotspot_switch, "hotspot_adapters", return_value=[("wlan1", "USB")]),
                    patch.object(hotspot_switch, "nmcli", side_effect=nmcli),
                    patch.object(hotspot_switch, "systemctl", return_value=True) as services,
                    patch.object(hotspot_switch.subprocess, "check_output",
                                 return_value=b'[{"addr_info":[{"local":"192.168.77.1","prefixlen":24}]}]'),
                ):
                    if fail:
                        with self.assertRaisesRegex(ValueError, "radio precedente"):
                            hotspot_switch.switch("wlan1")
                    else:
                        hotspot_switch.switch("wlan1")
                expected = "wlan0" if fail else "wlan1"
                self.assertEqual((profile, active), (expected, expected))
                self.assertEqual(dhcp.read_text(encoding="utf-8"), f"interface={expected}\n")
                self.assertEqual(firewall.read_text(encoding="utf-8"), f'iifname "{expected}" oifname "eth0"\n')
                self.assertEqual(setting.exists(), not fail)
                services.assert_any_call("restart", hotspot_switch.DHCP_SERVICE)
