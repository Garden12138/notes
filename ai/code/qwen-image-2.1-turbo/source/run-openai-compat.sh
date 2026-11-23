#!/usr/bin/env bash
set -euo pipefail
BASE="/mnt/data/ai-inference"
ENV_FILE="$BASE/.env.openai-image"
[[ -f "$ENV_FILE" ]] || { echo "Run apply.sh first; missing $ENV_FILE" >&2; exit 1; }
set -a
# Locally generated shell environment file; permissions are 600.
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
exec python "$BASE/scripts/openai_compat_gateway.py"
