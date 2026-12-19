#!/bin/sh
set -eu
cd "$(dirname "$0")"
if command -v uv >/dev/null 2>&1; then
  exec uv run --python 3.12 --frozen --no-dev python -m niftydesk "$@"
elif [ -x .venv/bin/python ]; then
  exec .venv/bin/python -m niftydesk "$@"
else
  echo "Install uv from https://docs.astral.sh/uv/ or set up .venv with the steps in README.md." >&2
  exit 1
fi
