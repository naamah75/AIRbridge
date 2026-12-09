"""HTTPS controls for local Wi-Fi settings and AIRbridge updates."""

import base64
import binascii
import html
from ipaddress import IPv4Interface, IPv4Network, ip_address
import json
import secrets
import ssl
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

if __package__:
    from .update_source import STATE_FILE, valid_revision
    from .wifi_config import configured_interface, hotspot_adapters, hotspot_interface, hotspot_name, INTERFACE_NAME, LAN_INTERFACE_FILE
else:
    from update_source import STATE_FILE, valid_revision
    from wifi_config import configured_interface, hotspot_adapters, hotspot_interface, hotspot_name, INTERFACE_NAME, LAN_INTERFACE_FILE


JOBS = {
    "/airbridge": ("airbridge-apply@airbridge.service", "Aggiorna AIRbridge"),
    "/system": ("airbridge-apply@system.service", "Aggiorna il sistema"),
}
CONFIG = Path("/etc/airbridge-update-admin")
RESULT = Path("/var/lib/airbridge-update-jobs/result.txt")
WIFI_HELPER = Path("/usr/local/lib/airbridge/hotspot_switch.py")


def ethernet_network(lan_ip: str) -> IPv4Network | None:
    interface = configured_interface(LAN_INTERFACE_FILE)
    device = ["dev", interface] if interface else []
    try:
        output = subprocess.check_output(
            ["ip", "-j", "-4", "address", "show", *device, "scope", "global"],
            timeout=3,
        )
        matches = [
            IPv4Interface(f'{item["local"]}/{item["prefixlen"]}').network
            for link in json.loads(output) for item in link["addr_info"]
            if item.get("local") == lan_ip
        ]
        return matches[0] if len(matches) == 1 else None
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return None


def available_jobs() -> set[str]:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(state, dict):
        return set()
    installed = valid_revision(str(state.get("installed_revision")))
    latest = valid_revision(str(state.get("latest_revision")))
    pending = state.get("pending_packages")
    available = set()
    if installed and latest and installed != latest:
        available.add("/airbridge")
    if type(pending) is int and pending > 0:
        available.add("/system")
    return available


def wifi_settings() -> str:
    current = hotspot_interface()
    adapters = dict(hotspot_adapters())
    current_name = adapters.pop(current, "") or hotspot_name(current)
    options = [
        f'<option value="{name}">{html.escape(label)}</option>'
        for name, label in adapters.items()
    ]
    form = (
        '<form method="post" action="/wifi"><label>Sposta hotspot su '
        '<select name="interface" required><option value="" selected disabled>Scegli un adattatore</option>'
        f'{"".join(options)}</select></label> '
        '<button type="submit">Applica</button></form>'
        '<p>Il cambio scollega per qualche istante i dispositivi sull’hotspot.</p>'
        if options and WIFI_HELPER.is_file() else '<p>Nessun altro adattatore disponibile.</p>'
    )
    return f'<h1>Impostazioni Wi-Fi</h1><p>Radio configurata: {html.escape(current_name)}</p>{form}'


