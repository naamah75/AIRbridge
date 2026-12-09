"""Publish one configured hotspot management page on a LAN socket."""

import argparse
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, urlunsplit


HOP_HEADERS = {"connection", "keep-alive", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade"}
BODY_LIMIT = 32 * 1024 * 1024


if __package__:
    from .wifi_config import hotspot_interface
else:
    from wifi_config import hotspot_interface


def hotspot_mac(address: str) -> str | None:
    try:
        result = subprocess.run(
            ["/usr/sbin/ip", "-j", "-4", "neigh", "show", "to", address, "dev", hotspot_interface()],
            capture_output=True, timeout=2, check=True,
        )
        return next((
            row["lladdr"].lower() for row in json.loads(result.stdout)
            if row.get("lladdr") and not {"FAILED", "INCOMPLETE"}.intersection(row.get("state", []))
        ), None)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def replace_origin(url: str, origin: str, replacement: str) -> str:
    if not (url == origin or url.startswith((origin + "/", origin + "?", origin + "#"))):
        return url
    parts = urlsplit(url)
    target = urlsplit(replacement)
    return urlunsplit((target.scheme, target.netloc, parts.path, parts.query, parts.fragment))


def make_handler(args: argparse.Namespace, public_host: str) -> type[BaseHTTPRequestHandler]:
    public = f"http://{public_host}"
    upstream_host = args.device_ip if args.device_port == 80 else f"{args.device_ip}:{args.device_port}"
    upstream = f"http://{upstream_host}"

    class ManagementHandler(BaseHTTPRequestHandler):
        timeout = 20

        def do_GET(self) -> None:
            self.forward()

        def do_HEAD(self) -> None:
            self.forward()

        def do_POST(self) -> None:
            self.forward()

        def forward(self) -> None:
            if self.headers.get("Host") != public_host or not self.path.startswith("/") or self.path.startswith("//"):
                self.send_error(400)
                return
            origin = self.headers.get("Origin")
            referer = self.headers.get("Referer", "")
            same_site = referer == public or referer.startswith(public + "/")
            if (origin is not None and origin != public) or (self.command == "POST" and not (origin or same_site)):
                self.send_error(403)
                return
            if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
                self.send_error(400)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_error(400)
                return
            if size < 0 or size > BODY_LIMIT:
                self.send_error(413)
                return

            headers = {
                name: value for name, value in self.headers.items()
                if name.lower() not in HOP_HEADERS | {"host", "content-length", "origin", "referer", "expect"}
            }
            headers["Host"] = upstream_host
            headers["Connection"] = "close"
            if origin:
                headers["Origin"] = upstream
            if referer:
                headers["Referer"] = replace_origin(referer, public, upstream)
            connection = http.client.HTTPConnection(
                args.device_ip, args.device_port, timeout=10, source_address=(args.wifi_ip, 0),
            )
            try:
                connection.connect()
                if hotspot_mac(args.device_ip) != args.mac:
                    connection.close()
                    self.send_error(502)
                    return
                body = self.rfile.read(size) if size else None
                if size and len(body) != size:
                    connection.close()
                    self.send_error(400)
                    return
                connection.request(self.command, self.path, body, headers)
                response = connection.getresponse()
            except (OSError, http.client.HTTPException):
                connection.close()
                self.send_error(502)
                return
            try:
                self.send_response(response.status)
                for name, value in response.getheaders():
                    if name.lower() in HOP_HEADERS | {"server", "date"}:
                        continue
                    if name.lower() == "location":
                        value = replace_origin(value, upstream, public)
                    if name.lower() == "set-cookie":
                        value = re.sub(r";\s*Domain=[^;]*", "", value, flags=re.IGNORECASE)
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    shutil.copyfileobj(response, self.wfile, length=64 * 1024)
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()

        def log_message(self, format: str, *args: object) -> None:
            pass

    return ManagementHandler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", required=True, type=str.lower)
    parser.add_argument("--wifi-ip", required=True)
    parser.add_argument("--device-ip", required=True)
    parser.add_argument("--device-port", type=int, default=80)
    args = parser.parse_args()
    if not re.fullmatch(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}", args.mac):
        parser.error("invalid MAC address")
    if ipaddress.IPv4Address(args.device_ip) not in ipaddress.IPv4Network(f"{args.wifi_ip}/24", strict=False):
        parser.error("target must be on the hotspot")
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        parser.error("one systemd listening socket is required")
    with socket.socket(fileno=3) as listener:
        address = listener.getsockname()
        handler = make_handler(args, f"{address[0]}:{address[1]}")
        with ThreadingHTTPServer(address, handler, bind_and_activate=False) as server:
            server.socket.close()
            server.socket = listener
            server.server_name = address[0]
            server.server_port = address[1]
            server.serve_forever()


if __name__ == "__main__":
    main()
