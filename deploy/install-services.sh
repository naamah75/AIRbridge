#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# -gt 1 || ($# == 1 && $1 != --internet) ]]; then
    printf 'Usage: sudo bash deploy/install-services.sh [--internet]\n' >&2
    exit 2
fi

source_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$source_dir/deploy/network.sh"
select_airbridge_lan
select_airbridge_wifi
home_ip=${lan_address%/*}
home_network=$(python3 -c 'import ipaddress, sys; print(ipaddress.IPv4Interface(sys.argv[1]).network)' "$lan_address")
wifi_ip=192.168.77.1
device_ip=192.168.77.10

systemctl is-active --quiet airbridge-dhcp.service
install -d -m 0755 /usr/local/lib/airbridge
install -m 0644 "$source_dir/airbridge/discovery.py" "$source_dir/airbridge/status_web.py" /usr/local/lib/airbridge/
install -m 0644 "$source_dir/airbridge/wifi_config.py" "$source_dir/airbridge/web_locale.py" /usr/local/lib/airbridge/
install -m 0644 "$source_dir/airbridge/update_check.py" "$source_dir/airbridge/update_source.py" /usr/local/lib/airbridge/
if git -C "$source_dir" diff --quiet HEAD -- && revision=$(git -C "$source_dir" rev-parse --verify HEAD 2>/dev/null); then
    printf '%s\n' "$revision" > /usr/local/lib/airbridge/revision
    chmod 0644 /usr/local/lib/airbridge/revision
else
    rm -f /usr/local/lib/airbridge/revision
fi
install -d -m 0755 /usr/local/lib/airbridge/status_assets
install -m 0644 "$source_dir/airbridge/status_assets/asiair-background.jpg" "$source_dir/airbridge/status_assets/asiair-favicon.png" /usr/local/lib/airbridge/status_assets/
install -m 0644 "$source_dir/airbridge/status_assets/alpaca-logo.png" /usr/local/lib/airbridge/status_assets/
if ! getent passwd airbridge-status >/dev/null; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin airbridge-status
fi
install -m 0644 "$source_dir/deploy/airbridge-update-check.service" "$source_dir/deploy/airbridge-update-check.timer" /etc/systemd/system/

cat > /etc/systemd/system/airbridge-discovery.service <<EOF
[Unit]
Description=AIRbridge UDP discovery
After=NetworkManager.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/lib/airbridge/discovery.py --interface $lan_interface --home-network $home_network --home-ip $home_ip --wifi-ip $wifi_ip --device-ip $device_ip
DynamicUser=yes
AmbientCapabilities=CAP_NET_RAW
CapabilityBoundingSet=CAP_NET_RAW
NoNewPrivileges=yes
RestrictAddressFamilies=AF_INET AF_UNIX
Restart=on-failure
RestartSec=2s

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/airbridge-status.service <<EOF
[Unit]
Description=AIRbridge local status page
After=NetworkManager.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/lib/airbridge/status_web.py --lan-ip $home_ip --wifi-ip $wifi_ip --device-ip $device_ip
User=airbridge-status
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
Restart=on-failure
RestartSec=3s

[Install]
WantedBy=multi-user.target
EOF

units=(airbridge-status.service airbridge-discovery.service)
if [[ $# == 1 ]]; then
    select_airbridge_dns
    nft=$(command -v nft)
    sysctl=$(command -v sysctl)
    cat > /etc/airbridge/internet.nft <<EOF
add table ip airbridge_internet
delete table ip airbridge_internet
table ip airbridge_internet {
    chain forward {
        type filter hook forward priority filter; policy accept;
        iifname "$wifi_interface" oifname "$lan_interface" ip saddr $device_ip ip daddr $dns_server udp dport 53 counter accept
        iifname "$wifi_interface" oifname "$lan_interface" ip saddr $device_ip ip daddr $dns_server tcp dport 53 counter accept
        iifname "$wifi_interface" oifname "$lan_interface" ip saddr $device_ip ip daddr != { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/3 } counter accept
        iifname "$wifi_interface" counter drop
        iifname "$lan_interface" oifname "$wifi_interface" ip daddr $device_ip ct state established,related counter accept
        oifname "$wifi_interface" counter drop
    }
    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        iifname "$wifi_interface" oifname "$lan_interface" ip saddr $device_ip counter masquerade
    }
}
EOF
    "$nft" --check --file /etc/airbridge/internet.nft
    cat > /etc/systemd/system/airbridge-internet.service <<EOF
[Unit]
Description=AIRbridge IPv4 Internet access for ASIAIR
After=NetworkManager.service nftables.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$nft --file /etc/airbridge/internet.nft
ExecStartPost=$sysctl -qw net.ipv4.ip_forward=1
ExecStop=$sysctl -qw net.ipv4.ip_forward=0
ExecStopPost=-$nft delete table ip airbridge_internet

[Install]
WantedBy=multi-user.target
EOF
    cat > /etc/airbridge/dhcp.d/internet.conf <<EOF
dhcp-option=tag:asiair,option:router,$wifi_ip
dhcp-option=tag:asiair,option:dns-server,$dns_server
EOF
    dnsmasq --test --conf-file=/etc/airbridge/dnsmasq.conf
    units+=(airbridge-internet.service)
fi

for unit in "${units[@]}"; do
    chmod 0644 "/etc/systemd/system/$unit"
done
systemd-analyze verify "${units[@]}"
systemctl daemon-reload
systemctl enable --now airbridge-update-check.timer
systemctl start --no-block airbridge-update-check.service
systemctl enable "${units[@]}"
systemctl restart "${units[@]}"
if [[ $# == 1 ]]; then
    systemctl restart airbridge-dhcp.service
fi
systemctl is-active "${units[@]}"
