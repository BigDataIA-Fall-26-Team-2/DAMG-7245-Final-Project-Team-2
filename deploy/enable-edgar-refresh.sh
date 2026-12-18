#!/usr/bin/env bash
set -euo pipefail

app=/opt/read-the-loans
units=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/systemd" && pwd)
cd "$app"

# The reviewed Compose file must already be running so the API and watcher
# use the same host directory. Restarting an old container adds no mounts.
api=$(docker compose ps --status running --quiet api)
if [[ -z "$api" ]] || ! docker inspect --format \
  '{{range .Mounts}}{{if and (eq .Destination "/var/lib/rtl-edgar") .RW}}{{println .Source}}{{end}}{{end}}' \
  "$api" | grep -Fxq "$app/edgar-watch"; then
  echo "Deploy the reviewed Compose file so the API has the writable EDGAR mount." >&2
  exit 1
fi
if ! docker compose exec -T api sh -c \
  'test "$RTL_EDGAR_WATCH_DIR" = /var/lib/rtl-edgar && test -w "$RTL_EDGAR_WATCH_DIR"'; then
  echo "The running API cannot write to its EDGAR watch directory." >&2
  exit 1
fi
if [[ $(systemctl show read-the-loans-edgar.service --property=LoadState --value) != loaded ]]; then
  echo "Install the EDGAR watcher service before enabling manual requests." >&2
  exit 1
fi

install -m 0644 "$units/read-the-loans-edgar.path" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now read-the-loans-edgar.path
systemctl is-active --quiet read-the-loans-edgar.path
touch "$app/edgar-watch/enabled"
echo "Analysts can now request an EDGAR check. No timer settings were changed."
