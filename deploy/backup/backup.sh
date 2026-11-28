#!/bin/sh
set -eu

INTERVAL_SEC=$(( ${BACKUP_INTERVAL_HOURS:-24} * 3600 ))
KEEP=${BACKUP_KEEP:-7}

while true; do
  TS=$(date -u +%Y%m%dT%H%M%SZ)
  OUT="/backups/ledgerflow-${TS}.sql.gz"
  if [ -n "${BACKUP_PASSPHRASE:-}" ]; then
    pg_dump | gzip | openssl enc -aes-256-cbc -pbkdf2 -pass env:BACKUP_PASSPHRASE > "${OUT}.enc"
    echo "Backup written: ${OUT}.enc"
  else
    pg_dump | gzip > "${OUT}"
    echo "Backup written (unencrypted): ${OUT}"
  fi
  ls -1t /backups/ledgerflow-* 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
  sleep "${INTERVAL_SEC}"
done
