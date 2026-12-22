#!/usr/bin/env bash
cd "$(dirname "$0")/../.." || exit
for m in "$@"; do scripts/mutation/run_backend.sh "$m" before | head -4; done
