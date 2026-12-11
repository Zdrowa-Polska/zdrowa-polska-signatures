#!/bin/bash
# Deploy the Signature Gateway from this repository to the gateway VM.
#
#   sudo server/deploy.sh --check   # show what differs between repo and server, change nothing
#   sudo server/deploy.sh           # run tests, back up, install changed files, restart, verify
#
# Run it on zp-signature-gateway from a fresh checkout (the repo is public):
#   git clone https://github.com/Zdrowa-Polska/zdrowa-polska-signatures.git && cd zdrowa-polska-signatures
# Secrets and data (*.json, workspace-pilot-key, submission-users, SES credentials)
# are NOT in the repository and are never touched by this script.
set -euo pipefail
S="$(cd "$(dirname "$0")" && pwd)"
MODE="${1:-deploy}"
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 2; }

# repo file -> live path
mapfile -t PAIRS < <(
  for f in "$S"/opt/zp-sendas/*.py; do echo "$f|/opt/zp-sendas/$(basename "$f")"; done
  echo "$S/opt/zp-signature-gateway/filter.py|/opt/zp-signature-gateway/filter.py"
  echo "$S/opt/zp-daily-audit/gateway_daily_source.py|/opt/zp-daily-audit/gateway_daily_source.py"
  for f in "$S"/systemd/zp-*.service "$S"/systemd/zp-*.timer; do echo "$f|/etc/systemd/system/$(basename "$f")"; done
  for f in "$S"/systemd/*.service.d/*.conf; do d=$(basename "$(dirname "$f")"); echo "$f|/etc/systemd/system/$d/$(basename "$f")"; done
  echo "$S/postfix/main.cf|/etc/postfix/main.cf"
  echo "$S/postfix/master.cf|/etc/postfix/master.cf"
  echo "$S/dovecot/dovecot.conf|/etc/zp-sendas/dovecot.conf"
)

CHANGED=()
for p in "${PAIRS[@]}"; do
  src="${p%%|*}"; dst="${p##*|}"
  if [ -f "$dst" ] && cmp -s "$src" "$dst"; then continue; fi
  CHANGED+=("$p")
  echo "DIFF  $dst"
done
# Files deleted from the repository that must also disappear from the server.
REMOVE=()
while read -r dst; do
  case "$dst" in ''|'#'*) continue;; esac
  [ -e "$dst" ] && { REMOVE+=("$dst"); echo "REMOVE $dst"; }
done < "$S/removed-files.txt"
echo "${#CHANGED[@]} file(s) differ from the repository, ${#REMOVE[@]} obsolete file(s) to remove."
if [ "$MODE" = "--check" ]; then [ $(( ${#CHANGED[@]} + ${#REMOVE[@]} )) -eq 0 ]; exit $?; fi
[ $(( ${#CHANGED[@]} + ${#REMOVE[@]} )) -eq 0 ] && { echo "Nothing to deploy."; exit 0; }

echo "== Running tests"
( cd "$S/opt/zp-sendas" && python3 -m unittest discover -s "$S/tests" -t "$S/tests" ) || { echo "Tests failed, nothing installed."; exit 1; }

TS=$(date -u +%Y%m%d-%H%M%S); BK="/root/zp-deploy-backup-$TS"; mkdir -m 700 "$BK"
SERVICES="zp-employee-submission-filter zp-workspace-pilot-filter zp-delivery-notification zp-signature-gateway zp-group-membership zp-submission-auth"
restore() {
  echo "!! Deployment failed, restoring backup $BK"
  for p in "${CHANGED[@]}"; do dst="${p##*|}"
    if [ -f "$BK$dst" ]; then cp -p "$BK$dst" "$dst"; else rm -f "$dst"; fi; done
  for dst in "${REMOVE[@]}"; do [ -f "$BK$dst" ] && cp -p "$BK$dst" "$dst"; done
  systemctl daemon-reload; postfix reload || true; systemctl restart $SERVICES || true
  exit 1
}

echo "== Installing (backup: $BK)"
for p in "${CHANGED[@]}"; do
  src="${p%%|*}"; dst="${p##*|}"
  mkdir -p "$BK$(dirname "$dst")" "$(dirname "$dst")"
  if [ -f "$dst" ]; then
    cp -p "$dst" "$BK$dst"
    install -o "$(stat -c %U "$dst")" -g "$(stat -c %G "$dst")" -m "$(stat -c %a "$dst")" "$src" "$dst"
  else
    install -o root -g root -m 644 "$src" "$dst"
  fi
done

for dst in "${REMOVE[@]}"; do
  mkdir -p "$BK$(dirname "$dst")"; cp -p "$dst" "$BK$dst"; rm -f "$dst"
done

trap restore ERR
systemctl daemon-reload
postfix check
postfix reload
systemctl restart $SERVICES
sleep 4
for s in $SERVICES; do
  systemctl is-active --quiet "$s" || { echo "Service $s is not active"; false; }
done
for port in 10027 10028 10029; do
  ss -ltn | grep -q "127.0.0.1:$port " || { echo "Port $port is not listening"; false; }
done
trap - ERR
echo "== Deployed ${#CHANGED[@]} file(s), removed ${#REMOVE[@]}. Backup: $BK"
