#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID != 0 || $# != 0 ]]; then
    printf 'Usage: sudo bash deploy/enable-alpaca-relay.sh\n' >&2
    exit 2
fi

source_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$source_dir/deploy/network.sh"
select_airbridge_lan
home_ip=${lan_address%/*}
home_network=$(python3 -c 'import ipaddress, sys; print(ipaddress.IPv4Interface(sys.argv[1]).network)' "$lan_address")
install -d -m 0755 /usr/local/lib/airbridge
install -m 0644 "$source_dir/airbridge/alpaca_relay.py" /usr/local/lib/airbridge/

cat > /etc/systemd/system/airbridge-alpaca.service <<EOF
[Unit]
Description=AIRbridge Alpaca discovery and TCP relay
After=network-online.target airbridge-dhcp.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 /usr/local/lib/airbridge/alpaca_relay.py --interface $lan_interface --home-network $home_network --home-ip $home_ip --wifi-ip 192.168.77.1 --device-ip 192.168.77.10
DynamicUser=yes
AmbientCapabilities=CAP_NET_RAW
CapabilityBoundingSet=CAP_NET_RAW
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
RestrictAddressFamilies=AF_INET AF_UNIX
Restart=on-failure
RestartSec=2s

[Install]
WantedBy=multi-user.target
EOF
systemd-analyze verify /etc/systemd/system/airbridge-alpaca.service
systemctl daemon-reload
systemctl enable --now airbridge-alpaca.service
systemctl restart airbridge-alpaca.service
