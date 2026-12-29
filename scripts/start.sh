#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p logs memory
if [ ! -x .venv/bin/python ]; then
  echo 'Run python -m venv .venv && .venv/bin/pip install -r requirements.txt first'; exit 1
fi
export PYTHONPATH="$PWD/src"
exec .venv/bin/python -m dotbot "$@"
