"""HTTPS controls for the two fixed AIRbridge update jobs."""

import base64
import binascii
import html
import json
import secrets
import ssl
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from .update_source import STATE_FILE, valid_revision
else:
    from update_source import STATE_FILE, valid_revision


JOBS = {
    "/airbridge": ("airbridge-apply@airbridge.service", "Aggiorna AIRbridge"),
    "/system": ("airbridge-apply@system.service", "Aggiorna il sistema"),
}
CONFIG = Path("/etc/airbridge-update-admin")
RESULT = Path("/var/lib/airbridge-update-jobs/result.txt")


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


def main() -> None:
    lan_ip = sys.argv[1]
    host = f"{lan_ip}:8443"
    origin = f"https://{host}"
    expected = b"admin:" + (CONFIG / "password").read_bytes().strip()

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
            body = (
                '<!doctype html><html lang="it"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>AIRbridge · Aggiornamenti</title><style>body{color-scheme:dark;'
                'background:#111c27;color:#edf5fa;font:1rem system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem}'
                'button{padding:.75rem;cursor:pointer;margin:.3rem 0}a{color:#77e9c7}</style>'
                '<h1>Aggiornamenti AIRbridge</h1>'
                f"<p>{html.escape(message)}</p>"
                f"{actions or '<p>Nessun aggiornamento disponibile per l’installazione.</p>'}"
                f"<p>{html.escape(progress)}</p>"
                f'<p><a href="http://{lan_ip}:8080/">Torna alla pagina di stato</a></p></html>'
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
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

        def log_message(self, format: str, *args: object) -> None:
            pass

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(CONFIG / "cert.pem", CONFIG / "key.pem")
    class SecureServer(ThreadingHTTPServer):
        def finish_request(self, request, client_address) -> None:
            request.settimeout(8)
            with context.wrap_socket(request, server_side=True) as secure:
                super().finish_request(secure, client_address)

    with SecureServer((lan_ip, 8443), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
