#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: sudo bash install.sh [--mac ASIAIR_WIFI_MAC] [--lan INTERFACE] [--wifi INTERFACE]
                            [--internet] [--dns IPV4] [--check]

Run on Linux with systemd and NetworkManager. Unambiguous interfaces are detected automatically.
Use --check to print the selected interfaces without changing the system.
Interactive setup asks for the Wi-Fi MAC and whether to enable Telescope Network.
Without --internet, unattended setup uses local mode on a new installation.
EOF
}

mac=
internet=no
check_only=no
while (($#)); do
    case "$1" in
        --mac)
            if (($# < 2)); then usage >&2; exit 2; fi
            mac=$2
            shift 2
            ;;
        --internet)
            internet=yes
            shift
            ;;
        --dns)
            if (($# < 2)) || [[ ! $2 =~ ^[0-9.]+$ ]]; then usage >&2; exit 2; fi
            export AIRBRIDGE_DNS_SERVER=$2
            shift 2
            ;;
        --lan|--wifi)
            if (($# < 2)) || [[ ! $2 =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}$ ]]; then usage >&2; exit 2; fi
            if [[ $1 == --lan ]]; then
                export AIRBRIDGE_LAN_INTERFACE=$2
            else
                export AIRBRIDGE_WIFI_INTERFACE=$2
            fi
            shift 2
            ;;
        --check)
            check_only=yes
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            usage >&2
            exit 2
            ;;
    esac
done

if [[ $check_only != yes ]] && ((EUID != 0)); then
    printf 'Run this installer with sudo.\n' >&2
    exit 1
fi

source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
if ! command -v nmcli >/dev/null || ! command -v ip >/dev/null || ! command -v systemctl >/dev/null ||
   ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    printf 'AIRbridge requires systemd, NetworkManager, iproute2 and Python 3.11 or later.\n' >&2
    exit 1
fi
source "$source_dir/deploy/network.sh"
select_airbridge_lan
select_airbridge_wifi
printf 'LAN: %s (%s)\nHotspot: %s\n' "$lan_interface" "$lan_address" "$wifi_interface"
if [[ $check_only == yes ]]; then exit 0; fi
export AIRBRIDGE_LAN_INTERFACE=$lan_interface AIRBRIDGE_WIFI_INTERFACE=$wifi_interface
if [[ -f /etc/airbridge/lan-interface ]]; then
    read -r installed_lan < /etc/airbridge/lan-interface
    if [[ $installed_lan != "$lan_interface" ]]; then
        printf 'AIRbridge already uses %s for the LAN. Select that interface when reinstalling.\n' "$installed_lan" >&2
        exit 1
    fi
fi

if [[ -z $mac && -r /etc/airbridge/dnsmasq.conf ]]; then
    mac=$(awk -F '[=,]' '/^dhcp-host=/{ print $2; exit }' /etc/airbridge/dnsmasq.conf)
fi
if [[ -z $mac && -t 0 ]]; then
    printf 'Find the ASIAIR Wi-Fi MAC address in your router client list.\n'
    read -r -p 'ASIAIR Wi-Fi MAC (AA:BB:CC:DD:EE:FF): ' mac
fi
if [[ ! $mac =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]]; then
    printf 'Enter a valid ASIAIR Wi-Fi MAC address or pass it with --mac.\n' >&2
    exit 2
fi

if [[ $internet == no && -t 0 ]] && ! systemctl is-active --quiet airbridge-internet.service; then
    read -r -p 'Allow this ASIAIR to reach the Internet for Telescope Network? [y/N] ' response
    case "$response" in y|Y|yes|YES) internet=yes ;; esac
fi
if [[ $internet == yes ]]; then
    select_airbridge_dns
    export AIRBRIDGE_DNS_SERVER=$dns_server
fi

packages=()
if ! command -v dnsmasq >/dev/null; then packages+=(dnsmasq-base); fi
if ! command -v openssl >/dev/null; then packages+=(openssl); fi
if [[ $internet == yes ]] && ! command -v nft >/dev/null; then packages+=(nftables); fi
if command -v apt-get >/dev/null; then
    if ! command -v iw >/dev/null; then packages+=(iw); fi
    if ! command -v ping >/dev/null; then packages+=(iputils-ping); fi
    if [[ ! -r /usr/share/ieee-data/oui.csv ]]; then packages+=(ieee-data); fi
    if ! command -v avahi-browse >/dev/null; then packages+=(avahi-utils); fi
elif (("${#packages[@]}")); then
    printf 'Install dnsmasq, OpenSSL and (for Internet mode) nftables with your package manager, then rerun the installer.\n' >&2
    exit 1
fi
if ((${#packages[@]})); then
    apt-get update
    apt-get install -y "${packages[@]}"
fi

bash "$source_dir/deploy/raspberry-pi.sh" "$mac"
if [[ $internet == yes ]]; then
    bash "$source_dir/deploy/install-services.sh" --internet
else
    bash "$source_dir/deploy/install-services.sh"
fi

printf '\nAIRbridge status page: http://%s:8080/\n' "${lan_address%/*}"
printf 'Connect the ASIAIR to the AIRbridge hotspot in Station Mode.\n'
printf 'To view the hotspot password locally, run:\n'
printf '  sudo nmcli --show-secrets -g 802-11-wireless-security.psk connection show airbridge-hotspot\n'
if systemctl is-active --quiet airbridge-internet.service; then
    printf 'For Telescope Network, reconnect ASIAIR to renew DHCP, then use the official app.\n'
fi
