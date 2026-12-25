#!/usr/bin/env bash
# Run mutmut on ONE backend module and store score + survivor diffs.
# usage: scripts/mutation/run_backend.sh backend/security.py before|after
set -euo pipefail
cd "$(dirname "$0")/../.."
MOD="$1"; LABEL="${2:-run}"
OUT="docs/quality/raw/$LABEL/$(echo "$MOD" | tr '/' '_').txt"
mkdir -p "$(dirname "$OUT")"
cp setup.cfg /tmp/setup.cfg.orig
trap 'cp /tmp/setup.cfg.orig setup.cfg' EXIT
sed -i "s#^paths_to_mutate=.*#paths_to_mutate=$MOD#" setup.cfg
# "before" runs ignore the mutant-killing tests so the baseline is the original suite
if [ "$LABEL" = "before" ]; then
  sed -i "s#^pytest_add_cli_args=.*#pytest_add_cli_args=-p no:cacheprovider --timeout=20 --ignore-glob=tests/test_*_mutants.py#" setup.cfg
fi
rm -rf mutants
.venv/bin/mutmut run --max-children "${CHILDREN:-4}" >/dev/null 2>&1 || true
{
  echo "module: $MOD"
  .venv/bin/mutmut results --all true 2>/dev/null | awk '{print $NF}' | sort | uniq -c
  echo "---- survivors"
  .venv/bin/mutmut results 2>/dev/null | grep -E ": (survived|no tests)" | sed 's/: .*//' | while read -r n; do
    echo "### $n"; .venv/bin/mutmut show "$n" 2>/dev/null | grep -E '^[-+][^-+]' || true
  done
} > "$OUT"
sed -n 1,6p "$OUT"
