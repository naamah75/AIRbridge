"""A local, read-only status page for the Raspberry Pi bridge."""

import argparse
import csv
import html
import json
import re
import subprocess
from datetime import UTC, datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple


class WifiClient(NamedTuple):
    name: str
    address: str
    signal_dbm: int | None


SERVICE_UNITS = {
    "DHCP": "airbridge-dhcp.service",
    "Relay TCP": "airbridge-tcp@4700.socket",
    "Discovery": "airbridge-discovery.service",
    "Accesso Internet ASIAIR": "airbridge-internet.service",
}
NETWORK_STATE = "Stato di rete ASIAIR"
STATUS_COLORS = {
    "Attivo": "green", "Raggiunto via ARP": "green",
    "Avvio": "amber", "Ultimo contatto in cache": "amber", "Verifica in corso": "amber",
    "Errore": "red", "Non raggiunto via ARP": "red",
}


@lru_cache(maxsize=1)
def read_vendor_registry() -> dict[str, str]:
    vendors = {}
    directory = Path("/usr/share/ieee-data")
    for filename in ("oui.csv", "mam.csv", "oui36.csv"):
        try:
            with (directory / filename).open(encoding="utf-8-sig", errors="replace", newline="") as file:
                for row in csv.DictReader(file):
                    prefix = (row.get("Assignment") or "").strip().upper()
                    organization = (row.get("Organization Name") or "").strip()
                    if organization and re.fullmatch(r"[0-9A-F]{6,9}", prefix):
                        vendors[prefix] = organization
        except OSError:
            continue
    return vendors


