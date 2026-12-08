#!/usr/bin/env bash
cd "$(dirname "$0")/../.."
for m in "$@"; do scripts/mutation/run_backend.sh "$m" before | head -4; done
