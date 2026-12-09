#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 1 || ! $1 =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]]; then
    printf 'Uso: sudo bash raspberry-pi.sh MAC_ASIAIR\n' >&2
    exit 2
fi

export LC_ALL=C
asiair_mac=$1
hotspot_profile=airbridge-hotspot
source "$(dirname -- "$0")/network.sh"
select_airbridge_lan
select_airbridge_wifi
ports=(4400 4700 4800 4801 4900)
home_ip=${lan_address%/*}
dnsmasq=$(command -v dnsmasq)
dhcp_group=$(id -gn nobody)
proxy=/usr/lib/systemd/systemd-socket-proxyd
if [[ ! -x $proxy ]]; then proxy=/lib/systemd/systemd-socket-proxyd; fi

if [[ ! -x $proxy ]]; then
    printf 'AIRbridge requires systemd-socket-proxyd.\n' >&2
    exit 1
fi
if [[ $(nmcli -g WIFI-PROPERTIES.AP device show "$wifi_interface") != yes ]]; then
    printf '%s non indica supporto per la modalità AP.\n' "$wifi_interface" >&2
    exit 1
fi
if [[ -n $(ip -4 route show match 192.168.77.0/24 | grep -vF "192.168.77.0/24 dev $wifi_interface " | grep -v '^default ') ]]; then
    printf 'La sottorete 192.168.77.0/24 è già raggiungibile.\n' >&2
    exit 1
fi

if old_wifi=$(nmcli -g connection.interface-name connection show "$hotspot_profile" 2>/dev/null); then
    if [[ -n $old_wifi && $old_wifi != "$wifi_interface" ]]; then
        printf 'The hotspot already uses %s. Use AIRbridge Wi-Fi settings to move it to %s.\n' "$old_wifi" "$wifi_interface" >&2
        exit 1
    fi
else
    # Imager may already contain the chosen SSID and password as a client profile.
    wifi_psk=$(nmcli --escape no --show-secrets -g 802-11-wireless-security.psk connection show netplan-wlan0-AIRbridge 2>/dev/null || true)
    if [[ ${#wifi_psk} -lt 8 ]]; then
        wifi_psk=$(openssl rand -hex 12)
        printf 'HOTSPOT_PASSWORD_GENERATED\n'
    else
        printf 'HOTSPOT_PASSWORD_IMAGER\n'
    fi
    # Escape the key for NetworkManager's root-only keyfile.
    wifi_psk=$(printf '%s' "$wifi_psk" | sed -e 's/\\/\\\\/g' -e 's/ /\\s/g')
    profile_file=$(mktemp /etc/NetworkManager/system-connections/.airbridge.XXXXXXXX)
    trap 'rm -f -- "$profile_file"' EXIT
    printf '%s\n' \
        '[connection]' 'id=airbridge-hotspot' 'type=wifi' "interface-name=$wifi_interface" \
        "uuid=$(cat /proc/sys/kernel/random/uuid)" 'autoconnect-priority=100' \
        '[wifi]' 'ssid=AIRbridge' 'mode=ap' 'band=bg' 'channel=6' \
        '[wifi-security]' 'key-mgmt=wpa-psk' 'proto=rsn;' "psk=$wifi_psk" \
        '[ipv4]' 'method=manual' 'address1=192.168.77.1/24' 'never-default=true' \
        '[ipv6]' 'method=disabled' > "$profile_file"
    unset wifi_psk
    mv -- "$profile_file" /etc/NetworkManager/system-connections/airbridge-hotspot.nmconnection
    trap - EXIT
    nmcli connection load /etc/NetworkManager/system-connections/airbridge-hotspot.nmconnection
fi

if [[ $(nmcli -g GENERAL.CONNECTION device show "$wifi_interface") != "$hotspot_profile" ]]; then
    nmcli connection up "$hotspot_profile" ifname "$wifi_interface"
fi
for attempt in {1..10}; do
    if ip -4 -brief address show dev "$wifi_interface" | grep -F '192.168.77.1/24'; then
        break
    fi
    if [[ $attempt == 10 ]]; then
        printf '%s non ha ricevuto l’indirizzo statico dell’hotspot.\n' "$wifi_interface" >&2
        exit 1
    fi
    sleep 1
done

install -d -m 0755 /etc/airbridge
install -d -m 0755 /etc/airbridge/dhcp.d
printf '%s\n' "$lan_interface" > /etc/airbridge/lan-interface
printf '%s\n' "$wifi_interface" > /etc/airbridge/wifi-interface
chmod 0644 /etc/airbridge/{lan,wifi}-interface
install -d -o nobody -g "$dhcp_group" -m 0750 /var/lib/airbridge
cat > /etc/airbridge/dnsmasq.conf <<EOF
port=0
interface=$wifi_interface
bind-dynamic
user=nobody
group=$dhcp_group
dhcp-authoritative
dhcp-range=192.168.77.20,192.168.77.60,255.255.255.0,12h
dhcp-host=$asiair_mac,set:asiair,192.168.77.10
dhcp-option=option:router
dhcp-option=option:dns-server
dhcp-leasefile=/var/lib/airbridge/dnsmasq.leases
conf-dir=/etc/airbridge/dhcp.d,*.conf
EOF
"$dnsmasq" --test --conf-file=/etc/airbridge/dnsmasq.conf

cat > /etc/systemd/system/airbridge-dhcp.service <<EOF
[Unit]
Description=AIRbridge DHCP on the dedicated Wi-Fi interface
After=NetworkManager.service

[Service]
ExecStart=$dnsmasq --keep-in-foreground --conf-file=/etc/airbridge/dnsmasq.conf
Restart=on-failure
RestartSec=2s

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/airbridge-tcp@.socket <<EOF
[Unit]
Description=AIRbridge Ethernet listener on TCP %i

[Socket]
ListenStream=$home_ip:%i
BindToDevice=$lan_interface
FreeBind=yes

[Install]
WantedBy=sockets.target
EOF

cat > /etc/systemd/system/airbridge-tcp@.service <<EOF
[Unit]
Description=AIRbridge TCP %i relay to ASIAIR

[Service]
ExecStart=$proxy 192.168.77.10:%i
DynamicUser=yes
NoNewPrivileges=yes
EOF

chmod 0644 /etc/systemd/system/airbridge-dhcp.service \
    /etc/systemd/system/airbridge-tcp@.socket /etc/systemd/system/airbridge-tcp@.service

sockets=()
for port in "${ports[@]}"; do
    sockets+=("airbridge-tcp@$port.socket")
done
systemd-analyze verify airbridge-dhcp.service "${sockets[@]}"
systemctl daemon-reload
systemctl enable --now airbridge-dhcp.service "${sockets[@]}"
systemctl restart airbridge-dhcp.service
systemctl is-active airbridge-dhcp.service "${sockets[@]}"
