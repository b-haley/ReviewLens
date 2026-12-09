#!/usr/bin/env bash
# Run as dedicated unprivileged user in a separate clone, not the desktop project.
set -euo pipefail
cd "$(dirname "$0")/../.."
command -v uv >/dev/null
export UV_PYTHON_INSTALL_DIR="$PWD/.uv-python"
uv sync --locked --python 3.12 --group web --no-dev
.venv/bin/python scripts/prepare_local.py
chmod 600 .env
database=0
browser=0
for option in "$@"; do
  case "$option" in
    --database) database=1 ;;
    --browser) browser=1 ;;
    *) printf 'Unknown option: %s\n' "$option" >&2; exit 2 ;;
  esac
done
if [[ "$browser" == 1 ]]; then
  PLAYWRIGHT_BROWSERS_PATH="$PWD/var/browser" .venv/bin/python -m playwright install chromium
fi
if [[ "$database" == 1 ]]; then
  if [[ -n "${DOCKER_HOST:-}${DOCKER_CONTEXT:-}" ]]; then echo 'Use a local Docker context.' >&2; exit 1; fi
  docker compose up -d --wait postgres
  .venv/bin/python -m reviewlens db preflight
  .venv/bin/python scripts/migrate_local_db.py --target main
  .venv/bin/python -m reviewlens db smoke
fi
printf '%s\n' 'Install complete. Configure server authentication and TLS using docs/WEB.md.'
