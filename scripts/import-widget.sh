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

import_id=$(python3 scripts/import_skill_package.py "$skill_zip" "$@")
printf '%s\n' "$import_id" >.local/smapi-import-id
printf '%s\n' 'Development import requested. Track it with ask smapi get-import-status --import-id "$(cat .local/smapi-import-id)".'
