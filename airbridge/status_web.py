"""A local, read-only status page for the Raspberry Pi bridge."""

import argparse
import csv
import html
import http.client
import ipaddress
import json
import re
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic
from typing import NamedTuple
from urllib.parse import urlsplit

if __package__:
    from .update_source import STATE_FILE, valid_revision
else:
    from update_source import STATE_FILE, valid_revision


class WifiClient(NamedTuple):
    name: str
    address: str
    signal_dbm: int | None
    rx_bytes: int | None = None
    tx_bytes: int | None = None
    rx_packets: int | None = None
    tx_packets: int | None = None
    rx_bitrate: str | None = None
    tx_bitrate: str | None = None


def station_number(fields: dict[str, str], key: str) -> int | None:
    value = re.match(r"-?\d+\b", fields.get(key, ""))
    return int(value[0]) if value else None


def station_bitrate(fields: dict[str, str], key: str) -> str | None:
    value = re.match(r"(\d+(?:\.\d+)?)\s+MBit/s\b", fields.get(key, ""))
    return f"{value[1].replace('.', ',')} Mbit/s" if value else None


SERVICE_UNITS = {
    "DHCP": "airbridge-dhcp.service",
    "Relay TCP": "airbridge-tcp@4700.socket",
    "Discovery": "airbridge-discovery.service",
    "Accesso Internet ASIAIR": "airbridge-internet.service",
}
NETWORK_STATE = "Stato di rete ASIAIR"
AIRCOCKPIT_URL_FILE = Path("/etc/airbridge/aircockpit-url")
AIRCOCKPIT_SERVICE = "_aircockpit._tcp"
STATUS_ASSETS = {
    "/status-assets/asiair-background.jpg": "image/jpeg",
    "/status-assets/asiair-favicon.png": "image/png",
}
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


def configured_aircockpit_url() -> str | None:
    try:
        url = AIRCOCKPIT_URL_FILE.read_text(encoding="utf-8").strip()
        parts = urlsplit(url)
        if (
            parts.scheme in {"http", "https"} and parts.hostname and parts.username is None
            and parts.password is None and not re.search(r"\s|[\x00-\x1f\x7f\\]", url)
            and parts.port != 0
        ):
            return url
    except (OSError, ValueError):
        pass
    return None


@lru_cache(maxsize=8)
def discover_aircockpit(lan_ip: str, refresh_window: int) -> str | None:
    interfaces = command("ip", "-o", "-4", "addr", "show", "dev", "eth0", "scope", "global") or ""
    cidrs = re.findall(r"\binet (" + re.escape(lan_ip) + r"/\d{1,2})\b", interfaces)
    if not cidrs:
        return None
    network = ipaddress.IPv4Interface(cidrs[0]).network
    services = command("avahi-browse", "-rptk", AIRCOCKPIT_SERVICE, require_success=True) or ""
    endpoints = set()
    for line in services.splitlines():
        fields = line.split(";", 9)
        if len(fields) < 9 or fields[:3] != ["=", "eth0", "IPv4"] or fields[4:6] != [AIRCOCKPIT_SERVICE, "local"]:
            continue
        try:
            address, port = ipaddress.IPv4Address(fields[7]), int(fields[8])
        except ValueError:
            continue
        if address in network and address not in (network.network_address, network.broadcast_address) and 1 <= port <= 65535:
            endpoints.add((address, port))
    if not endpoints:
        return None
    address, port = min(endpoints)
    return f"http://{address}:{port}/"


