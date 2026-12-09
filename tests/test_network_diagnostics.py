import argparse
import http.client
import json
import unittest
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from airbridge.status_web import DIAGNOSTIC_SIZE, make_status_handler, wifi_latency, wifi_traffic


class NetworkDiagnosticTests(unittest.TestCase):
    def test_partial_loss_and_ping_timings(self):
        response = (
            "64 bytes: icmp_seq=1 time=2.0 ms\n"
            "64 bytes: icmp_seq=2 time=8.0 ms\n"
            "3 packets transmitted, 2 received, 33.3% packet loss\n"
        )
        with patch("airbridge.status_web.subprocess.run") as run:
            run.return_value.stdout = response
            self.assertEqual(wifi_latency("192.168.77.10"), {
                "sent": 3, "received": 2, "median_ms": 5.0, "max_ms": 8.0,
            })

    def test_wifi_rates_use_counter_deltas(self):
        neighbor = '[{"lladdr":"00:11:22:33:44:55"}]'
        with (
            patch("airbridge.status_web.command", return_value=neighbor),
            patch("airbridge.status_web.wifi_counters", side_effect=[(2000, 1000), (252000, 501000)]),
            patch("airbridge.status_web.monotonic", side_effect=[4, 6]),
            patch("airbridge.status_web.sleep"),
        ):
            self.assertEqual(wifi_traffic("192.168.77.10"), {"rx_mbps": 1.0, "tx_mbps": 2.0})

    def test_lan_routes_and_origin_checks(self):
        args = argparse.Namespace(lan_ip="127.0.0.1", wifi_ip="192.168.77.1", device_ip="192.168.77.10")
        with ThreadingHTTPServer(("127.0.0.1", 0), make_status_handler(args)) as server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .05})
            worker.start()
            client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            headers = {"X-AIRbridge-Diagnostic": "1"}
            try:
                client.request("GET", "/diagnostics", headers={"Accept-Language": "it-IT,en;q=0.8"})
                with client.getresponse() as response:
                    self.assertIn(b"Avvia test", response.read())
                    self.assertEqual(response.getheader("Content-Language"), "it")
                client.request("GET", "/settings?lang=en", headers={"Accept-Language": "it"})
                with client.getresponse() as response:
                    page = response.read()
                    self.assertIn(b'lang="en"', page)
                    self.assertIn(b"Interface language", page)
                    self.assertIn(b'href="/settings?lang=it"', page)
                    cookie = response.getheader("Set-Cookie").split(";")[0]
                client.request("GET", "/diagnostics", headers={"Accept-Language": "it", "Cookie": cookie})
                with client.getresponse() as response:
                    self.assertEqual(response.getheader("Content-Language"), "en")
                    page = response.read()
                    self.assertIn(b"Run test", page)
                    self.assertIn(b"Testing the LAN connection", page)
                    self.assertNotIn(b"?lang=", page)
                client.request("GET", "/diagnostics/download")
                with client.getresponse() as response:
                    self.assertEqual(response.status, 403)
                    response.read()
                client.request("GET", "/diagnostics/download", headers=headers)
                with client.getresponse() as response:
                    data = response.read()
                    self.assertEqual(len(data), DIAGNOSTIC_SIZE)
                client.request("POST", "/diagnostics/upload", body=b"small", headers={
                    **headers, "Origin": "http://example.test",
                })
                with client.getresponse() as response:
                    self.assertEqual(response.status, 403)
                    response.read()
                client.request("POST", "/diagnostics/upload", body=b"small", headers=headers)
                with client.getresponse() as response:
                    self.assertEqual(response.status, 400)
                    response.read()
                client.request("POST", "/diagnostics/upload", body=data, headers=headers)
                with client.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), b"")
                with (
                    patch("airbridge.status_web.wifi_latency", return_value=None),
                    patch("airbridge.status_web.wifi_traffic", return_value=None),
                    patch("airbridge.status_web.relay_latency", return_value=0.1),
                ):
                    client.request("GET", "/diagnostics/links", headers=headers)
                    with client.getresponse() as response:
                        self.assertEqual(json.load(response), {"wifi": None, "traffic": None, "relay_ms": 0.1})
            finally:
                client.close()
                server.shutdown()
                worker.join()
