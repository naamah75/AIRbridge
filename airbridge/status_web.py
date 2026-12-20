"""A local, read-only status page for the Raspberry Pi bridge."""

import argparse
import csv
import html
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
from collections import deque
from datetime import UTC, datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import BaseRequestHandler, ThreadingTCPServer
from statistics import median
from threading import Event, Lock, Thread
from time import monotonic, perf_counter_ns, sleep
from typing import NamedTuple
from urllib.parse import urlsplit


DIAGNOSTIC_SIZE = 4 * 1024 * 1024
DIAGNOSTIC_DATA = bytes(DIAGNOSTIC_SIZE)
PROXY_BINARY = next(
    (path for path in (Path("/usr/lib/systemd/systemd-socket-proxyd"), Path("/lib/systemd/systemd-socket-proxyd"))
     if path.is_file()),
    Path("/usr/lib/systemd/systemd-socket-proxyd"),
)


class DiagnosticEcho(BaseRequestHandler):
    def handle(self) -> None:
        try:
            while byte := self.request.recv(1):
                self.request.sendall(byte)
        except OSError:
            return


def relay_latency() -> float | None:
    if not PROXY_BINARY.is_file() or os.name != "posix":
        return None

    def elapsed(connection: socket.socket) -> int:
        start = perf_counter_ns()
        connection.sendall(b"x")
        if connection.recv(1) != b"x":
            raise OSError("Diagnostic echo closed")
        return perf_counter_ns() - start

    activate = (
        "import os,sys;"
        "os.dup2(int(sys.argv[1]),3,inheritable=True);"
        "os.environ.update(LISTEN_PID=str(os.getpid()),LISTEN_FDS='1');"
        "os.execv(sys.argv[2],sys.argv[2:])"
    )
    try:
        with ThreadingTCPServer(("127.0.0.1", 0), DiagnosticEcho) as echo, socket.socket() as listener:
            echo.daemon_threads = True
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            worker = Thread(target=echo.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
            worker.start()
            try:
                fd = listener.fileno()
                with subprocess.Popen(
                    [sys.executable, "-c", activate, str(fd), str(PROXY_BINARY), f"127.0.0.1:{echo.server_address[1]}"],
                    pass_fds=(fd,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ) as proxy:
                    try:
                        with (
                            socket.create_connection(echo.server_address, timeout=1) as direct,
                            socket.create_connection(listener.getsockname(), timeout=1) as relayed,
                        ):
                            elapsed(direct)
                            elapsed(relayed)
                            extra_ns = median(elapsed(relayed) - elapsed(direct) for _ in range(12))
                    finally:
                        if proxy.poll() is None:
                            proxy.terminate()
                            try:
                                proxy.wait(timeout=1)
                            except subprocess.TimeoutExpired:
                                proxy.kill()
                return max(0, extra_ns) / 1_000_000
            finally:
                echo.shutdown()
                worker.join()
    except (OSError, subprocess.SubprocessError):
        return None


def wifi_latency(device_ip: str, interface: str = "wlan0") -> dict | None:
    try:
        result = subprocess.run(
            ["ping", "-n", "-c", "8", "-i", ".25", "-w", "4", "-I", interface, device_ip],
            capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    counts = re.search(r"(\d+) packets transmitted, (\d+) received", result.stdout)
    if not counts or not int(counts[1]):
        return None
    times = [float(value) for value in re.findall(r"time=([0-9.]+) ms", result.stdout)]
    return {
        "sent": int(counts[1]), "received": int(counts[2]),
        "median_ms": median(times) if times else None, "max_ms": max(times) if times else None,
    }


def wifi_counters(mac: str, interface: str) -> tuple[int, int] | None:
    station = command("iw", "dev", interface, "station", "get", mac, require_success=True) or ""
    counters = dict(re.findall(r"^\s*(rx|tx) bytes:\s*(\d+)", station, re.M))
    if counters.keys() >= {"rx", "tx"}:
        return int(counters["rx"]), int(counters["tx"])
    return None


def wifi_traffic(device_ip: str, interface: str = "wlan0") -> dict | None:
    def neighbor() -> str | None:
        raw = command("ip", "-j", "-4", "neigh", "show", "to", device_ip, "dev", interface) or "[]"
        try:
            rows = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(rows, list):
            return None
        return next((row["lladdr"] for row in rows if isinstance(row, dict) and row.get("lladdr")), None)

    mac = neighbor()
    before = wifi_counters(mac, interface) if mac else None
    if not before:
        return None
    start = monotonic()
    sleep(2)
    after = wifi_counters(mac, interface)
    elapsed = monotonic() - start
    if not after or neighbor() != mac or any(new < old for old, new in zip(before, after, strict=True)):
        return None
    rx, tx = ((new - old) * 8 / elapsed / 1_000_000 for old, new in zip(before, after, strict=True))
    return {"rx_mbps": rx, "tx_mbps": tx}


DIAGNOSTIC_PAGE = """<!doctype html>
<html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Diagnostica di rete · AIRbridge</title>
<link rel="icon" href="/status-assets/asiair-favicon.png">
<style>
:root{color-scheme:dark;font:16px system-ui,sans-serif;background:#090f16;color:#edf5fa}
body{max-width:48rem;margin:auto;padding:2rem 1rem}
h1{margin:.65rem 0}h2{font-size:1.04rem;margin:0 0 .6rem}
a{color:#77e9c7}p,dt{color:#a9bac9}
button{font:inherit;background:#77e9c7;color:#091613;font-weight:650;border:0;border-radius:.5rem;padding:.65rem 1rem;cursor:pointer}
button:disabled{opacity:.55;cursor:progress}
section{padding:1rem;margin-top:1rem;background:#111c27;border:1px solid #253544;border-radius:.8rem}
dl{margin:0}dl div{display:flex;justify-content:space-between;gap:1rem;padding:.35rem 0}
dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.detail{font-size:.87rem;margin:.75rem 0 0}
</style></head><body>
<a href="/">Torna ad AIRbridge</a>
<h1>Diagnostica di rete</h1>
<p>Il test LAN trasferisce 4 MiB per direzione. La verifica verso l’ASIAIR usa solo ping.</p>
<button id="start" type="button">Avvia test</button>
<p id="status" role="status"></p>
<section><h2>Browser ↔ Raspberry</h2><dl>
<div><dt>Latenza HTTP mediana</dt><dd id="lan">—</dd></div>
<div><dt>Download verso il browser</dt><dd id="download">—</dd></div>
<div><dt>Upload verso il Raspberry</dt><dd id="upload">—</dd></div>
</dl></section>
<section><h2>Raspberry ↔ ASIAIR</h2><dl>
<div><dt>Latenza mediana / massima</dt><dd id="wifi">—</dd></div>
<div><dt>Perdita di pacchetti</dt><dd id="loss">—</dd></div>
<div><dt>Traffico Wi-Fi RX / TX dal Raspberry</dt><dd id="traffic">—</dd></div>
</dl><p class="detail">Traffico effettivo in 2 secondi, senza generare trasferimenti. Se l’ASIAIR passa da un ripetitore, il valore può includere altri client del ripetitore.</p></section>
<section><h2>Ritardo del relay TCP</h2><dl>
<div><dt>Incremento RTT stimato</dt><dd id="relay">—</dd></div>
</dl><p class="detail">Confronto sul Raspberry con e senza il relay TCP usato da AIRbridge. La misura in loopback esclude rete LAN, Wi-Fi e tempi di risposta dell’ASIAIR.</p></section>
<script>
const button = document.querySelector('#start');
const show = (id, value) => { document.getElementById(id).textContent = value; };
const fmt = (value, digits) => new Intl.NumberFormat(document.documentElement.lang, {maximumFractionDigits: digits}).format(value);
async function request(path, options = {}) {
    const response = await fetch('/diagnostics/' + path, {
        cache: 'no-store', signal: AbortSignal.timeout(25000), ...options,
        headers: {'X-AIRbridge-Diagnostic': '1'},
    });
    if (!response.ok) throw new Error('HTTP ' + response.status);
    return response;
}
async function timed(path, options) {
    const start = performance.now();
    const response = await request(path, options);
    const length = (await response.arrayBuffer()).byteLength;
    return {length, ms: Math.max(performance.now() - start, .01)};
}
button.addEventListener('click', async () => {
    button.disabled = true;
    ['lan', 'download', 'upload', 'wifi', 'loss', 'traffic', 'relay'].forEach(id => show(id, '—'));
    let failed = false;
    show('status', 'Misuro la connessione LAN…');
    try {
        await timed('ping');
        const samples = [];
        for (let i = 0; i < 7; i++) samples.push((await timed('ping')).ms);
        samples.sort((a, b) => a - b);
        show('lan', fmt(samples[3], 2) + ' ms');
        const download = await timed('download');
        show('download', fmt(download.length * 8 / download.ms / 1000, 1) + ' Mbit/s');
        const body = new Uint8Array(download.length);
        const upload = await timed('upload', {method: 'POST', body});
        show('upload', fmt(body.byteLength * 8 / upload.ms / 1000, 1) + ' Mbit/s');
    } catch { failed = true; }
    show('status', 'Misuro il percorso verso ASIAIR e il relay…');
    try {
        const {wifi, traffic, relay_ms} = await (await request('links')).json();
        if (wifi) {
            show('loss', fmt((1 - wifi.received / wifi.sent) * 100, 1) + ' %');
            show('wifi', !wifi.received ? 'Nessuna risposta' : wifi.median_ms === null ? 'Misura non disponibile'
                : fmt(wifi.median_ms, 2) + ' / ' + fmt(wifi.max_ms, 2) + ' ms');
        } else {
            show('wifi', 'Misura non disponibile');
            show('loss', 'Misura non disponibile');
        }
        show('traffic', traffic ? fmt(traffic.rx_mbps, 2) + ' / ' + fmt(traffic.tx_mbps, 2) + ' Mbit/s' : 'Misura non disponibile');
        show('relay', relay_ms === null ? 'Misura non disponibile' : fmt(relay_ms, 3) + ' ms');
    } catch { failed = true; }
    show('status', failed ? 'Alcune misure non sono riuscite. Puoi ripetere il test.' : 'Test completato.');
    button.disabled = false;
});
</script></body></html>""".encode()

if __package__:
    from .update_source import STATE_FILE, valid_revision
else:
    from update_source import STATE_FILE, valid_revision

try:
    if __package__:
        from .wifi_config import hotspot_interface, hotspot_name
    else:
        from wifi_config import hotspot_interface, hotspot_name
except ModuleNotFoundError:
    # Older installs can update the status page before installing Wi-Fi administration.
    def hotspot_interface() -> str:
        return "wlan0"

    def hotspot_name(interface: str) -> str:
        return "Wi-Fi integrato"

try:
    if __package__:
        from .web_locale import language_for, language_links, translate, translate_diagnostics
    else:
        from web_locale import language_for, language_links, translate, translate_diagnostics
except ModuleNotFoundError:
    # A legacy in-place updater may replace this file before installing the translations.
    def language_for(headers, path: str) -> tuple[str, None]:
        return "it", None

    def language_links(path: str, language: str) -> str:
        return ""

    def translate(text: str, language: str) -> str:
        return text

    def translate_diagnostics(page: str, language: str) -> str:
        return page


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
    web_port: int | None = None


class ClientWebRelay(NamedTuple):
    port: int
    address: str | None = None


class SystemUsage(NamedTuple):
    cpu_percent: float | None
    memory: tuple[int, int] | None


def cpu_ticks() -> tuple[int, int] | None:
    try:
        with Path("/proc/stat").open(encoding="ascii") as source:
            label, *fields = source.readline().split()
        if label == "cpu" and len(fields) >= 8:
            ticks = [int(field) for field in fields[:8]]
            return sum(ticks), ticks[3] + ticks[4]
    except (OSError, ValueError):
        pass
    return None


def memory_usage() -> tuple[int, int] | None:
    try:
        info = Path("/proc/meminfo").read_text(encoding="ascii")
        values = dict(re.findall(r"^(MemTotal|MemAvailable):\s+(\d+) kB$", info, re.M))
        total, available = int(values["MemTotal"]), int(values["MemAvailable"])
    except (OSError, KeyError):
        return None
    return (total - available, total) if 0 <= available <= total and total > 0 else None


class CpuUsage:
    def __init__(self) -> None:
        self.samples: deque[tuple[int, int]] = deque(maxlen=11)
        self.percent: float | None = None

    def sample(self) -> None:
        ticks = cpu_ticks()
        if ticks is None:
            self.samples.clear()
            self.percent = None
            return
        self.samples.append(ticks)
        if len(self.samples) < self.samples.maxlen:
            return
        total = ticks[0] - self.samples[0][0]
        idle = ticks[1] - self.samples[0][1]
        self.percent = (total - idle) * 100 / total if total > 0 and 0 <= idle <= total else None

    def run(self, stop: Event) -> None:
        while not stop.is_set():
            self.sample()
            stop.wait(1)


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
    "Relay Alpaca": "airbridge-alpaca.service",
    "Accesso Internet ASIAIR": "airbridge-internet.service",
}
NETWORK_STATE = "Stato di rete ASIAIR"
AIRCOCKPIT_URL_FILE = Path("/etc/airbridge/aircockpit-url")
AIRCOCKPIT_SERVICE = "_aircockpit._tcp"
STATUS_ASSETS = {
    "/status-assets/asiair-background.jpg": "image/jpeg",
    "/status-assets/asiair-favicon.png": "image/png",
    "/status-assets/alpaca-logo.png": "image/png",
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


def read_client_web_relays() -> dict[str, ClientWebRelay]:
    try:
        raw_relays = json.loads(Path("/etc/airbridge/client-web-relays.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw_relays, dict):
        return {}
    relays = {}
    for mac, value in raw_relays.items():
        port = value.get("port") if isinstance(value, dict) else value
        address = value.get("address") if isinstance(value, dict) else None
        if type(port) is not int or not 1 <= port <= 65535:
            continue
        if address is not None:
            try:
                address = str(ipaddress.IPv4Address(str(address)))
            except ValueError:
                continue
        relays[mac.lower()] = ClientWebRelay(port, address)
    return relays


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
    web_relays: dict[str, ClientWebRelay] | None = None,
    language: str = "it",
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
        mac = mac.lower()
        relay = (web_relays or {}).get(mac)
        address = (relay.address if relay else None) or addresses.get(mac)
        label = (labels or {}).get(mac)
        if label:
            name = label
        elif address == device_ip:
            name = "ASIAIR"
        else:
            vendor = vendor_for_mac(mac, vendors or {}) or translate("Dispositivo Wi-Fi", language)
            name = f"{vendor} …{mac[-5:]}"
        fields = dict(re.findall(r"^[ \t]+([^:\r\n]+):[ \t]*([^\r\n]*)", details, re.M))
        signal = station_number(fields, "signal")
        if signal is None or signal >= 0:
            signal = station_number(fields, "signal avg")
        clients.append(WifiClient(
            name, address or translate("IP non rilevato", language), signal if signal is not None and signal < 0 else None,
            rx_bytes=station_number(fields, "rx bytes"),
            tx_bytes=station_number(fields, "tx bytes"),
            rx_packets=station_number(fields, "rx packets"),
            tx_packets=station_number(fields, "tx packets"),
            rx_bitrate=station_bitrate(fields, "rx bitrate"),
            tx_bitrate=station_bitrate(fields, "tx bitrate"),
            web_port=relay.port if relay else None,
        ))
    return clients


def read_status(lan_ip: str, wifi_ip: str, device_ip: str, interface: str = "wlan0") -> list[tuple[str, str]]:
    labels = {"active": "Attivo", "inactive": "Disattivato", "failed": "Errore", "activating": "Avvio"}
    rows = [
        ("Ethernet", lan_ip),
        ("Hotspot AIRbridge", wifi_ip),
        ("Radio hotspot", hotspot_name(interface)),
        ("Indirizzo ASIAIR", device_ip),
    ]
    for label, unit in SERVICE_UNITS.items():
        rows.append((label, labels.get(command("systemctl", "is-active", unit), "Stato non disponibile")))
    try:
        neighbors = json.loads(command("ip", "-j", "-4", "neigh", "show", "to", device_ip, "dev", interface) or "[]")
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


def render_rows(rows: list[tuple[str, str]], *, indicators: bool = False, language: str = "it") -> str:
    parts = []
    for label, value in rows:
        led = f'<span class="led {STATUS_COLORS.get(value, "neutral")}" aria-hidden="true"></span>' if indicators else ""
        text = value.replace(" g ", " d ", 1) if label == "Raspberry acceso da" and language == "en" else translate(value, language)
        parts.append(f"<div><dt>{html.escape(translate(label, language))}</dt><dd>{led}{html.escape(text)}</dd></div>")
    return "".join(parts)


def read_updates() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def render_updates(state: dict, admin_url: str | None = None, language: str = "it") -> str:
    installed = valid_revision(str(state.get("installed_revision")))
    base = valid_revision(str(state.get("base_revision")))
    latest = valid_revision(str(state.get("latest_revision")))
    pending = state.get("pending_packages")
    if installed is None and base:
        airbridge = translate("Versione locale · base GitHub {revision}", language).format(revision=base[:7])
        if latest and latest != base:
            airbridge += " · " + translate("GitHub ora a {revision}", language).format(revision=latest[:7])
        elif latest is None:
            airbridge += " · " + translate("controllo GitHub non disponibile", language)
    elif latest is None:
        airbridge = "Controllo GitHub non disponibile" if state else "In attesa del primo controllo"
    elif installed is None:
        airbridge = translate("GitHub {revision} · versione installata non registrata", language).format(revision=latest[:7])
    elif installed == latest:
        airbridge = translate("Aggiornato · {revision}", language).format(revision=installed[:7])
    else:
        airbridge = translate("Aggiornamento disponibile · {installed} → {latest}", language).format(installed=installed[:7], latest=latest[:7])
    if type(pending) is not int or pending < 0:
        system = "Controllo APT non disponibile" if state else "In attesa del primo controllo"
    elif pending == 0:
        system = "Nessun pacchetto aggiornabile"
    elif pending == 1:
        system = "1 pacchetto aggiornabile"
    else:
        system = translate("{count} pacchetti aggiornabili", language).format(count=pending)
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
        f'<a class="cockpit-link" href="{html.escape(admin_url, quote=True)}">{translate("Gestisci aggiornamenti", language)}</a>'
        if admin_url else ""
    )
    return f'<section><h2>{translate("Aggiornamenti", language)}</h2><dl>{render_rows(rows, language=language)}</dl>{action}</section>'


def render_signal(signal: int | None) -> str:
    if signal is None:
        return ""
    strength = 1 + sum(signal >= threshold for threshold in (-75, -67, -55))
    bars = "".join(
        '<span class="bar lit"></span>' if index < strength else '<span class="bar"></span>'
        for index in range(4)
    )
    return f'<span class="signal level-{strength}"><span class="bars" aria-hidden="true">{bars}</span>{signal} dBm</span>'


def format_bytes(total: int, language: str = "it") -> str:
    for scale, unit in ((1024 ** 3, "GiB"), (1024 ** 2, "MiB"), (1024, "KiB")):
        if total >= scale:
            value = f"{total / scale:.1f}"
            return (value.replace(".", ",") if language == "it" else value) + f" {unit}"
    return f"{total} B"


def render_client_metrics(client: WifiClient, language: str = "it") -> str:
    rows = []
    for direction, label, total, packets, bitrate in (
        ("RX", "Ricezione del Raspberry", client.rx_bytes, client.rx_packets, client.rx_bitrate),
        ("TX", "Trasmissione del Raspberry", client.tx_bytes, client.tx_packets, client.tx_bitrate),
    ):
        traffic = " · ".join(value for value in (
            format_bytes(total, language) if total is not None else None,
            f"{packets:,}".replace(",", " " if language == "it" else ",") + " " + translate("pacchetti", language)
            if packets is not None else None,
        ) if value is not None)
        if bitrate and language == "en":
            bitrate = bitrate.replace(",", ".")
        if traffic or bitrate:
            rows.append(
                f'<tr><th scope="row"><abbr title="{translate(label, language)}">{direction}</abbr></th>'
                f"<td>{traffic or '—'}</td><td>{bitrate or '—'}</td></tr>"
            )
    return (
        f'<table class="metrics" aria-label="{translate("Statistiche Wi-Fi", language)}">'
        f'<thead><tr><th></th><th scope="col">{translate("Traffico totale", language)}</th>'
        f'<th scope="col">{translate("Velocità link", language)}</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>' if rows else ""
    )


def render_client(client: WifiClient, lan_ip: str | None, language: str = "it") -> str:
    link = (
        f'<a class="cockpit-link" href="http://{html.escape(lan_ip, quote=True)}:{client.web_port}/">{translate("Apri gestione", language)}</a>'
        if lan_ip and client.web_port else ""
    )
    return (
        f'<li><div><strong>{html.escape(client.name)}</strong><span class="address">{html.escape(client.address)}</span>'
        f"{link}</div>{render_client_metrics(client, language)}{render_signal(client.signal_dbm)}</li>"
    )


def render_usage(label: str, percent: float | None, detail: str = "", *, language: str = "it") -> str:
    label = translate(label, language)
    if percent is None:
        return f'<div><dt>{label}</dt><dd>{translate("Non disponibile", language)}</dd></div>'
    return (
        f'<div><dt>{label}</dt><dd class="resource-value">'
        f'<span>{percent:.0f}%{detail}</span>'
        f'<progress aria-label="{label}" max="100" value="{percent:.1f}"></progress></dd></div>'
    )


def render_settings(
    adapter: str, wifi_settings_url: str | None, update_admin_url: str | None, language: str,
) -> bytes:
    def action(label: str, url: str) -> str:
        return f'<a class="action" href="{html.escape(url, quote=True)}">{translate(label, language)}</a>'

    locale_links = language_links("/settings", language)
    language_panel = (
        f'<section aria-labelledby="language"><h2 id="language">{translate("Lingua dell’interfaccia", language)}</h2>'
        f'<p>{translate("La scelta viene salvata in questo browser.", language)}</p>{locale_links}</section>'
        if locale_links else ""
    )
    wifi_action = (
        action("Impostazioni Wi-Fi", wifi_settings_url) if wifi_settings_url
        else f'<p>{translate("Gestione della radio dal browser non attiva.", language)}</p>'
    )
    update_panel = (
        f'<p>{translate("La gestione degli aggiornamenti richiede l’accesso amministrativo.", language)}</p>'
        + action("Gestisci aggiornamenti", update_admin_url) if update_admin_url
        else f'<p>{translate("Gestione degli aggiornamenti dal browser non attiva.", language)}</p>'
    )
    return f"""<!doctype html>
<html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{translate("Impostazioni", language)} · AIRbridge</title>
<link rel="icon" href="/status-assets/asiair-favicon.png">
<style>
:root{{color-scheme:dark;font:16px system-ui,sans-serif;background:#090f16;color:#edf5fa;--line:#253544;--muted:#a9bac9;--accent:#77e9c7}}
*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(ellipse at 18% 0%,#152c32 0,transparent 58%);min-height:100vh}}
main{{max-width:48rem;margin:auto;padding:clamp(1rem,5vw,3rem) clamp(1rem,4vw,2rem)}}
a{{color:var(--accent)}}h1{{margin:.7rem 0 1.4rem;font-size:clamp(1.8rem,6vw,2.7rem);line-height:1.12}}
section{{background:#111c27;border:1px solid var(--line);border-radius:1rem;padding:1.15rem 1.25rem;margin-bottom:.9rem}}
h2{{margin:0 0 .45rem;font-size:1.05rem}}p{{margin:0 0 .75rem;color:var(--muted)}}p:last-child{{margin-bottom:0}}
.action,.language a{{display:inline-block;background:#0b141e;border:1px solid var(--line);border-radius:.5rem;padding:.45rem .7rem;text-decoration:none}}
.action:hover,.action:focus-visible,.language a:hover,.language a:focus-visible{{border-color:var(--accent)}}
.language [aria-current]{{background:var(--accent);border-color:var(--accent);color:#091613;font-weight:650}}
</style></head><body><main>
<a href="/">{translate("Torna alla pagina di stato", language)}</a>
<h1>{translate("Impostazioni", language)}</h1>
{language_panel}
<section aria-labelledby="hotspot"><h2 id="hotspot">{translate("Hotspot Wi-Fi", language)}</h2>
<p>{translate("Adattatore in uso", language)} · {html.escape(translate(adapter, language))}</p>{wifi_action}</section>
<section aria-labelledby="updates"><h2 id="updates">{translate("Aggiornamenti", language)}</h2>{update_panel}</section>
</main></body></html>""".encode()


def render_page(
    rows: list[tuple[str, str]], observed_at: str, clients: list[WifiClient] | None = None,
    cockpit_url: str | None = None,
    updates: dict | None = None,
    update_admin_url: str | None = None,
    lan_ip: str | None = None,
    usage: SystemUsage = SystemUsage(None, None),
    language: str = "it",
) -> bytes:
    services = [row for row in rows if row[0] in SERVICE_UNITS or row[0] == NETWORK_STATE]
    network = [row for row in rows if row[0] not in SERVICE_UNITS and row[0] != NETWORK_STATE]
    memory_row = render_usage("Memoria RAM", None, language=language)
    if usage.memory is not None:
        used, total = usage.memory
        memory_row = render_usage("Memoria RAM", used * 100 / total, f" · {used / 1024:.0f} / {total / 1024:.0f} MiB", language=language)
    if clients is None:
        station_list = f'<p class="empty">{translate("Stato delle associazioni non disponibile.", language)}</p>'
    elif clients:
        stations = "".join(render_client(client, lan_ip, language) for client in clients)
        station_list = f'<ul class="clients">{stations}</ul>'
    else:
        station_list = f'<p class="empty">{translate("Nessun dispositivo associato.", language)}</p>'
    cockpit_link = (
        f'<a class="cockpit-link" href="{html.escape(cockpit_url, quote=True)}">{translate("Apri AIRcockpit", language)}</a>'
        if cockpit_url else ""
    )
    alpaca_logo = (
        '<a href="https://ascom-standards.org/" target="_blank" rel="noopener noreferrer">'
        '<img src="/status-assets/alpaca-logo.png" alt="ASCOM Alpaca"></a>'
        if Path(__file__).with_name("status_assets").joinpath("alpaca-logo.png").is_file() else ""
    )
    return f"""<!doctype html>
<html lang="{language}"><head><meta charset="utf-8">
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
.header-actions{{display:flex;flex-wrap:wrap;gap:.45rem}}
.cockpit-link{{background:#0b141e;color:var(--accent);border:1px solid var(--line);border-radius:.5rem;padding:.38rem .65rem;font-size:.83rem;text-decoration:none}}
.cockpit-link:hover,.cockpit-link:focus-visible{{border-color:var(--accent)}}
section .cockpit-link{{display:inline-block;margin-top:.4rem}}
.protocol-reference{{display:flex;align-items:center;gap:.65rem;margin-top:.7rem;color:var(--muted);font-size:.82rem}}
.protocol-reference img{{display:block;width:4.5rem;height:auto}}
.protocol-reference a{{color:var(--accent)}}
.panels{{display:grid;grid-template-columns:1.25fr 1fr;gap:1rem;margin-bottom:1rem}}
main > section + section{{margin-top:1rem}}
section{{background:#111c27;border:1px solid var(--line);border-radius:1rem;padding:1.15rem 1.25rem;min-width:0}}
h2{{font-size:1.05rem;margin:0 0 .7rem;letter-spacing:.01em}}
dl,.clients{{margin:0;padding:0}}
dl div,.clients li{{display:flex;align-items:center;justify-content:space-between;gap:.5rem 1rem;padding:.7rem 0;border-top:1px solid var(--line)}}
dt,.address{{color:var(--muted)}}dd{{margin:0;text-align:right;font-variant-numeric:tabular-nums}}
.resource-value{{display:grid;justify-items:end;gap:.28rem}}
.resource-value progress{{display:block;width:8rem;max-width:100%;height:.45rem;accent-color:var(--accent)}}
.led{{display:inline-block;width:.58rem;height:.58rem;border-radius:50%;margin-right:.48rem;background:var(--led,#8392a1);box-shadow:0 0 .7rem color-mix(in srgb,var(--led,#8392a1) 45%,transparent)}}
.green{{--led:#5fe8a6}}.amber{{--led:#ffcd77}}.red{{--led:#ff8c90}}
.clients strong{{font-size:.97rem;overflow-wrap:anywhere}}.address{{display:block;font-size:.83rem;font-variant-numeric:tabular-nums;margin-top:.18rem}}
.clients li{{flex-wrap:wrap}}
.metrics{{border-collapse:collapse;font-size:.82rem;font-variant-numeric:tabular-nums;text-align:left}}
.metrics th,.metrics td{{padding:.1rem .7rem .1rem 0}}
.metrics thead,.metrics tbody th{{color:var(--muted)}}
.signal{{display:flex;align-items:center;gap:.65rem;white-space:nowrap;color:var(--muted);font-size:.82rem;font-variant-numeric:tabular-nums}}
.bars{{display:inline-flex;align-items:end;gap:3px;height:20px;flex-shrink:0}}
.bar{{width:4px;height:30%;border-radius:2px;background:#374b5b}}
.bar:nth-child(2){{height:50%}}.bar:nth-child(3){{height:75%}}.bar:nth-child(4){{height:100%}}
.lit{{background:var(--accent)}}.level-1 .lit{{background:#ff8c90}}.level-2 .lit{{background:#ffcd77}}
@media(max-width:640px){{.panels{{grid-template-columns:1fr}}header::before{{opacity:.64}}header p{{max-inline-size:66%;font-size:.76rem}}}}
</style></head><body><main>
<header><h1>AIRbridge</h1><p>{translate("Aggiornato alle", language)} {html.escape(observed_at)} UTC</p>
<nav class="header-actions"><a class="cockpit-link" href="/settings">{translate("Impostazioni", language)}</a>{cockpit_link}</nav></header>
<div class="panels">
<section><h2>{translate("Stato dei servizi", language)}</h2><dl>{render_rows(services, indicators=True, language=language)}</dl>
<div class="protocol-reference">{alpaca_logo}
<a href="https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html" target="_blank" rel="noopener noreferrer">{translate("Specifiche ufficiali Alpaca", language)}</a></div></section>
<section><h2>{translate("Rete e sistema", language)}</h2><dl>{render_rows(network, language=language)}{render_usage("CPU · media 10 s", usage.cpu_percent, language=language)}{memory_row}</dl></section>
</div>
<section><h2>{translate("Dispositivi connessi all’hotspot", language)}</h2>{station_list}</section>
<section><h2>{translate("Diagnostica di rete", language)}</h2><a class="cockpit-link" href="/diagnostics">{translate("Apri diagnostica", language)}</a></section>
{render_updates(updates or {}, update_admin_url, language)}
</main></body></html>""".encode()


def make_status_handler(args: argparse.Namespace, cpu: CpuUsage | None = None) -> type[BaseHTTPRequestHandler]:
    diagnostic_lock = Lock()

    class StatusHandler(BaseHTTPRequestHandler):
        timeout = 8

        def authorize_diagnostic(self) -> bool:
            host = f"{args.lan_ip}:{self.server.server_port}"
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
                or self.headers.get("X-AIRbridge-Diagnostic") != "1"
            ):
                self.send_error(403)
                return False
            return True

        def do_POST(self) -> None:
            if self.path != "/diagnostics/upload":
                self.send_error(404)
                return
            if not self.authorize_diagnostic():
                return
            if self.headers.get("Transfer-Encoding") or self.headers.get_all("Content-Length") != [str(DIAGNOSTIC_SIZE)]:
                self.send_error(400)
                return
            if not diagnostic_lock.acquire(blocking=False):
                self.send_error(429)
                return
            try:
                remaining = DIAGNOSTIC_SIZE
                deadline = monotonic() + 15
                while remaining:
                    time_left = deadline - monotonic()
                    if time_left <= 0:
                        self.send_error(408)
                        return
                    self.connection.settimeout(min(self.timeout, time_left))
                    chunk = self.rfile.read1(min(remaining, 64 * 1024))
                    if not chunk:
                        self.send_error(400)
                        return
                    remaining -= len(chunk)
                self.send_payload(b"", "application/octet-stream", "no-store")
            except OSError:
                return
            finally:
                diagnostic_lock.release()

        def get_diagnostic(self) -> None:
            if not self.authorize_diagnostic():
                return
            if self.path == "/diagnostics/ping":
                self.send_payload(b"", "application/octet-stream", "no-store")
                return
            if self.path not in {"/diagnostics/download", "/diagnostics/links"}:
                self.send_error(404)
                return
            if not diagnostic_lock.acquire(blocking=False):
                self.send_error(429)
                return
            try:
                if self.path == "/diagnostics/download":
                    self.send_payload(DIAGNOSTIC_DATA, "application/octet-stream", "no-store")
                else:
                    interface = hotspot_interface()
                    payload = {
                        "wifi": wifi_latency(args.device_ip, interface),
                        "traffic": wifi_traffic(args.device_ip, interface),
                        "relay_ms": relay_latency(),
                    }
                    self.send_payload(json.dumps(payload).encode(), "application/json", "no-store")
            except OSError:
                return
            finally:
                diagnostic_lock.release()

        def do_GET(self) -> None:
            path = self.path.partition("?")[0]
            if path == "/diagnostics":
                language, cookie = language_for(self.headers, self.path)
                self.send_payload(
                    translate_diagnostics(DIAGNOSTIC_PAGE.decode(), language).encode(),
                    "text/html; charset=utf-8", "no-store", language, cookie,
                )
                return
            if self.path.startswith("/diagnostics/"):
                self.get_diagnostic()
                return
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
            if path not in {"/", "/settings"}:
                self.send_error(404)
                return
            language, cookie = language_for(self.headers, self.path)
            interface = hotspot_interface()
            admin_url = (
                f"https://{args.lan_ip}:8443/"
                if Path("/etc/airbridge-update-admin-enabled").is_file() else None
            )
            if path == "/settings":
                wifi_url = (
                    admin_url + "wifi"
                    if admin_url and Path("/usr/local/lib/airbridge/hotspot_switch.py").is_file() else None
                )
                payload = render_settings(hotspot_name(interface), wifi_url, admin_url, language)
                self.send_payload(payload, "text/html; charset=utf-8", "no-store", language, cookie)
                return
            stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
            clients = wifi_clients(
                command("iw", "dev", interface, "station", "dump", require_success=True),
                command("ip", "-j", "-4", "neigh", "show", "dev", interface),
                args.device_ip,
                vendors=read_vendor_registry(),
                labels=read_client_labels(),
                web_relays=read_client_web_relays(),
                language=language,
            )
            payload = render_page(
                read_status(args.lan_ip, args.wifi_ip, args.device_ip, interface), stamp, clients,
                cockpit_url=aircockpit_url(args.lan_ip),
                updates=read_updates(),
                lan_ip=args.lan_ip,
                usage=SystemUsage(cpu.percent if cpu is not None else None, memory_usage()),
                update_admin_url=admin_url,
                language=language,
            )
            self.send_payload(payload, "text/html; charset=utf-8", "no-store", language, cookie)

        def send_payload(
            self, payload: bytes, content_type: str, cache_control: str,
            language: str | None = None, cookie: str | None = None,
        ) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", cache_control)
            self.send_header("Content-Length", str(len(payload)))
            if language:
                self.send_header("Content-Language", language)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return StatusHandler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan-ip", required=True)
    parser.add_argument("--wifi-ip", required=True)
    parser.add_argument("--device-ip", required=True)
    args = parser.parse_args()
    cpu = CpuUsage()
    stop = Event()
    with ThreadingHTTPServer((args.lan_ip, 8080), make_status_handler(args, cpu)) as server:
        worker = Thread(target=cpu.run, args=(stop,), daemon=True)
        worker.start()
        try:
            server.serve_forever()
        finally:
            stop.set()
            worker.join()


if __name__ == "__main__":
    main()
