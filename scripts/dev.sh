#!/usr/bin/env bash
# Run the app locally for development.
#   ./scripts/dev.sh             -> http://localhost:5050/display and /admin
#   PORT=8000 ./scripts/dev.sh   -> use another port
# Port 5000 is avoided because macOS AirPlay Receiver uses it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
  uv venv --python 3.11 .venv
fi
uv pip install --quiet --python .venv/bin/python -r requirements.txt -r requirements-dev.txt

export FAMCAL_DATA_DIR="${FAMCAL_DATA_DIR:-$PWD/dev-data}"
export FAMCAL_DEV=1
PORT="${PORT:-5050}"

echo "Data folder: $FAMCAL_DATA_DIR"
echo "Display:     http://localhost:$PORT/display"
echo "Admin:       http://localhost:$PORT/admin"
exec .venv/bin/flask --app app run --debug --host 0.0.0.0 --port "$PORT"
