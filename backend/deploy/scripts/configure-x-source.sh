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

read -r -p "X accounts, comma separated without @: " X_ACCOUNTS
read -r -s -p "X API Bearer Token: " X_BEARER_TOKEN
echo
if [[ -z "$X_ACCOUNTS" || -z "$X_BEARER_TOKEN" ]]; then
    echo "Accounts and Bearer Token cannot be empty." >&2
    exit 1
fi

umask 077
TMP_FILE="$(mktemp)"
cleanup() {
    rm -f "$TMP_FILE"
    unset X_BEARER_TOKEN
}
trap cleanup EXIT

FOUND_ACCOUNTS=0
FOUND_TOKEN=0
while IFS= read -r line; do
    case "$line" in
        X_ACCOUNTS=*)
            printf 'X_ACCOUNTS=%s\n' "$X_ACCOUNTS" >>"$TMP_FILE"
            FOUND_ACCOUNTS=1
            ;;
        X_BEARER_TOKEN=*)
            printf 'X_BEARER_TOKEN=%s\n' "$X_BEARER_TOKEN" >>"$TMP_FILE"
            FOUND_TOKEN=1
            ;;
        *)
            printf '%s\n' "$line" >>"$TMP_FILE"
            ;;
    esac
done <"$ENV_FILE"

if [[ "$FOUND_ACCOUNTS" -eq 0 ]]; then
    printf 'X_ACCOUNTS=%s\n' "$X_ACCOUNTS" >>"$TMP_FILE"
fi
if [[ "$FOUND_TOKEN" -eq 0 ]]; then
    printf 'X_BEARER_TOKEN=%s\n' "$X_BEARER_TOKEN" >>"$TMP_FILE"
fi

install -o root -g ashare -m 0640 "$TMP_FILE" "$ENV_FILE"
systemctl start ashare-global-events.service
systemctl start ashare-impact-analysis.service

echo "X sources configured; collection and impact analysis were triggered."