def aircockpit_url(lan_ip: str) -> str | None:
    return configured_aircockpit_url() or discover_aircockpit(lan_ip, int(monotonic() // 30))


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
        fields = dict(re.findall(r"^[ \t]+([^:\r\n]+):[ \t]*([^\r\n]*)", details, re.M))
        signal = station_number(fields, "signal")
        if signal is None or signal >= 0:
            signal = station_number(fields, "signal avg")
        clients.append(WifiClient(
            name, address or "IP non rilevato", signal if signal is not None and signal < 0 else None,
            rx_bytes=station_number(fields, "rx bytes"),
            tx_bytes=station_number(fields, "tx bytes"),
            rx_packets=station_number(fields, "rx packets"),
            tx_packets=station_number(fields, "tx packets"),
            rx_bitrate=station_bitrate(fields, "rx bitrate"),
            tx_bitrate=station_bitrate(fields, "tx bitrate"),
        ))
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


@lru_cache(maxsize=256)
def probe_web_links(address: str, wifi_ip: str, refresh_window: int) -> tuple[str, ...]:
    # The time bucket expires both positive and negative observations periodically.
    links = []
    for scheme in ("http", "https"):
        options = {"timeout": 0.6, "source_address": (wifi_ip, 0)}
        if scheme == "https":
            # Discovery sends no credentials and accepts appliance self-signed certificates.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            connection = http.client.HTTPSConnection(address, context=context, **options)
        else:
            connection = http.client.HTTPConnection(address, **options)
        try:
            connection.request("HEAD", "/", headers={"Connection": "close"})
            with connection.getresponse():
                links.append(f"{scheme}://{address}/")
        except (OSError, http.client.HTTPException):
            continue
        finally:
            connection.close()
    return tuple(links)


def read_web_links(clients: list[WifiClient] | None, wifi_ip: str) -> dict[str, tuple[str, ...]]:
    hotspot = ipaddress.IPv4Network(f"{wifi_ip}/24", strict=False)
    addresses = set()
    for client in clients or []:
        try:
            address = ipaddress.IPv4Address(client.address)
        except ValueError:
            continue
        if address in hotspot and address not in (hotspot.network_address, hotspot.broadcast_address) and str(address) != wifi_ip:
            addresses.add(str(address))
    if not addresses:
        return {}
    targets = sorted(addresses)
    window = int(monotonic() // 30)
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(targets, pool.map(lambda address: probe_web_links(address, wifi_ip, window), targets), strict=True))


def render_rows(rows: list[tuple[str, str]], *, indicators: bool = False) -> str:
    parts = []
    for label, value in rows:
        led = f'<span class="led {STATUS_COLORS.get(value, "neutral")}" aria-hidden="true"></span>' if indicators else ""
        parts.append(f"<div><dt>{html.escape(label)}</dt><dd>{led}{html.escape(value)}</dd></div>")
    return "".join(parts)


def read_updates() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def render_updates(state: dict, admin_url: str | None = None) -> str:
    installed = valid_revision(str(state.get("installed_revision")))
    base = valid_revision(str(state.get("base_revision")))
    latest = valid_revision(str(state.get("latest_revision")))
    pending = state.get("pending_packages")
    if installed is None and base:
        airbridge = f"Versione locale · base GitHub {base[:7]}"
        if latest and latest != base:
            airbridge += f" · GitHub ora a {latest[:7]}"
        elif latest is None:
            airbridge += " · controllo GitHub non disponibile"
    elif latest is None:
        airbridge = "Controllo GitHub non disponibile" if state else "In attesa del primo controllo"
    elif installed is None:
        airbridge = f"GitHub {latest[:7]} · versione installata non registrata"
    elif installed == latest:
        airbridge = f"Aggiornato · {installed[:7]}"
    else:
        airbridge = f"Aggiornamento disponibile · {installed[:7]} → {latest[:7]}"
    if type(pending) is not int or pending < 0:
        system = "Controllo APT non disponibile" if state else "In attesa del primo controllo"
    elif pending == 0:
        system = "Nessun pacchetto aggiornabile"
    elif pending == 1:
        system = "1 pacchetto aggiornabile"
    else:
        system = f"{pending} pacchetti aggiornabili"
    rows = [("AIRbridge", airbridge), ("Sistema operativo", system)]
    checked_at = state.get("checked_at")
    if isinstance(checked_at, str):
        try:
            stamp = datetime.fromisoformat(checked_at).astimezone(UTC)
        except ValueError:
            pass
        else:
            rows.append(("Ultimo controllo", stamp.strftime("%Y-%m-%d %H:%M UTC")))
    action = (
        f'<a class="cockpit-link" href="{html.escape(admin_url, quote=True)}">Gestisci aggiornamenti</a>'
        if admin_url else ""
    )
    return f"<section><h2>Aggiornamenti</h2><dl>{render_rows(rows)}</dl>{action}</section>"


def render_signal(signal: int | None) -> str:
    if signal is None:
        return ""
    strength = 1 + sum(signal >= threshold for threshold in (-75, -67, -55))
    bars = "".join(
        '<span class="bar lit"></span>' if index < strength else '<span class="bar"></span>'
        for index in range(4)
    )
    return f'<span class="signal level-{strength}"><span class="bars" aria-hidden="true">{bars}</span>{signal} dBm</span>'


def format_bytes(total: int) -> str:
    for scale, unit in ((1024 ** 3, "GiB"), (1024 ** 2, "MiB"), (1024, "KiB")):
        if total >= scale:
            return f"{total / scale:.1f}".replace(".", ",") + f" {unit}"
    return f"{total} B"


def render_client_metrics(client: WifiClient) -> str:
    rows = []
    for direction, label, total, packets, bitrate in (
        ("RX", "Ricezione del Raspberry", client.rx_bytes, client.rx_packets, client.rx_bitrate),
        ("TX", "Trasmissione del Raspberry", client.tx_bytes, client.tx_packets, client.tx_bitrate),
    ):
        traffic = " · ".join(value for value in (
            format_bytes(total) if total is not None else None,
            f"{packets:,}".replace(",", " ") + " pacchetti" if packets is not None else None,
        ) if value is not None)
        if traffic or bitrate:
            rows.append(
                f'<tr><th scope="row"><abbr title="{label}">{direction}</abbr></th>'
                f"<td>{traffic or '—'}</td><td>{bitrate or '—'}</td></tr>"
            )
    return (
        f'<table class="metrics" aria-label="Statistiche Wi-Fi">'
        f'<thead><tr><th></th><th scope="col">Traffico totale</th><th scope="col">Velocità link</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>' if rows else ""
    )


def render_client(client: WifiClient, links: tuple[str, ...]) -> str:
    buttons = "".join(
        f'<a href="{html.escape(link, quote=True)}" target="_blank" rel="noopener noreferrer">{link.split(":", 1)[0].upper()}</a>'
        for link in links
    )
    web_links = f'<span class="web-links">{buttons}</span>' if buttons else ""
    return (
        f'<li><div><strong>{html.escape(client.name)}</strong><span class="address">{html.escape(client.address)}</span>'
        f"{web_links}</div>{render_client_metrics(client)}{render_signal(client.signal_dbm)}</li>"
    )


def render_page(
    rows: list[tuple[str, str]], observed_at: str, clients: list[WifiClient] | None = None,
    web_links: dict[str, tuple[str, ...]] | None = None,
    cockpit_url: str | None = None,
    updates: dict | None = None,
    update_admin_url: str | None = None,
) -> bytes:
    services = [row for row in rows if row[0] in SERVICE_UNITS or row[0] == NETWORK_STATE]
    network = [row for row in rows if row[0] not in SERVICE_UNITS and row[0] != NETWORK_STATE]
    if clients is None:
        station_list = '<p class="empty">Stato delle associazioni non disponibile.</p>'
    elif clients:
        stations = "".join(render_client(client, (web_links or {}).get(client.address, ())) for client in clients)
        station_list = f'<ul class="clients">{stations}</ul>'
    else:
        station_list = '<p class="empty">Nessun dispositivo associato.</p>'
    note = '<p class="web-note">I link aprono gli indirizzi dell’hotspot e richiedono un percorso di rete verso quei dispositivi.</p>' if any((web_links or {}).values()) else ""
    cockpit_link = (
        f'<a class="cockpit-link" href="{html.escape(cockpit_url, quote=True)}">Apri AIRcockpit</a>'
        if cockpit_url else ""
    )
    return f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="15">
<title>AIRbridge</title>
<link rel="icon" type="image/png" sizes="64x64" href="/status-assets/asiair-favicon.png">
<style>
:root{{color-scheme:dark;font:16px system-ui,sans-serif;background:#090f16;color:#edf5fa;--line:#253544;--muted:#a9bac9;--accent:#77e9c7}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at 18% 0%,#152c32 0,transparent 58%);min-height:100vh}}
main{{max-width:62rem;margin:auto;padding:clamp(1rem,5vw,4rem) clamp(1rem,4vw,2.5rem)}}
header{{position:relative;isolation:isolate;overflow:hidden;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;gap:.65rem;min-height:clamp(8.5rem,20vw,12rem);margin-bottom:1rem;padding:clamp(1rem,4vw,2rem);background:#0b141e;border:1px solid var(--line);border-radius:1rem}}
header::before{{content:"";position:absolute;inset:0 0 0 auto;z-index:-1;width:min(100%,36rem);background:linear-gradient(90deg,#0b141e 37%,transparent 72%),url("/status-assets/asiair-background.jpg") right 47% / auto 116% no-repeat;opacity:.86}}
h1{{font-size:clamp(2.4rem,8vw,4rem);line-height:1;letter-spacing:-.055em;margin:0;color:var(--accent)}}
header p,.empty{{margin:0;color:var(--muted)}}header p{{font-size:.83rem}}
.cockpit-link{{background:#0b141e;color:var(--accent);border:1px solid var(--line);border-radius:.5rem;padding:.38rem .65rem;font-size:.83rem;text-decoration:none}}
.cockpit-link:hover,.cockpit-link:focus-visible{{border-color:var(--accent)}}
section .cockpit-link{{display:inline-block;margin-top:.4rem}}
.panels{{display:grid;grid-template-columns:1.25fr 1fr;gap:1rem;margin-bottom:1rem}}
main > section + section{{margin-top:1rem}}
section{{background:#111c27;border:1px solid var(--line);border-radius:1rem;padding:1.15rem 1.25rem;min-width:0}}
h2{{font-size:1.05rem;margin:0 0 .7rem;letter-spacing:.01em}}
dl,.clients{{margin:0;padding:0}}
dl div,.clients li{{display:flex;align-items:center;justify-content:space-between;gap:.5rem 1rem;padding:.7rem 0;border-top:1px solid var(--line)}}
dt,.address{{color:var(--muted)}}dd{{margin:0;text-align:right;font-variant-numeric:tabular-nums}}
.led{{display:inline-block;width:.58rem;height:.58rem;border-radius:50%;margin-right:.48rem;background:var(--led,#8392a1);box-shadow:0 0 .7rem color-mix(in srgb,var(--led,#8392a1) 45%,transparent)}}
.green{{--led:#5fe8a6}}.amber{{--led:#ffcd77}}.red{{--led:#ff8c90}}
.clients strong{{font-size:.97rem;overflow-wrap:anywhere}}.address{{display:block;font-size:.83rem;font-variant-numeric:tabular-nums;margin-top:.18rem}}
.clients li{{flex-wrap:wrap}}
.metrics{{border-collapse:collapse;font-size:.82rem;font-variant-numeric:tabular-nums;text-align:left}}
.metrics th,.metrics td{{padding:.1rem .7rem .1rem 0}}
.metrics thead,.metrics tbody th{{color:var(--muted)}}
.web-links{{display:flex;gap:.45rem;margin-top:.42rem}}
.web-links a{{font-size:.77rem;color:var(--accent);border:1px solid var(--line);border-radius:.35rem;padding:.24rem .45rem;text-decoration:none}}
.web-links a:hover,.web-links a:focus-visible{{border-color:var(--accent)}}
.web-note{{font-size:.82rem;color:var(--muted);margin:.7rem 0 0}}
.signal{{display:flex;align-items:center;gap:.65rem;white-space:nowrap;color:var(--muted);font-size:.82rem;font-variant-numeric:tabular-nums}}
.bars{{display:inline-flex;align-items:end;gap:3px;height:20px;flex-shrink:0}}
.bar{{width:4px;height:30%;border-radius:2px;background:#374b5b}}
.bar:nth-child(2){{height:50%}}.bar:nth-child(3){{height:75%}}.bar:nth-child(4){{height:100%}}
.lit{{background:var(--accent)}}.level-1 .lit{{background:#ff8c90}}.level-2 .lit{{background:#ffcd77}}
@media(max-width:640px){{.panels{{grid-template-columns:1fr}}header::before{{opacity:.64}}header p{{max-inline-size:66%;font-size:.76rem}}}}
</style></head><body><main>
<header><h1>AIRbridge</h1><p>Aggiornato alle {html.escape(observed_at)} UTC</p>{cockpit_link}</header>
<div class="panels">
<section><h2>Stato dei servizi</h2><dl>{render_rows(services, indicators=True)}</dl></section>
<section><h2>Rete e sistema</h2><dl>{render_rows(network)}</dl></section>
</div>
<section><h2>Dispositivi connessi all’hotspot</h2>{station_list}{note}</section>
{render_updates(updates or {}, update_admin_url)}
</main></body></html>""".encode()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan-ip", required=True)
    parser.add_argument("--wifi-ip", required=True)
    parser.add_argument("--device-ip", required=True)
    args = parser.parse_args()

    class StatusHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asset_type = STATUS_ASSETS.get(self.path)
            if asset_type:
                asset = Path(__file__).with_name("status_assets") / self.path.rsplit("/", 1)[-1]
                try:
                    payload = asset.read_bytes()
                except OSError:
                    self.send_error(404)
                    return
                self.send_payload(payload, asset_type, "no-cache")
                return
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
            payload = render_page(
                read_status(args.lan_ip, args.wifi_ip, args.device_ip), stamp, clients,
                web_links=read_web_links(clients, args.wifi_ip),
                cockpit_url=aircockpit_url(args.lan_ip),
                updates=read_updates(),
                update_admin_url=(
                    f"https://{args.lan_ip}:8443/"
                    if Path("/etc/airbridge-update-admin-enabled").is_file() else None
                ),
            )
            self.send_payload(payload, "text/html; charset=utf-8", "no-store")

        def send_payload(self, payload: bytes, content_type: str, cache_control: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", cache_control)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer((args.lan_ip, 8080), StatusHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
