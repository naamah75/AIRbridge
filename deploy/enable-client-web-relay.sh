#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# -lt 3 || $# -gt 4 ]]; then
    printf 'Usage: sudo bash %s <client-mac> <hotspot-ip> <lan-port> [device-http-port]\n' "$0" >&2
    exit 2
fi

mac=${1,,}
device_ip=$2
lan_port=$3
device_port=${4:-80}
source_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
lan_address=$(ip -o -4 addr show dev eth0 scope global | awk 'NR == 1 {print $4}')
wifi_interface=wlan0
if [[ -f /etc/airbridge/wifi-interface ]]; then
    read -r wifi_interface < /etc/airbridge/wifi-interface
fi
[[ $wifi_interface =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}$ ]]
wifi_address=$(ip -o -4 addr show dev "$wifi_interface" scope global | awk 'NR == 1 {print $4}')
lan_ip=${lan_address%/*}
wifi_ip=${wifi_address%/*}

if [[ ! $mac =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ || ! $lan_port =~ ^[1-9][0-9]{0,4}$ || ! $device_port =~ ^[1-9][0-9]{0,4}$ ]]; then
    printf 'Invalid MAC address or port.\n' >&2
    exit 2
fi
python3 - "$lan_ip" "$wifi_address" "$device_ip" "$lan_port" "$device_port" <<'PY'
from ipaddress import IPv4Address, IPv4Interface
from sys import argv

lan, hotspot, client, lan_port, device_port = IPv4Address(argv[1]), IPv4Interface(argv[2]), IPv4Address(argv[3]), int(argv[4]), int(argv[5])
if hotspot.network.prefixlen != 24 or client not in hotspot.network or client in (hotspot.ip, hotspot.network.network_address, hotspot.network.broadcast_address) or lan in hotspot.network:
    raise SystemExit("The relay requires a client address in the separate /24 hotspot network.")
if not 1024 <= lan_port <= 65535 or not 1 <= device_port <= 65535:
    raise SystemExit("Port out of range.")
PY

systemctl is-active --quiet airbridge-status.service
unit="airbridge-client-web-$lan_port"
dest=/usr/local/lib/airbridge
config=/etc/airbridge/client-web-relays.json
stage=$(mktemp -d)
trap 'rm -f -- "$stage/$unit.socket" "$stage/$unit.service" "$stage/client-web-relays.json"; rmdir -- "$stage"' EXIT

python3 - "$config" "$stage/client-web-relays.json" "$mac" "$lan_port" "$device_ip" <<'PY'
import json
from pathlib import Path
from sys import argv

config, output, mac, port, address = Path(argv[1]), Path(argv[2]), argv[3], int(argv[4]), argv[5]
ports = json.loads(config.read_text()) if config.exists() else {}
if not isinstance(ports, dict):
    raise SystemExit("Invalid relay configuration.")
registered_ports = {client: value.get("port") if isinstance(value, dict) else value for client, value in ports.items()}
if (mac in registered_ports and registered_ports[mac] != port) or any(client != mac and value == port for client, value in registered_ports.items()):
    raise SystemExit("This client or LAN port already has a different relay.")
ports[mac] = {"port": port, "address": address}
output.write_text(json.dumps(ports, indent=2) + "\n")
PY

cat > "$stage/$unit.socket" <<EOF
[Unit]
Description=AIRbridge LAN web socket on port $lan_port
After=NetworkManager.service

[Socket]
ListenStream=$lan_ip:$lan_port
BindToDevice=eth0

[Install]
WantedBy=sockets.target
EOF
cat > "$stage/$unit.service" <<EOF
[Unit]
Description=AIRbridge web relay on port $lan_port

[Service]
DynamicUser=yes
ExecStart=/usr/bin/python3 $dest/client_relay.py --mac $mac --wifi-ip $wifi_ip --device-ip $device_ip --device-port $device_port
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
RestrictAddressFamilies=AF_INET AF_UNIX AF_NETLINK
EOF

install -m 0644 "$source_dir/airbridge/client_relay.py" "$dest/"
install -m 0644 "$source_dir/airbridge/wifi_config.py" "$dest/"
systemd-analyze verify "$stage/$unit.socket" "$stage/$unit.service"
install -m 0644 "$stage/$unit.socket" "$stage/$unit.service" /etc/systemd/system/
systemctl daemon-reload
systemctl start "$unit.socket"
systemctl try-restart "$unit.service"
systemctl enable "$unit.socket"
install -m 0644 "$stage/client-web-relays.json" "$config"
printf 'LAN management page at http://%s:%s/\n' "$lan_ip" "$lan_port"
