#!/usr/bin/env bash
# The checks a push must pass: the unit tests (standard library unittest, no extra installs).
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD${LEADFORGE_PATH:+:$LEADFORGE_PATH}:$PWD/../leadforge"
python3 -m unittest discover -s tests -t . -q
