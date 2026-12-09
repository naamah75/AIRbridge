"""The interface assigned to the AIRbridge hotspot."""

import re
import subprocess
from pathlib import Path


INTERFACE_FILE = Path("/etc/airbridge/wifi-interface")
LAN_INTERFACE_FILE = Path("/etc/airbridge/lan-interface")
HOTSPOT_PROFILE = "airbridge-hotspot"
INTERFACE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}")


def configured_interface(path: Path) -> str:
    try:
        interface = path.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return ""
    return interface if INTERFACE_NAME.fullmatch(interface) else ""


def hotspot_interface() -> str:
    return configured_interface(INTERFACE_FILE) or "wlan0"


def nmcli(*args: str, timeout: int = 5) -> str:
    return subprocess.check_output(
        ["/usr/bin/nmcli", *args], text=True, timeout=timeout, stderr=subprocess.PIPE,
    ).strip()


def hotspot_name(interface: str) -> str:
    usb = "/usb" in str(Path("/sys/class/net", interface).resolve())
    kind = "Adattatore USB" if usb else "Wi-Fi integrato"
    try:
        product = nmcli("--escape", "no", "-g", "GENERAL.PRODUCT", "device", "show", interface)
        if product == "BCM43438 combo WLAN and Bluetooth Low Energy (BLE)":
            product = "Broadcom BCM43438"
        if product and product != "--":
            return f"{kind} · {product}"
    except (OSError, subprocess.SubprocessError):
        pass
    return kind


def hotspot_adapters() -> list[tuple[str, str]]:
    try:
        devices = nmcli("-t", "-f", "DEVICE,TYPE", "device", "status").splitlines()
    except (OSError, subprocess.SubprocessError):
        return []
    adapters = []
    for row in devices:
        name, _, kind = row.partition(":")
        if kind != "wifi" or not INTERFACE_NAME.fullmatch(name):
            continue
        try:
            ap = nmcli("-g", "WIFI-PROPERTIES.AP", "device", "show", name)
        except (OSError, subprocess.SubprocessError):
            continue
        if ap == "yes":
            adapters.append((name, hotspot_name(name)))
    return adapters
