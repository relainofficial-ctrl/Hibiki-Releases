#!/bin/bash
# Disposable GitHub-hosted VM only, port bound to loopback.
set -euo pipefail
[[ "$GITHUB_ACTIONS" == true && "$HIBIKI_ENV" == github-hosted && "$RUNNER_OS" == Linux ]]
[[ "$(cat /proc/1/comm)" == systemd ]]
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends openssh-server
base=/opt/hibiki-ci
sudo install -d "$base" /etc/hibiki-ci /run/sshd
sudo cp -r bot docs ops ci "$base/"
sudo chmod -R a+rX "$base"
python -m venv "$RUNNER_TEMP/hb-venv"
"$RUNNER_TEMP/hb-venv/bin/python" -m pip install --only-binary=:all: -r requirements.txt
sudo cp -r "$RUNNER_TEMP/hb-venv" "$base/env"
sudo useradd --system --user-group --shell /usr/sbin/nologin hb-ci
sudo useradd --user-group -m -s /bin/sh hibiki-link
sudo usermod -p '*' hibiki-link
sudo install -d -m 2750 -o hb-ci -g hibiki-link /run/hibiki-link
sudo install -d -m 0700 -o hb-ci -g hb-ci /var/lib/hibiki-ci
d=$(mktemp -d)
for key in host access approve wrong release; do
  ssh-keygen -q -N '' -t ed25519 -f "$d/$key"
done
sudo install -m 600 "$d/host" /etc/hibiki-ci/host
echo "restrict $(cat "$d/access.pub")" | sudo tee /etc/hibiki-ci/access >/dev/null
echo "publisher namespaces=\"hibiki-content-v1\" $(cat "$d/approve.pub")" | sudo tee /etc/hibiki-ci/signers >/dev/null
sudo tee /etc/hibiki-ci/sshd >/dev/null <<'EOF'
Port 23492
ListenAddress 127.0.0.1
HostKey /etc/hibiki-ci/host
PidFile /run/hibiki-ci-sshd.pid
AllowUsers hibiki-link
AuthorizedKeysFile /etc/hibiki-ci/access
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
PermitUserRC no
PermitTTY no
DisableForwarding yes
ForceCommand /usr/bin/python3 -I -B /opt/hibiki-ci/ops/content_relay.py
EOF
sudo /usr/sbin/sshd -t -f /etc/hibiki-ci/sshd
sudo systemd-run -u hibiki-ci-sshd /usr/sbin/sshd -D -e -f /etc/hibiki-ci/sshd
sudo systemd-run -u hibiki-ci --setenv="LD_LIBRARY_PATH=$pythonLocation/lib" -p User=hb-ci -p WorkingDirectory="$base" -p UMask=0007 -p NoNewPrivileges=yes -p Restart=on-failure -p ProtectSystem=strict -p PrivateTmp=yes --setenv=TMPDIR=/var/lib/hibiki-ci -p 'ReadWritePaths=/var/lib/hibiki-ci /run/hibiki-link' "$base/env/bin/python" -B -m ci.link_service "$(id -u hibiki-link)"
wait_socket(){
  for n in {1..60}; do
    if sudo -u hibiki-link env SSH_ORIGINAL_COMMAND=hibiki-content-v1 /usr/bin/python3 -I -B "$base/ops/content_relay.py" <<<'{"op":"status"}' | grep -q '"ok":'; then return 0; fi
    sleep 1
  done
  sudo journalctl -u hibiki-ci --no-pager -n 30
  exit 1
}
wait_socket
if sudo -u hibiki-link test -r /var/lib/hibiki-ci/fixture.db; then exit 1; fi
echo "hibiki-pinned $(cat "$d/host.pub")" > "$d/known"
sudo -u hibiki-link python3 - <<'PY'
import socket
with socket.socket(socket.AF_UNIX) as s:
    s.connect('/run/hibiki-link/content.sock')
    s.sendall((200).to_bytes(4,'big')+b'{')
PY
eval "$(ssh-agent -s)"
ssh-add "$d/access" "$d/approve"
PYTHONPATH=. "$RUNNER_TEMP/hb-venv/bin/python" ci/transport.py "$d"
sudo systemctl restart hibiki-ci
wait_socket
PYTHONPATH=. "$RUNNER_TEMP/hb-venv/bin/python" ci/transport.py "$d" after
source ci/rollout24.sh
sudo systemctl stop hibiki-ci hibiki-ci-sshd
ssh-agent -k

