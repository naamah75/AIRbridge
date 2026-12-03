import argparse
import contextlib
import http.client
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from airbridge.client_relay import make_handler


@contextlib.contextmanager
def running(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


class ClientRelayTests(unittest.TestCase):
    def test_proxy_keeps_browser_origin_binding_and_requires_matching_device(self):
        mac = "02:00:00:00:00:01"
        requests = []

        class Device(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((
                    self.headers.get("Origin"), self.headers.get("Referer"),
                    self.rfile.read(int(self.headers["Content-Length"])),
                ))
                self.send_response(303)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/login")
                self.end_headers()

            def log_message(self, format, *args):
                pass

        with running(ThreadingHTTPServer(("127.0.0.1", 0), Device)) as target_port:
            args = argparse.Namespace(mac=mac, wifi_ip="127.0.0.1", device_ip="127.0.0.1", device_port=target_port)
            proxy = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
            public = f"http://127.0.0.1:{proxy.server_port}"
            upstream = f"http://127.0.0.1:{target_port}"
            proxy.RequestHandlerClass = make_handler(args, public.removeprefix("http://"))
            with running(proxy) as proxy_port:
                cases = (
                    (mac, public, 303),
                    ("02:00:00:00:00:02", public, 502),
                    (mac, "http://foreign.test", 403),
                )
                for owner, origin, status in cases:
                    with patch("airbridge.client_relay.hotspot_mac", return_value=owner):
                        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", proxy_port, timeout=3)) as client:
                            client.request("POST", "/login", b"test", {"Origin": origin, "Referer": public + "/"})
                            with client.getresponse() as response:
                                self.assertEqual(response.status, status)
                                if status == 303:
                                    self.assertEqual(response.getheader("Location"), public + "/login")
        self.assertEqual(requests, [(upstream, upstream + "/", b"test")])
