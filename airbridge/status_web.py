"""A local, read-only status page for the Raspberry Pi bridge."""

import argparse
import html
import json
import subprocess
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def command(*args: str) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read_status(lan_ip: str, wifi_ip: str, device_ip: str) -> list[tuple[str, str]]:
    units = {
        "DHCP": "airbridge-dhcp.service",
        "Relay TCP": "airbridge-tcp@4700.socket",
        "Discovery": "airbridge-discovery.service",
        "Accesso Internet ASIAIR": "airbridge-internet.service",
    }
    labels = {"active": "Attivo", "inactive": "Disattivato", "failed": "Errore", "activating": "Avvio"}
    rows = [
        ("Ethernet", lan_ip),
        ("Hotspot AIRbridge", wifi_ip),
        ("Indirizzo ASIAIR", device_ip),
    ]
    for label, unit in units.items():
        rows.append((label, labels.get(command("systemctl", "is-active", unit), "Stato non disponibile")))
    try:
        neighbors = json.loads(command("ip", "-j", "-4", "neigh", "show", "to", device_ip, "dev", "wlan0"))
        state = next((entry["state"] for entry in neighbors if entry.get("state")), [])
    except (ValueError, TypeError):
        state = []
    rows.append(("Stato di rete ASIAIR", ", ".join(state) or "Nessun contatto recente"))
    try:
        seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
        days, remaining = divmod(seconds, 86400)
        hours, remaining = divmod(remaining, 3600)
        rows.append(("Raspberry acceso da", f"{days} g {hours} h {remaining // 60} min"))
    except (OSError, ValueError, IndexError):
        pass
    return rows


def render_page(rows: list[tuple[str, str]], observed_at: str) -> bytes:
    items = "".join(
        f"<div><dt>{html.escape(label)}</dt><dd>{html.escape(value)}</dd></div>"
        for label, value in rows
    )
    return f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="15">
<title>AIRbridge</title>
<style>
:root{{color-scheme:dark;font:16px system-ui,sans-serif;background:#101820;color:#edf3f8}}
body{{margin:0}}main{{max-width:42rem;margin:4rem auto;padding:0 1.2rem}}
h1{{font-size:clamp(2rem,7vw,3.5rem);margin:0 0 .3rem;color:#a9e3dc}}
p{{margin:0 0 1.5rem;color:#bfccd7}}dl{{margin:0;border-top:1px solid #40505f}}
dl div{{display:flex;justify-content:space-between;gap:1rem;padding:.8rem .15rem;border-bottom:1px solid #40505f}}
dt{{color:#c6d5df}}dd{{margin:0;text-align:right;font-variant-numeric:tabular-nums}}
</style></head><body><main>
<h1>AIRbridge</h1><p>Aggiornato alle {html.escape(observed_at)} UTC</p><dl>{items}</dl>
</main></body></html>""".encode()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan-ip", required=True)
    parser.add_argument("--wifi-ip", required=True)
    parser.add_argument("--device-ip", required=True)
    args = parser.parse_args()

    class StatusHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/":
                self.send_error(404)
                return
            stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
            payload = render_page(read_status(args.lan_ip, args.wifi_ip, args.device_ip), stamp)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer((args.lan_ip, 8080), StatusHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
