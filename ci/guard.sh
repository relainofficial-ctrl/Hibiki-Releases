#!/bin/bash
# Disposable hosted runner only. No network, credentials or live Bot.
set -euo pipefail
[[ $GITHUB_ACTIONS == true && $HIBIKI_ENV == github-hosted && $RUNNER_OS == Linux ]]
test "$(cat /proc/1/comm)" = systemd
sudo bash -eu -o pipefail <<'ROOT'
. /etc/os-release
echo "$PRETTY_NAME"
systemctl --version | head -1
D=/etc/systemd/system
U=(hb-rehearsal.service hb-rehearsal-update.timer hb-rehearsal-backup.timer hb-rehearsal-update.service hb-rehearsal-backup.service)
L="$D/hb-rehearsal.service.d/link.conf"
for u in "${U[@]}"; do
  test ! -e "$D/$u" && test ! -L "$D/$u" || exit 1
done
mkdir "$D/hb-rehearsal.service.d"
printf '[Service]\nEnvironment=HIBIKI_LINK_UID=12345\n' > "$L"
printf '[Service]\nExecStart=/usr/bin/sleep infinity\n[Install]\nWantedBy=multi-user.target\n' > "$D/hb-rehearsal.service"
for kind in backup update; do
  printf '[Service]\nType=oneshot\nExecStart=/usr/bin/true\n' > "$D/hb-rehearsal-$kind.service"
  printf '[Timer]\nOnActiveSec=1d\n[Install]\nWantedBy=timers.target\n' > "$D/hb-rehearsal-$kind.timer"
done
systemctl daemon-reload
systemctl enable --now hb-rehearsal.service hb-rehearsal-backup.timer
for n in 2 5; do
 B=$(mktemp -d /etc/guard.XXXXXXXX)
 mkdir "$B/orig" "$B/copy"
 cp -a "$L" "$B/link.conf"
 sha256sum "$L" > "$B/original.sha"
 for u in "${U[@]}"; do
   ln "$D/$u" "$B/orig/$u"
   cp -a "$D/$u" "$B/copy/$u"
   sha256sum "$D/$u" >> "$B/original.sha"
   systemctl show "$u" -p UnitFileState -p ActiveState -p SubState -p DropInPaths > "$B/$u.state"
   systemctl show -p UnitFileState --value "$u" > "$B/$u.enable"
 done
 systemctl stop hb-rehearsal-backup.timer hb-rehearsal.service
for u in "${U[@]:0:n}"; do
  test "$(systemctl show -p ActiveState --value "$u")" = inactive
  test "$D/$u" -ef "$B/orig/$u"
  ln -s /dev/null "$B/mask-$u"
  mv -Tf -- "$B/mask-$u" "$D/$u"
done
sync -f "$D"
systemctl daemon-reload
 for u in "${U[@]:0:n}"; do
   test "$(systemctl show -p LoadState --value "$u")" = masked
   test "$(systemctl show -p ActiveState --value "$u")" = inactive
 done
 if systemctl start hb-rehearsal.service 2>/dev/null; then exit 1; fi
 echo "PASS masked $n/5, start rejected"
for u in "${U[@]}"; do
  test "$(systemctl show -p ActiveState --value "$u")" = inactive
  cmp "$B/orig/$u" "$B/copy/$u"
  if test -L "$D/$u"; then
    test "$(readlink "$D/$u")" = /dev/null
  else
    test "$D/$u" -ef "$B/orig/$u"
  fi
done
if test -f "$B/link.conf"; then
  cmp "$L" "$B/link.conf"
else
  test ! -e "$L" && test ! -L "$L" || exit 1
fi
for u in "${U[@]:1}" hb-rehearsal.service; do
  if test -L "$D/$u"; then
    test "$(readlink "$D/$u")" = /dev/null
    tmp=$(mktemp -d "$B/restore.XXXXXXXX")
    ln "$B/orig/$u" "$tmp/unit"
    mv -Tf -- "$tmp/unit" "$D/$u"
  fi
done
sync -f "$D"
sha256sum -c "$B/original.sha"
systemctl daemon-reload
for u in "${U[@]}"; do
  test "$(systemctl show -p LoadState --value "$u")" = loaded
  test "$(systemctl show -p FragmentPath --value "$u")" = "$D/$u"
  test "$(systemctl show -p ActiveState --value "$u")" = inactive
  test "$(systemctl show -p UnitFileState --value "$u")" = "$(cat "$B/$u.enable")"
  systemctl show "$u" -p DropInPaths | grep -Fx -f <(grep '^DropInPaths=' "$B/$u.state")
done
 systemctl start hb-rehearsal.service hb-rehearsal-backup.timer
 for u in "${U[@]}"; do
   systemctl show "$u" -p UnitFileState -p ActiveState -p SubState -p DropInPaths | diff - "$B/$u.state"
 done
 systemctl show hb-rehearsal.service -p Environment | grep -q HIBIKI_LINK_UID=12345
 echo "PASS restored $n/5 all original states and drop-in"
done
systemctl stop hb-rehearsal-backup.timer hb-rehearsal.service
ROOT
