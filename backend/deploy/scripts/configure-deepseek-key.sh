#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="/etc/a-share-platform/platform.env"

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this command with sudo." >&2
    exit 1
fi

if [[ ! -f "$ENV_FILE" ]]; then
    echo "Missing $ENV_FILE" >&2
    exit 1
fi

read -r -s -p "DeepSeek API key: " DEEPSEEK_API_KEY
echo
if [[ -z "$DEEPSEEK_API_KEY" ]]; then
    echo "Key cannot be empty." >&2
    exit 1
fi

umask 077
TMP_FILE="$(mktemp)"
cleanup() {
    rm -f "$TMP_FILE"
    unset DEEPSEEK_API_KEY
}
trap cleanup EXIT

FOUND=0
while IFS= read -r line; do
    if [[ "$line" == DEEPSEEK_API_KEY=* ]]; then
        printf 'DEEPSEEK_API_KEY=%s\n' "$DEEPSEEK_API_KEY" >>"$TMP_FILE"
        FOUND=1
    else
        printf '%s\n' "$line" >>"$TMP_FILE"
    fi
done <"$ENV_FILE"

if [[ "$FOUND" -eq 0 ]]; then
    printf 'DEEPSEEK_API_KEY=%s\n' "$DEEPSEEK_API_KEY" >>"$TMP_FILE"
fi

install -o root -g ashare -m 0640 "$TMP_FILE" "$ENV_FILE"
systemctl restart ashare-api.service
systemctl start ashare-deepseek-health.service
systemctl start ashare-impact-analysis.service

echo "DeepSeek key installed; model health and impact analysis were triggered."
