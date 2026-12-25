#!/usr/bin/env bash
# Run every fuzz mode in parallel plus the targeted attack scripts (needs .venv with schemathesis, websockets).
# usage: tests/fuzz_api/run_all.sh [examples-per-operation]   (run from repo root)
set -u
N=${1:-300}; OUT=${FUZZ_OUTDIR:-/tmp/hr-fuzz}; mkdir -p "$OUT"; PY=${PY:-.venv/bin/python}
for m in remote-none remote-wrong remote-valid local-valid demo-local; do
  FUZZ_MODE=$m FUZZ_EXAMPLES=$N FUZZ_OUT=$OUT/findings-$m.json PYTHONPATH=. \
    $PY -m pytest tests/fuzz_api/test_schemathesis.py -q -p no:cacheprovider --tb=no -W ignore -s > "$OUT/$m.log" 2>&1 &
done
wait
for s in attack_paths attack_local attack_inputs attack_pairing attack_ws attack_stored; do
  echo "=== $s"; PYTHONPATH=. $PY -W ignore -m tests.fuzz_api.$s 2>&1 | grep -v "^INFO\|Deprec"
done | tee "$OUT/attacks.log"
echo "findings JSON + logs in $OUT"
