#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID != 0 ]]; then
    printf 'Eseguire con sudo.\n' >&2
    exit 2
fi

source_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
destination=/usr/local/lib/airbridge
systemctl is-active --quiet airbridge-update-admin.service
install -m 0644 "$source_dir/deploy/airbridge-update-admin.service" /etc/systemd/system/
temporary=$(mktemp)
trap 'rm -f -- "$temporary"' EXIT

printf '%s\n' 'airbridge-updater ALL=(root) NOPASSWD: /usr/local/lib/airbridge/hotspot_switch.py *' > "$temporary"
visudo -c -f "$temporary"
install -m 0644 "$source_dir/airbridge/wifi_config.py" "$source_dir/airbridge/web_locale.py" "$destination/"
install -m 0755 "$source_dir/airbridge/hotspot_switch.py" "$destination/"
install -m 0440 "$temporary" /etc/sudoers.d/airbridge-wifi

for module in status_web update_admin client_relay relay_telemetry; do
    if [[ -f "$destination/$module.py" && -f "$source_dir/airbridge/$module.py" ]]; then
        cp -an -- "$destination/$module.py" "$destination/$module.py.before-wifi-settings"
        install -m 0644 "$source_dir/airbridge/$module.py" "$destination/$module.py.wifi-settings-new"
        mv -f -- "$destination/$module.py.wifi-settings-new" "$destination/$module.py"
    fi
done

systemctl daemon-reload
systemctl restart airbridge-status.service airbridge-update-admin.service
