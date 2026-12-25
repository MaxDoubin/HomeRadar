#!/usr/bin/env bash
# Build the Home Radar desktop resources (frontend + frozen backend).
#
# Usage: desktop/build.sh [--installer]
#   --installer   also run `npm run build` (electron-builder) at the end.
#                 Can also be enabled with HOMERADAR_BUILD_INSTALLER=1.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/.." && pwd)"
cd "${repo_root}"

build_installer="${HOMERADAR_BUILD_INSTALLER:-0}"
for arg in "$@"; do
  case "${arg}" in
    --installer) build_installer=1 ;;
    *) echo "Unknown argument: ${arg}" >&2; exit 2 ;;
  esac
done

# Pick a Python 3 interpreter: python3, then python, then the Windows launcher.
python_bootstrap=()
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info[0] != 3)' 2>/dev/null; then
  python_bootstrap=(python3)
elif command -v python >/dev/null 2>&1 && python -c 'import sys; sys.exit(sys.version_info[0] != 3)' 2>/dev/null; then
  python_bootstrap=(python)
elif command -v py >/dev/null 2>&1 && py -3 -c 'import sys' 2>/dev/null; then
  python_bootstrap=(py -3)
else
  echo "Python 3 is required (tried python3, python, py -3)." >&2
  exit 1
fi

echo "Building Home Radar dashboard..."
(
  cd frontend
  npm ci
  npm run build
)

echo "Packaging Home Radar backend..."
# A dedicated venv keeps PyInstaller out of the developer's test .venv.
build_venv=".build-venv"
"${python_bootstrap[@]}" -m venv "${build_venv}"
if [[ -f "${build_venv}/Scripts/python.exe" ]]; then
  python_cmd="${build_venv}/Scripts/python.exe"
else
  python_cmd="${build_venv}/bin/python"
fi
"${python_cmd}" -m pip install --upgrade pip
"${python_cmd}" -m pip install -r backend/requirements-build.txt

"${python_cmd}" scripts/package_backend.py

echo "Smoke-testing packaged backend..."
"${python_cmd}" scripts/smoke_packaged_backend.py desktop/resources/homeradar-backend*

echo "Installing desktop dependencies..."
(
  cd desktop
  npm ci
  npm test
)

if [[ "${build_installer}" == "1" ]]; then
  echo "Building installer..."
  (
    cd desktop
    npm run build
  )
fi

echo "Desktop resources are ready in desktop/resources/."
