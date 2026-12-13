#!/bin/bash
set -euo pipefail
umask 027
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && $# == 6 ]] || fail 'sudo bash deploy/install.sh /absolute/python3.12 /bundle /trusted/release.pub owner/repo v0.1.0-beta.7 GUILD_ID'
source /etc/os-release
case "$ID" in
  ubuntu|debian) ;;
  *) fail 'Ubuntu / Debian only' ;;
esac
case "$(uname -m)" in
  x86_64|aarch64) ;;
  *) fail 'Unsupported CPU' ;;
esac
py=$1
bundle=$2
key=$3
repo=$4
tag=$5
guild=$6
[[ "$py" == /* && -x "$py" ]] && "$py" -I -c 'import sys,venv,ensurepip,sqlite3,ssl;assert sys.version_info[:2]==(3,12)' || {
  if [[ $ID == ubuntu ]]; then
    echo 'Ubuntu: check apt-cache policy python3.12 python3.12-venv. Use versioned packages if available.'
  else
    echo 'Debian: check versioned packages first. Otherwise use a verified CPython source build with make altinstall under /opt/cpython-3.12.'
  fi
  fail 'See DEPLOYMENT_GUIDE.md. Do not replace /usr/bin/python3.'
}
[[ "$bundle" == /* && -d "$bundle" && "$key" == /* && -f "$key" && ! -L "$key" ]] || fail 'Absolute bundle and trusted public key required'
[[ "$repo" =~ ^[A-Za-z0-9_-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*$ && "$guild" =~ ^[1-9][0-9]{0,19}$ ]] || fail 'Invalid repository or guild'
[[ -d /run/systemd/system ]] || fail 'systemd is required'
for tool in openssl systemd-analyze systemctl useradd runuser getent install; do command -v "$tool" >/dev/null || fail "Missing $tool"; done
openssl version | grep -q '^OpenSSL 3\.' || fail 'OpenSSL 3 required'
[[ -s /etc/ssl/certs/ca-certificates.crt && -f /usr/share/zoneinfo/Asia/Tokyo ]] || fail 'Install ca-certificates and tzdata'
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-(alpha|beta)\.[0-9]+)?$ ]] || fail 'Invalid version'
src=$(cd "$(dirname "$0")/.." && pwd -P)
# Verify before creating any accounts or files. The bootstrap verifies again.
"$py" -I -B - "$src" "$bundle" "$key" "$tag" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from ops.release import verify,validate,META,SIG,ARCHIVE,MAX
bundle,key=map(Path,sys.argv[2:4])
for name,limit in [(META,16384),(SIG,64),(ARCHIVE,MAX)]:
    path=bundle/name
    if not path.is_file() or path.resolve()!=path or path.stat().st_size>limit:
        raise SystemExit("Unsafe bundle")
meta=verify((bundle/META).read_bytes(),(bundle/SIG).read_bytes(),key,sys.argv[4])
validate((bundle/ARCHIVE).read_bytes(),meta)
PY
base=/opt/discord-bot
data=/var/lib/discord-bot
etc=/etc/discord-bot
mgr=/usr/local/lib/discord-bot
logs=/var/log/discord-bot
units=(discord-bot.service discord-bot-update.service discord-bot-update.timer discord-bot-backup.service discord-bot-backup.timer)
for p in "$base" "$data" "$etc" "$logs" "$mgr"; do [[ ! -L "$p" ]] || fail "Unsafe link $p"; done
if [[ ! -f "$etc/managed" ]]; then
  for p in "$base" "$data" "$etc" "$logs" "$mgr"; do [[ ! -e "$p" ]] || fail "Existing path $p"; done
  for u in discordbot discordupdate; do
    if getent passwd "$u" >/dev/null || getent group "$u" >/dev/null; then fail "Account conflict $u"; fi
  done
  for unit in "${units[@]}"; do
    [[ $(systemctl show -p LoadState --value "$unit") == not-found ]] || fail "Unit conflict $unit"
  done
  install -d -m 0755 "$etc"
  printf '%s\n' "$repo $tag $guild" > "$etc/managed"
else
  [[ $(cat "$etc/managed") == "$repo $tag $guild" ]] || fail 'Different installation. Use the updater.'
fi
if [[ ! -e /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc ]]; then
  apt-get install --no-upgrade --no-remove --no-install-recommends fonts-noto-cjk
fi
getent passwd discordbot >/dev/null || useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin discordbot
getent passwd discordupdate >/dev/null || useradd --system --gid discordbot --home-dir /nonexistent --shell /usr/sbin/nologin discordupdate
for u in discordbot discordupdate; do
  [[ $(id -u "$u") != 0 && $(id -gn "$u") == discordbot && $(getent passwd "$u" | cut -d: -f7) == /usr/sbin/nologin ]] || fail "Unsafe account $u"
done
if [[ ! -e "$etc/release.pub" ]]; then install -m 0644 "$key" "$etc/release.pub"; fi
cmp -s "$key" "$etc/release.pub" || fail 'Trust anchor differs'
if [[ -f "$etc/installed" ]]; then
  echo 'Already installed. Configuration and data unchanged.'
  exit 0
fi
install -d -o discordupdate -g discordbot -m 0750 "$base" "$base/releases" "$data" "$data/control"
install -d -o discordupdate -g discordbot -m 0750 "$data/stores"
install -d -o discordupdate -g discordbot -m 0700 "$data/backups"
install -d -o root -g discordbot -m 0750 "$etc/bundle"
install -d -o discordbot -g discordbot -m 0750 "$logs" "$data/inbox"
install -d -m 0755 "$mgr" "$mgr/ops"
for file in __init__ backup common entry github policy release supervisor update; do
  install -m 0644 "$src/ops/$file.py" "$mgr/ops/"
done
if [[ ! -e "$mgr/python" ]]; then ln -s "$(realpath "$py")" "$mgr/python"; fi
printf '%s\n' "$repo" > "$etc/repository"
chmod 0644 "$etc/repository"
if [[ ! -f "$etc/bot.env" ]]; then
  printf 'DISCORD_TOKEN=\nGUILD_ID=%s\nBOT_NAME=Hibiki\nLIVE_MODERATION_VERIFIED=0\n' "$guild" > "$etc/bot.env"
  chmod 0600 "$etc/bot.env"
fi
for name in manifest.json manifest.sig discord-bot.zip; do
  install -o root -g discordbot -m 0640 "$bundle/$name" "$etc/bundle/"
done
runuser -u discordupdate -- "$mgr/python" -I -B "$mgr/ops/entry.py" bootstrap "$etc/bundle" "$tag" "$guild"
for unit in "${units[@]}"; do install -m 0644 "$src/deploy/$unit" /etc/systemd/system/; done
unit_paths=()
for unit in "${units[@]}"; do unit_paths+=("/etc/systemd/system/$unit"); done
systemd-analyze verify "${unit_paths[@]}"
systemctl daemon-reload
# Enabling is a separate operator action after the verified handoff.
touch "$etc/installed"
echo 'Installed without starting. Configure /etc/discord-bot/bot.env and follow DEPLOYMENT_GUIDE.md.'
