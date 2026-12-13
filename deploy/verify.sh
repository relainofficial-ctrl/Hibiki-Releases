#!/bin/bash
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -f "$tmp"/discord-bot*.service "$tmp"/discord-bot*.timer; rmdir "$tmp"' EXIT
for file in deploy/discord-bot*.service deploy/discord-bot*.timer; do
  sed "s|/usr/local/lib/discord-bot/python|$(command -v python)|" "$file" > "$tmp/${file##*/}"
done
systemd-analyze verify "$tmp"/discord-bot*.service "$tmp"/discord-bot*.timer
systemd-analyze calendar '*-*-* 00,06,12,18:00:00 Asia/Tokyo' '*-*-* *:0/5:00 Asia/Tokyo'
