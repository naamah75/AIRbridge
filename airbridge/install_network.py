"""Resolve the LAN and hotspot adapters before provisioning AIRbridge."""

import argparse
import json
import os
import subprocess
from pathlib import Path

if __package__:
    from .wifi_config import configured_interface, INTERFACE_FILE, INTERFACE_NAME, LAN_INTERFACE_FILE, nmcli
else:
    from wifi_config import configured_interface, INTERFACE_FILE, INTERFACE_NAME, LAN_INTERFACE_FILE, nmcli


def ip_json(*args: str) -> list:
    return json.loads(subprocess.check_output(["ip", "-j", "-4", *args], timeout=5))


def choose_lan(addresses: list, routes: list, wireless: set[str], preferred: str = "") -> str:
    candidates = {
        row["ifname"] for row in addresses
        if INTERFACE_NAME.fullmatch(row["ifname"]) and row["ifname"] not in wireless
        and "UP" in row.get("flags", ()) and any(address["scope"] == "global" for address in row.get("addr_info", ()))
    }
    if preferred:
        if preferred in candidates:
            return preferred
        raise ValueError(f"LAN interface {preferred!r} must be up, non-wireless and have an IPv4 address.")
    routed = {route.get("dev") for route in routes} & candidates
    available = routed or candidates
    if len(available) == 1:
        return available.pop()
    if not available:
        raise ValueError("No wired LAN interface with an IPv4 address found. Check the Ethernet connection.")
    raise ValueError(f"Several LAN interfaces found ({', '.join(sorted(available))}). Specify --lan.")


def choose_wifi(candidates: list[str], preferred: str = "") -> str:
    if preferred:
        if preferred in candidates:
            return preferred
        raise ValueError(f"Wi-Fi interface {preferred!r} must be managed by NetworkManager and support AP mode.")
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise ValueError("No NetworkManager-managed Wi-Fi adapter supports AP mode.")
    raise ValueError(f"Several AP-capable Wi-Fi interfaces found ({', '.join(candidates)}). Specify --wifi.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("lan", "wifi"))
    args = parser.parse_args()
    try:
        if args.role == "lan":
            addresses = ip_json("address", "show")
            wireless = {
                row["ifname"] for row in addresses
                if any((Path("/sys/class/net", row["ifname"], entry).exists())
                       for entry in ("wireless", "phy80211"))
            }
            preferred = os.environ.get("AIRBRIDGE_LAN_INTERFACE") or configured_interface(LAN_INTERFACE_FILE)
            print(choose_lan(addresses, [] if preferred else ip_json("route", "show", "default"), wireless, preferred))
        else:
            candidates = []
            for row in nmcli("-t", "-f", "DEVICE,TYPE,STATE", "device", "status").splitlines():
                fields = row.split(":")
                if len(fields) != 3:
                    continue
                name, kind, state = fields
                if kind == "wifi" and state not in {"unmanaged", "unavailable"} and INTERFACE_NAME.fullmatch(name):
                    if nmcli("-g", "WIFI-PROPERTIES.AP", "device", "show", name) == "yes":
                        candidates.append(name)
            preferred = os.environ.get("AIRBRIDGE_WIFI_INTERFACE") or configured_interface(INTERFACE_FILE)
            if not preferred:
                try:
                    preferred = nmcli("-g", "connection.interface-name", "connection", "show", "airbridge-hotspot")
                except subprocess.CalledProcessError:
                    pass
            print(choose_wifi(candidates, preferred))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"AIRbridge: {error}\n")


if __name__ == "__main__":
    main()