def read_client_labels() -> dict[str, str]:
    try:
        labels = json.loads(Path("/etc/airbridge/client-labels.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(labels, dict):
        return {}
    return {mac.lower(): label.strip() for mac, label in labels.items() if isinstance(label, str) and label.strip()}


def vendor_for_mac(mac: str, vendors: dict[str, str]) -> str | None:
    prefix = mac.replace(":", "").upper()
    if int(prefix[:2], 16) & 2:
        return "MAC locale"
    return next((vendors[prefix[:size]] for size in (9, 7, 6) if prefix[:size] in vendors), None)


def command(*args: str, require_success: bool = False) -> str | None:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if require_success and result.returncode:
        return None
    return result.stdout.strip()


def wifi_clients(
    stations: str | None, neighbors: str | None, device_ip: str, *,
    vendors: dict[str, str] | None = None, labels: dict[str, str] | None = None,
) -> list[WifiClient] | None:
    if stations is None:
        return None
    try:
        entries = json.loads(neighbors or "[]")
    except ValueError:
        entries = []
    addresses = {}
    for entry in entries if isinstance(entries, list) else []:
        mac, address = entry.get("lladdr"), entry.get("dst")
        if mac and address and not {"FAILED", "INCOMPLETE"}.intersection(entry.get("state", [])):
            addresses[mac.lower()] = address

    clients = []
    records = re.split(r"^Station ((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\b", stations, flags=re.I | re.M)
    for mac, details in zip(records[1::2], records[2::2], strict=True):
        address = addresses.get(mac.lower())
        if address == device_ip:
            name = "ASIAIR"
        else:
            label = (labels or {}).get(mac.lower()) or vendor_for_mac(mac, vendors or {}) or "Dispositivo Wi-Fi"
            name = f"{label} …{mac[-5:]}"
        signal = re.search(r"^\s*signal(?: avg)?:\s*(-\d+)\b", details, re.M)
        clients.append(WifiClient(name, address or "IP non rilevato", int(signal[1]) if signal else None))
    return clients


def read_status(lan_ip: str, wifi_ip: str, device_ip: str) -> list[tuple[str, str]]:
    labels = {"active": "Attivo", "inactive": "Disattivato", "failed": "Errore", "activating": "Avvio"}
    rows = [
        ("Ethernet", lan_ip),
        ("Hotspot AIRbridge", wifi_ip),
        ("Indirizzo ASIAIR", device_ip),
    ]
    for label, unit in SERVICE_UNITS.items():
        rows.append((label, labels.get(command("systemctl", "is-active", unit), "Stato non disponibile")))
    try:
        neighbors = json.loads(command("ip", "-j", "-4", "neigh", "show", "to", device_ip, "dev", "wlan0") or "[]")
        state = next((entry["state"] for entry in neighbors if entry.get("state")), [])
    except (ValueError, TypeError):
        state = []
    arp_labels = {
        "REACHABLE": "Raggiunto via ARP", "STALE": "Ultimo contatto in cache",
        "FAILED": "Non raggiunto via ARP", "INCOMPLETE": "Verifica in corso",
        "DELAY": "Verifica in corso", "PROBE": "Verifica in corso",
    }
    rows.append((NETWORK_STATE, next((arp_labels[flag] for flag in state if flag in arp_labels), "Nessun contatto recente")))
    try:
        seconds = int(float(Path("/proc/uptime").read_text().split()[0]))
        days, remaining = divmod(seconds, 86400)
        hours, remaining = divmod(remaining, 3600)
        rows.append(("Raspberry acceso da", f"{days} g {hours} h {remaining // 60} min"))
    except (OSError, ValueError, IndexError):
        pass
    return rows


def render_rows(rows: list[tuple[str, str]], *, indicators: bool = False) -> str:
    parts = []
    for label, value in rows:
        led = f'<span class="led {STATUS_COLORS.get(value, "neutral")}" aria-hidden="true"></span>' if indicators else ""
        parts.append(f"<div><dt>{html.escape(label)}</dt><dd>{led}{html.escape(value)}</dd></div>")
    return "".join(parts)


def render_signal(signal: int | None) -> str:
    strength = 0 if signal is None else 1 + sum(signal >= threshold for threshold in (-75, -67, -55))
    bars = "".join(
        '<span class="bar lit"></span>' if index < strength else '<span class="bar"></span>'
        for index in range(4)
    )
    measure = f"{signal} dBm" if signal is not None else "Segnale non rilevato"
    return f'<span class="signal level-{strength}"><span class="bars" aria-hidden="true">{bars}</span>{measure}</span>'


def render_page(
    rows: list[tuple[str, str]], observed_at: str, clients: list[WifiClient] | None = None
) -> bytes:
    services = [row for row in rows if row[0] in SERVICE_UNITS or row[0] == NETWORK_STATE]
    network = [row for row in rows if row[0] not in SERVICE_UNITS and row[0] != NETWORK_STATE]
    if clients is None:
        station_list = '<p class="empty">Stato delle associazioni non disponibile.</p>'
    elif clients:
        stations = "".join(
            f'<li><div><strong>{html.escape(client.name)}</strong><span class="address">{html.escape(client.address)}</span></div>'
            f"{render_signal(client.signal_dbm)}</li>"
            for client in clients
        )
        station_list = f'<ul class="clients">{stations}</ul>'
    else:
        station_list = '<p class="empty">Nessun dispositivo associato.</p>'
    return f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="15">
<title>AIRbridge</title>
<style>
:root{{color-scheme:dark;font:16px system-ui,sans-serif;background:#090f16;color:#edf5fa;--line:#253544;--muted:#a9bac9;--accent:#77e9c7}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at 18% 0%,#152c32 0,transparent 58%);min-height:100vh}}
main{{max-width:62rem;margin:auto;padding:clamp(1rem,5vw,4rem) clamp(1rem,4vw,2.5rem)}}
header{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:end;gap:.45rem 1rem;margin-bottom:1.5rem}}
h1{{font-size:clamp(2.4rem,8vw,4rem);line-height:1;letter-spacing:-.055em;margin:0;color:var(--accent)}}
header p,.empty{{margin:0;color:var(--muted)}}header p{{font-size:.83rem}}
.panels{{display:grid;grid-template-columns:1.25fr 1fr;gap:1rem;margin-bottom:1rem}}
section{{background:#111c27;border:1px solid var(--line);border-radius:1rem;padding:1.15rem 1.25rem;min-width:0}}
h2{{font-size:1.05rem;margin:0 0 .7rem;letter-spacing:.01em}}
dl,.clients{{margin:0;padding:0}}
dl div,.clients li{{display:flex;align-items:center;justify-content:space-between;gap:.5rem 1rem;padding:.7rem 0;border-top:1px solid var(--line)}}
dt,.address{{color:var(--muted)}}dd{{margin:0;text-align:right;font-variant-numeric:tabular-nums}}
.led{{display:inline-block;width:.58rem;height:.58rem;border-radius:50%;margin-right:.48rem;background:var(--led,#8392a1);box-shadow:0 0 .7rem color-mix(in srgb,var(--led,#8392a1) 45%,transparent)}}
.green{{--led:#5fe8a6}}.amber{{--led:#ffcd77}}.red{{--led:#ff8c90}}
.clients strong{{font-size:.97rem;overflow-wrap:anywhere}}.address{{display:block;font-size:.83rem;font-variant-numeric:tabular-nums;margin-top:.18rem}}
.signal{{display:flex;align-items:center;gap:.65rem;white-space:nowrap;color:var(--muted);font-size:.82rem;font-variant-numeric:tabular-nums}}
.bars{{display:inline-flex;align-items:end;gap:3px;height:20px;flex-shrink:0}}
.bar{{width:4px;height:30%;border-radius:2px;background:#374b5b}}
.bar:nth-child(2){{height:50%}}.bar:nth-child(3){{height:75%}}.bar:nth-child(4){{height:100%}}
.lit{{background:var(--accent)}}.level-1 .lit{{background:#ff8c90}}.level-2 .lit{{background:#ffcd77}}
@media(max-width:640px){{.panels{{grid-template-columns:1fr}}}}
@media(max-width:380px){{.clients li{{flex-wrap:wrap}}}}
</style></head><body><main>
<header><h1>AIRbridge</h1><p>Aggiornato alle {html.escape(observed_at)} UTC</p></header>
<div class="panels">
<section><h2>Stato dei servizi</h2><dl>{render_rows(services, indicators=True)}</dl></section>
<section><h2>Rete e sistema</h2><dl>{render_rows(network)}</dl></section>
</div>
<section><h2>Dispositivi connessi all’hotspot</h2>{station_list}</section>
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
            clients = wifi_clients(
                command("/usr/sbin/iw", "dev", "wlan0", "station", "dump", require_success=True),
                command("ip", "-j", "-4", "neigh", "show", "dev", "wlan0"),
                args.device_ip,
                vendors=read_vendor_registry(),
                labels=read_client_labels(),
            )
            payload = render_page(read_status(args.lan_ip, args.wifi_ip, args.device_ip), stamp, clients)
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
