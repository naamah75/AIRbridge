#!/usr/bin/python3
"""Privileged, narrowly scoped switch for the existing AIRbridge hotspot."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from .wifi_config import HOTSPOT_PROFILE, INTERFACE_FILE, INTERFACE_NAME, hotspot_adapters, nmcli
else:
    from wifi_config import HOTSPOT_PROFILE, INTERFACE_FILE, INTERFACE_NAME, hotspot_adapters, nmcli


DHCP = Path("/etc/airbridge/dnsmasq.conf")
FIREWALL = Path("/etc/airbridge/internet.nft")
DHCP_SERVICE = "airbridge-dhcp.service"
INTERNET_SERVICE = "airbridge-internet.service"
TELEMETRY_SERVICE = "airbridge-live-telemetry.service"


def systemctl(*args: str, check: bool = True) -> bool:
    return subprocess.run(
        ["/usr/bin/systemctl", *args], check=check, timeout=20,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    ).returncode == 0


def save(path: Path, content: str, mode: int = 0o644) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        temporary.chmod(mode)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def switch(target: str) -> None:
    if not INTERFACE_NAME.fullmatch(target) or target not in dict(hotspot_adapters()):
        raise ValueError("L’adattatore selezionato non è disponibile in modalità hotspot.")
    previous = nmcli("-g", "connection.interface-name", "connection", "show", HOTSPOT_PROFILE)
    if not INTERFACE_NAME.fullmatch(previous):
        raise ValueError("Il profilo hotspot esistente non ha un’interfaccia valida.")
    if target == previous:
        return
    target_profile = nmcli("-g", "GENERAL.CONNECTION", "device", "show", target)
    if target_profile not in {"", "--", "netplan-wlan0-AIRbridge"}:
        raise ValueError("L’adattatore selezionato è in uso da un’altra connessione.")

    dhcp = DHCP.read_text(encoding="utf-8")
    new_dhcp, count = re.subn(rf"(?m)^interface={re.escape(previous)}$", f"interface={target}", dhcp)
    if count != 1:
        raise ValueError("Configurazione DHCP dell’hotspot non riconosciuta.")
    firewall = FIREWALL.read_text(encoding="utf-8") if FIREWALL.is_file() else None
    new_firewall = firewall.replace(f'"{previous}"', f'"{target}"') if firewall is not None else None
    if firewall is not None and firewall == new_firewall:
        raise ValueError("Configurazione Internet dell’hotspot non riconosciuta.")
    internet_active = systemctl("is-active", "--quiet", INTERNET_SERVICE, check=False)
    telemetry_active = systemctl("is-active", "--quiet", TELEMETRY_SERVICE, check=False)
    if internet_active and firewall is None:
        raise ValueError("Configurazione Internet dell’hotspot mancante.")
    old_setting = INTERFACE_FILE.read_text(encoding="ascii") if INTERFACE_FILE.is_file() else None
    legacy = "netplan-wlan0-AIRbridge"
    legacy_autoconnect = None
    try:
        legacy_mode, legacy_ssid, legacy_auto = nmcli(
            "-g", "802-11-wireless.mode,802-11-wireless.ssid,connection.autoconnect",
            "connection", "show", legacy,
        ).splitlines()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    else:
        ssid = nmcli("-g", "802-11-wireless.ssid", "connection", "show", HOTSPOT_PROFILE)
        if legacy_mode == "infrastructure" and legacy_ssid == ssid:
            legacy_autoconnect = legacy_auto
    if target_profile == legacy and legacy_autoconnect is None:
        raise ValueError("L’adattatore selezionato è in uso da un’altra connessione.")

    def active_on(name: str) -> bool:
        try:
            return nmcli("-g", "GENERAL.CONNECTION", "device", "show", name) == HOTSPOT_PROFILE
        except subprocess.CalledProcessError:
            return False

    def activate(name: str) -> None:
        nmcli("--wait", "15", "connection", "up", HOTSPOT_PROFILE, "ifname", name, timeout=18)
        if not active_on(name):
            raise ValueError("L’hotspot non risulta attivo sulla radio selezionata.")
        address = subprocess.check_output(
            ["/usr/sbin/ip", "-j", "-4", "address", "show", "dev", name], timeout=5,
        )
        if not any(item.get("local") == "192.168.77.1" and item.get("prefixlen") == 24
                   for link in json.loads(address) for item in link["addr_info"]):
            raise ValueError("La radio selezionata non ha ricevuto l’indirizzo dell’hotspot.")

    try:
        if legacy_autoconnect == "yes":
            nmcli("connection", "modify", legacy, "connection.autoconnect", "no")
        if target_profile == legacy:
            nmcli("device", "disconnect", target)
        nmcli("connection", "modify", HOTSPOT_PROFILE, "connection.interface-name", target)
        if active_on(previous):
            nmcli("connection", "down", HOTSPOT_PROFILE)
        save(DHCP, new_dhcp, 0o600)
        if new_firewall is not None:
            save(FIREWALL, new_firewall, 0o600)
        if internet_active:
            systemctl("restart", INTERNET_SERVICE)
        activate(target)
        save(INTERFACE_FILE, target + "\n")
        systemctl("restart", DHCP_SERVICE)
        if telemetry_active:
            systemctl("restart", TELEMETRY_SERVICE)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        def rollback() -> None:
            if active_on(target):
                nmcli("connection", "down", HOTSPOT_PROFILE)
            save(DHCP, dhcp, 0o600)
            if firewall is not None:
                save(FIREWALL, firewall, 0o600)
            if old_setting is None:
                INTERFACE_FILE.unlink(missing_ok=True)
            else:
                save(INTERFACE_FILE, old_setting)
            if internet_active:
                systemctl("restart", INTERNET_SERVICE)
            nmcli("connection", "modify", HOTSPOT_PROFILE, "connection.interface-name", previous)
            activate(previous)
            if legacy_autoconnect == "yes":
                nmcli("connection", "modify", legacy, "connection.autoconnect", "yes")
            systemctl("restart", DHCP_SERVICE)
            if telemetry_active:
                systemctl("restart", TELEMETRY_SERVICE)

        try:
            rollback()
        except (OSError, ValueError, subprocess.SubprocessError):
            raise RuntimeError("Ripristino incompleto. Controlla l’hotspot dalla LAN.") from error
        raise ValueError("Cambio non riuscito. L’hotspot è tornato alla radio precedente.") from error


def main() -> None:
    import fcntl

    if os.geteuid() != 0 or len(sys.argv) != 2:
        raise SystemExit(2)
    try:
        with Path("/run/airbridge-wifi-switch.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            switch(sys.argv[1])
    except BlockingIOError:
        raise SystemExit("Un cambio di adattatore è già in corso.")
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error))
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("Impossibile leggere la configurazione dell’hotspot.")


if __name__ == "__main__":
    main()
