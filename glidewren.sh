#!/usr/bin/env bash
set -eu
export PYTHONSAFEPATH=1
base="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="$base"
exec /usr/bin/python3 -m glidewren "$@"
