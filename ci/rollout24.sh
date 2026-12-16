#!/bin/bash
# Sourced only by ci/linux.sh in a clean hosted runner. Never on an operator host.
set -euo pipefail
[[ "$GITHUB_ACTIONS" == true && "$HIBIKI_ENV" == github-hosted && "$RUNNER_OS" == Linux ]]
[[ "$(cat /proc/1/comm)" == systemd && "$(id -u)" != 0 ]]
for folder in /etc/discord-bot /opt/discord-bot /var/lib/discord-bot /usr/local/lib/discord-bot; do
    [[ ! -e "$folder" && ! -L "$folder" ]]
done
sudo apt-get install -y --no-install-recommends python3.12-venv fonts-noto-cjk
sudo groupadd discordbot
sudo useradd -r -g discordbot -s /usr/sbin/nologin discordupdate
mgr=/usr/local/lib/discord-bot
sudo install -d "$mgr" /etc/discord-bot
sudo cp -r ops "$mgr/"
sudo ln -s /usr/bin/python3.12 "$mgr/python"
sudo touch /etc/discord-bot/cutover-approved
sudo cp /etc/hibiki-ci/signers /etc/discord-bot/content_signers
openssl genpkey -algorithm ED25519 -out "$d/dist.pem"
openssl pkey -in "$d/dist.pem" -pubout | sudo tee /etc/discord-bot/release.pub >/dev/null
PYTHONPATH=. "$base/env/bin/python" -B -m ops.release --output "$d/pack" --sign "$d/dist.pem"
mkdir "$d/store"
PYTHONPATH=. "$base/env/bin/python" -B - "$d/store" "$PWD/desktop" <<'PY'
import ast,sys
from pathlib import Path
s=ast.parse(Path("ci/verify24.py").read_text())
fixture=ast.literal_eval(next(n.value for n in s.body if isinstance(n,ast.Assign)))
exec(fixture.replace('if VERSION.endswith(".15"):', 'if True:'))
PY
data=/var/lib/discord-bot
app=/opt/discord-bot
old=$app/releases/v0.1.0-beta.15
sudo install -d -o discordupdate -g discordbot -m 0750 "$app" "$app/releases" "$old" "$data" "$data"/{control,inbox,stores,backups}
sudo cp -a "$d/store" "$data/stores/initial"
sudo cp -r bot "$old/"
echo v0.1.0-beta.15 | sudo tee "$old/VERSION" >/dev/null
sudo chown -R discordupdate:discordbot "$data/stores/initial" "$old"
sudo ln -s "$old" "$app/current"
sudo ln -s "$data/stores/initial" "$data/live"
sudo install -m644 deploy/hibiki-rollout.socket.example /etc/systemd/system/hibiki-rollout.socket
sudo install -m644 deploy/hibiki-rollout.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemd-analyze verify hibiki-rollout.socket hibiki-rollout.service
sudo systemctl start hibiki-rollout.socket
if sudo -u hibiki-link test -r "$data/live/bot.sqlite3"; then exit 1; fi
sudo -u discordupdate -g discordbot /usr/bin/python3.12 -I -B - <<'PY' &
import time,sys
sys.path.insert(0,"/usr/local/lib/discord-bot")
from ops.common import Layout,read,save
l=Layout()
for _ in range(1500):
    t=read(l.journal)
    if t:
        save(l.inbox/"reply.json",dict(nonce=t["nonce"],ok=True))
        if t["phase"]=="probe":break
    time.sleep(1)
PY
helper=$!
PYTHONPATH=. "$base/env/bin/python" -B ci/transport.py "$d" rollout
wait "$helper"
sudo systemctl restart hibiki-rollout.service
PYTHONPATH=. "$base/env/bin/python" -B ci/transport.py "$d" check-rollout
sudo systemctl stop hibiki-rollout.socket hibiki-rollout.service
