#!/bin/sh
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
test_data_dir=$(mktemp -d "${TMPDIR:-/tmp}/structure-design-tests.XXXXXX")
trap 'rm -rf "$test_data_dir"' 0
trap 'exit 1' HUP INT TERM

# Importing app.main creates a default Store; tests must never migrate real project data.
DESIGN_DATA_DIR="$test_data_dir" .venv/bin/python -m pytest "$@"
