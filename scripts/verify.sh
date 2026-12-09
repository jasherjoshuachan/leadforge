#!/usr/bin/env bash
# The checks a push must pass: the unit tests on the oldest supported Python (3.9, /usr/bin/python3 on macOS)
# and on the default python3.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD${LEADFORGE_PATH:+:$LEADFORGE_PATH}"
for py in /usr/bin/python3 python3; do
  command -v "$py" >/dev/null 2>&1 || continue
  "$py" -m unittest discover -s tests -t . -q
done
