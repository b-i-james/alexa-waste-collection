#!/usr/bin/env bash
# Import a development package. Use --paid-store before the optional existing skill ID.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p .local
skill_zip=dist/skill-package.zip
if [[ ${1:-} == --paid-store ]]; then
  shift
  python3 scripts/package.py --paid-store
  skill_zip=dist/skill-package-paid.zip
else
  python3 scripts/package.py
fi

# Keep the presigned URL in process memory and out of command output.
if ! upload_json=$(ask smapi create-upload-url 2>.local/smapi-error.log); then
  printf '%s\n' 'SMAPI upload authorization failed. Inspect .local/smapi-error.log privately.' >&2
  exit 1
fi
url=$(jq -er '.uploadUrl' <<<"$upload_json")
curl --fail --silent --output /dev/null --upload-file "$skill_zip" "$url"
if [[ $# -eq 0 ]]; then
  action=(create-skill-package)
else
  action=(import-skill-package --skill-id "$1")
fi
if ! ask smapi "${action[@]}" --location "$url" --full-response \
    >.local/smapi-import.json 2>.local/smapi-error.log; then
  printf '%s\n' 'SMAPI import request failed. Inspect .local/smapi-error.log privately.' >&2
  exit 1
fi
import_id=$(jq -er '.headers.location | split("/") | last' .local/smapi-import.json)
printf '%s\n' "$import_id" >.local/smapi-import-id
printf '%s\n' 'Development import requested. Track it with ask smapi get-import-status --import-id "$(cat .local/smapi-import-id)".'
