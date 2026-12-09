#!/usr/bin/env bash
set -euo pipefail
umask 077

source_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$source_dir/deploy/network.sh"
select_airbridge_lan
lan_ip=${lan_address%/*}
python3 -c 'from ipaddress import IPv4Address; import sys; IPv4Address(sys.argv[1])' "$lan_ip"
command -v openssl >/dev/null
command -v visudo >/dev/null

if ! getent passwd airbridge-updater >/dev/null; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin airbridge-updater
fi

config=/etc/airbridge-update-admin
install -d -m 0750 -o root -g airbridge-updater "$config"
tmp_dir=$(mktemp -d)
trap 'rm -f -- "$tmp_dir/key.pem" "$tmp_dir/cert.pem" "$tmp_dir/sudoers" "$tmp_dir/lan"; rmdir -- "$tmp_dir"' EXIT

if [[ ! -s "$config/password" ]]; then
    openssl rand -hex 18 > "$config/password"
fi
chown root:airbridge-updater "$config/password"
chmod 0640 "$config/password"

if [[ ! -s "$config/key.pem" || ! -s "$config/cert.pem" ]] ||
    ! openssl x509 -in "$config/cert.pem" -noout -checkip "$lan_ip" | grep -q 'does match' ||
    ! openssl x509 -in "$config/cert.pem" -noout -checkend 2592000; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 730 -subj '/CN=AIRbridge' \
        -addext "subjectAltName=IP:$lan_ip" -keyout "$tmp_dir/key.pem" -out "$tmp_dir/cert.pem"
    install -m 0640 -o root -g airbridge-updater "$tmp_dir/key.pem" "$config/key.pem"
    install -m 0644 "$tmp_dir/cert.pem" "$config/cert.pem"
fi

printf 'AIRBRIDGE_LAN_IP=%s\n' "$lan_ip" > "$tmp_dir/lan"
install -m 0640 -o root -g airbridge-updater "$tmp_dir/lan" "$config/lan"

cat > "$tmp_dir/sudoers" <<'SUDOERS'
airbridge-updater ALL=(root) NOPASSWD: /usr/bin/systemctl start --no-block airbridge-apply@airbridge.service, /usr/bin/systemctl start --no-block airbridge-apply@system.service
SUDOERS
visudo -c -f "$tmp_dir/sudoers"
install -m 0440 "$tmp_dir/sudoers" /etc/sudoers.d/airbridge-updates

install -m 0644 "$source_dir/airbridge/update_admin.py" "$source_dir/airbridge/apply_update.py" "$source_dir/airbridge/update_source.py" /usr/local/lib/airbridge/
install -m 0644 "$source_dir/airbridge/wifi_config.py" "$source_dir/airbridge/web_locale.py" /usr/local/lib/airbridge/
install -m 0644 "$source_dir/deploy/airbridge-update-admin.service" "$source_dir/deploy/airbridge-apply@.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable airbridge-update-admin.service
systemctl restart airbridge-update-admin.service
systemctl is-active --quiet airbridge-update-admin.service
install -m 0644 /dev/null /etc/airbridge-update-admin-enabled
bash "$source_dir/deploy/enable-wifi-settings.sh"
printf 'AIRbridge update administration enabled at https://%s:8443/\n' "$lan_ip"
