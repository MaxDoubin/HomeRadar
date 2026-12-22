#!/usr/bin/env bash
# usage: batch.sh LABEL module...   (sequential; mutmut uses all cores per module)
cd "$(dirname "$0")/../.." || exit
L="$1"; shift
for m in "$@"; do scripts/mutation/run_backend.sh "$m" "$L" | head -3; done