def make_admin_handler(
    lan_ip: str, expected: bytes, wifi_network: IPv4Network | None,
) -> type[BaseHTTPRequestHandler]:
    host = f"{lan_ip}:8443"
    origin = f"https://{host}"

    class Handler(BaseHTTPRequestHandler):
        timeout = 8

        def authenticate(self) -> bool:
            if self.headers.get("Host") != host:
                self.send_error(400)
                return False
            scheme, _, credentials = self.headers.get("Authorization", "").partition(" ")
            try:
                decoded = base64.b64decode(credentials, validate=True)
            except (ValueError, binascii.Error):
                decoded = b""
            if scheme.lower() == "basic" and secrets.compare_digest(decoded, expected):
                return True
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="AIRbridge aggiornamenti"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        def do_GET(self) -> None:
            if self.path in {"/wifi", "/wifi?salvato"}:
                if not self.allow_wifi():
                    return
                message = "<p>Adattatore aggiornato.</p>" if self.path.endswith("?salvato") else ""
                self.send_page("Impostazioni Wi-Fi", message + wifi_settings())
                return
            if not self.authenticate():
                return
            if self.path not in {"/", "/?avviato"}:
                self.send_error(404)
                return
            available = available_jobs()
            actions = "".join(
                f'<form method="post" action="{path}"><button>{label}</button></form>'
                for path, (_, label) in JOBS.items() if path in available
            )
            try:
                progress = RESULT.read_text(encoding="utf-8").strip()
            except OSError:
                progress = ""
            message = "Richiesta inviata. Ricarica la pagina per verificarne l’esito." if self.path.endswith("?avviato") else ""
            self.send_page(
                "Aggiornamenti",
                '<h1>Aggiornamenti AIRbridge</h1>'
                f"<p>{html.escape(message)}</p>"
                f"{actions or '<p>Nessun aggiornamento disponibile per l’installazione.</p>'}"
                f"<p>{html.escape(progress)}</p>",
            )

        def send_page(self, title: str, content: str, status: int = 200) -> None:
            body = (
                '<!doctype html><html lang="it"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>AIRbridge · {title}</title><style>body{{color-scheme:dark;'
                'background:#111c27;color:#edf5fa;font:1rem system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem}'
                'button{padding:.75rem;cursor:pointer;margin:.3rem 0}a{color:#77e9c7}</style>'
                '<nav><a href="/wifi">Impostazioni Wi-Fi</a> · <a href="/">Aggiornamenti</a></nav>'
                f"{content}"
                f'<p><a href="http://{lan_ip}:8080/">Torna alla pagina di stato</a></p></html>'
            ).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if self.path == "/wifi":
                if self.allow_wifi(require_origin=True):
                    self.apply_wifi()
                return
            if not self.authenticate():
                return
            if self.headers.get("Origin") != origin:
                self.send_error(403)
                return
            if self.path not in available_jobs():
                self.send_error(409)
                return
            unit, _ = JOBS[self.path]
            try:
                subprocess.run(
                    ["/usr/bin/sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", unit],
                    check=True, timeout=5,
                )
            except (OSError, subprocess.SubprocessError):
                self.send_error(503)
                return
            self.send_response(303)
            self.send_header("Location", "/?avviato")
            self.end_headers()

        def allow_wifi(self, *, require_origin: bool = False) -> bool:
            if (self.headers.get_all("Host") != [host] or wifi_network is None
                    or ip_address(self.client_address[0]) not in wifi_network):
                self.send_error(403)
                return False
            if require_origin and self.headers.get_all("Origin") != [origin]:
                self.send_error(403)
                return False
            return True

        def apply_wifi(self) -> None:
            lengths = self.headers.get_all("Content-Length", [])
            if (self.headers.get("Transfer-Encoding") or len(lengths) != 1
                    or not lengths[0].isascii() or not lengths[0].isdigit()
                    or len(lengths[0]) > 2 or not 1 <= int(lengths[0]) <= 64
                    or self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                self.send_error(400)
                return
            try:
                selection = parse_qs(self.rfile.read(int(lengths[0])).decode("ascii"), max_num_fields=1)
            except ValueError:
                self.send_error(400)
                return
            values = selection.get("interface", [])
            if len(values) != 1 or not INTERFACE_NAME.fullmatch(values[0]):
                self.send_error(400)
                return
            if values[0] == hotspot_interface():
                self.send_page("Impostazioni Wi-Fi", '<p>Questo adattatore è già configurato.</p>' + wifi_settings(), 409)
                return
            try:
                result = subprocess.run(
                    ["/usr/bin/sudo", "-n", str(WIFI_HELPER), values[0]],
                    capture_output=True, text=True, timeout=240, check=False,
                )
            except (OSError, subprocess.SubprocessError):
                self.send_error(503)
                return
            if result.returncode:
                message = html.escape(result.stderr.strip()[:300] or "Cambio non riuscito.")
                self.send_page("Impostazioni Wi-Fi", f'<p role="alert">{message}</p>' + wifi_settings(), 409)
                return
            self.send_response(303)
            self.send_header("Location", "/wifi?salvato")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


def main() -> None:
    lan_ip = sys.argv[1]
    expected = b"admin:" + (CONFIG / "password").read_bytes().strip()
    handler = make_admin_handler(lan_ip, expected, ethernet_network(lan_ip))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(CONFIG / "cert.pem", CONFIG / "key.pem")
    class SecureServer(ThreadingHTTPServer):
        def finish_request(self, request, client_address) -> None:
            request.settimeout(8)
            with context.wrap_socket(request, server_side=True) as secure:
                super().finish_request(secure, client_address)

    with SecureServer((lan_ip, 8443), handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
