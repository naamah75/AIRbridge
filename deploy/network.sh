# Shared by the installer and the gateway service scripts.

network_source=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)

select_airbridge_lan() {
    lan_interface=$(LC_ALL=C python3 "$network_source/airbridge/install_network.py" lan) || return
    lan_address=$(ip -o -4 address show dev "$lan_interface" scope global | awk 'NR == 1 { print $4 }') || return
    if [[ -z $lan_address ]]; then
        printf 'AIRbridge: no IPv4 address on %s.\n' "$lan_interface" >&2
        return 1
    fi
}

select_airbridge_wifi() {
    wifi_interface=$(LC_ALL=C python3 "$network_source/airbridge/install_network.py" wifi)
}

select_airbridge_dns() {
    dns_server=${AIRBRIDGE_DNS_SERVER:-}
    if [[ -z $dns_server ]]; then
        dns_server=$(nmcli -g IP4.DNS device show "$lan_interface" | sed -n '1p') || dns_server=
    fi
    if ! python3 -c 'import ipaddress, sys; ip = ipaddress.IPv4Address(sys.argv[1]); sys.exit(ip.is_loopback or ip.is_unspecified)' "$dns_server" 2>/dev/null; then
        printf 'No usable IPv4 DNS on %s. Set --dns ADDRESS with --internet.\n' "$lan_interface" >&2
        return 1
    fi
}
