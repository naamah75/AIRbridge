#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: sudo bash install.sh [--mac ASIAIR_WIFI_MAC] [--internet]

Run on a Raspberry Pi with Ethernet connected to the home LAN.
Interactive setup asks for the Wi-Fi MAC and whether to enable Telescope Network.
Without --internet, unattended setup uses local mode on a new installation.
EOF
}

mac=
internet=no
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

if ((EUID != 0)); then
    printf 'Run this installer with sudo.\n' >&2
    exit 1
fi

source_dir=$(cd -- "$(dirname -- "$0")" && pwd)
if ! command -v nmcli >/dev/null || ! command -v python3 >/dev/null; then
    printf 'Raspberry Pi OS with NetworkManager and Python 3 is required.\n' >&2
    exit 1
fi
home_address=$(ip -o -4 address show dev eth0 scope global | awk 'NR == 1 { print $4 }')
if [[ -z $home_address ]]; then
    printf 'Connect Ethernet to your home router and wait for an IPv4 address.\n' >&2
    exit 1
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

packages=()
if [[ ! -x /usr/sbin/dnsmasq ]]; then packages+=(dnsmasq-base); fi
if [[ ! -x /usr/sbin/iw ]]; then packages+=(iw); fi
if [[ ! -r /usr/share/ieee-data/oui.csv ]]; then packages+=(ieee-data); fi
if ! command -v avahi-browse >/dev/null; then packages+=(avahi-utils); fi
if ! command -v openssl >/dev/null; then packages+=(openssl); fi
if [[ $internet == yes && ! -x /usr/sbin/nft ]]; then packages+=(nftables); fi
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

printf '\nAIRbridge status page: http://%s:8080/\n' "${home_address%/*}"
printf 'Connect the ASIAIR to the AIRbridge hotspot in Station Mode.\n'
printf 'To view the hotspot password locally, run:\n'
printf '  sudo nmcli --show-secrets -g 802-11-wireless-security.psk connection show airbridge-hotspot\n'
if systemctl is-active --quiet airbridge-internet.service; then
    printf 'For Telescope Network, reconnect ASIAIR to renew DHCP, then use the official app.\n'
fi
