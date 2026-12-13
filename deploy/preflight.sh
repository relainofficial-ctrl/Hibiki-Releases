#!/bin/bash
# Read-only inventory. Do not print hostnames, credentials or unit command lines.
set -eu
source /etc/os-release
printf 'OS=%s %s CPU=%s cores=%s\n' "$ID" "$VERSION_ID" "$(uname -m)" "$(nproc)"
awk '/^(MemTotal|MemAvailable):/{print}' /proc/meminfo
df -Pk /opt /var /tmp
for tool in python3.12 systemd-analyze openssl runuser; do
  command -v "$tool" || echo "missing $tool"
done
if command -v python3.12 >/dev/null; then
  python3.12 -I -B -c 'import sys,venv,ssl,ensurepip,sqlite3;print(sys.version_info[:3],sqlite3.sqlite_version)' || echo 'Python incomplete'
fi
if [[ -d /run/systemd/system ]]; then
  systemctl --version | head -1
  systemctl list-units --type=service --state=running --no-legend --no-pager | awk '{print $1}'
  systemctl list-unit-files 'discord-bot*' --no-pager
else
  echo 'systemd unavailable'
fi
for p in /opt/discord-bot /etc/discord-bot /var/lib/discord-bot /var/log/discord-bot /usr/local/lib/discord-bot; do
  if [[ -e "$p" || -L "$p" ]]; then echo "conflict $p"; fi
done
for u in discordbot discordupdate; do
  if getent passwd "$u" >/dev/null || getent group "$u" >/dev/null; then echo "conflict $u"; fi
done
test -f /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc || echo 'missing Noto CJK'
test -f /usr/share/zoneinfo/Asia/Tokyo || echo 'missing tzdata'
openssl version || true
