#!/usr/bin/env bash
# For the public source bundle only. The server-exported original source files are unchanged.
# Use only after manually installing the pinned stable-diffusion.cpp binary and model weights.
set -euo pipefail
umask 077
BASE='/mnt/data/ai-inference'
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$BASE/.env.openai-image"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="$BASE/backups/public-bundle-$STAMP"

for rel in scripts/run-qwen-image21-server.sh scripts/qwen_image_gateway.py \
           scripts/openai_compat_gateway.py web/index.html run-openai-compat.sh; do
  [[ -f "$HERE/$rel" ]] || { echo "Missing package file: $HERE/$rel" >&2; exit 1; }
done
[[ -f "$BASE/stable-diffusion.cpp/build/bin/sd-server" ]] || {
  echo "Missing $BASE/stable-diffusion.cpp/build/bin/sd-server; deploy the engine first." >&2
  exit 1
}
python -m py_compile "$HERE/scripts/qwen_image_gateway.py" "$HERE/scripts/openai_compat_gateway.py"
mkdir -p "$BASE/scripts" "$BASE/web" "$BACKUP"
for rel in scripts/run-qwen-image21-server.sh scripts/qwen_image_gateway.py \
           scripts/openai_compat_gateway.py web/index.html run-openai-compat.sh; do
  if [[ -f "$BASE/$rel" ]]; then
    mkdir -p "$BACKUP/$(dirname "$rel")"
    cp -p "$BASE/$rel" "$BACKUP/$rel"
  fi
  cp "$HERE/$rel" "$BASE/$rel"
done
chmod 755 "$BASE/scripts/run-qwen-image21-server.sh" "$BASE/run-openai-compat.sh"
chmod 600 "$BASE/scripts/openai_compat_gateway.py"
if [[ ! -f "$ENV_FILE" ]]; then
  TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
  cat > "$ENV_FILE" <<EOF
# Private credentials; never commit or publish this file.
IMAGE_API_KEY='$TOKEN'
IMAGE_MODEL_ID='qwen-image-2.1-turbo'
QWEN_STUDIO_URL='http://127.0.0.1:8000'
OPENAI_COMPAT_HOST='0.0.0.0'
OPENAI_COMPAT_PORT='8001'
EOF
  chmod 600 "$ENV_FILE"
  echo "Created API credentials in $ENV_FILE (not printed)."
else
  echo "Preserved existing API credentials in $ENV_FILE."
fi
echo "Installation complete. Existing files backed up under: $BACKUP"
echo "Restart: sd-server, Studio FastAPI, and Images API adapter as documented."
