#!/usr/bin/env bash
# Build the web dashboard in <root>/frontend/dist (default: this checkout).
#
#   scripts/build_dashboard.sh [ROOT]
#
# Building needs Node.js 20.19 or newer; Debian 12 and Ubuntu 24.04 ship 18. When there is
# no recent Node here, the official one is downloaded from nodejs.org, checked against the
# checksum below, used for this build and deleted. Running Home Radar needs no Node at all.
set -euo pipefail

node_version=22.24.0
declare -A node_sha256=(
  [x64]=d97f6cf3dcda8aac8401ffc168b0e6b6debb387a10816752e40e4bc88de33fa2
  [arm64]=2c80687029b236cb3db838be270e061391b6cee0bf32ac9aa303a3f15c405152
  [armv7l]=94948a384274ed827f2c4cdb0e1c0a903fea0dd115d3b26b7118d40df06c6eb7
)

root="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")/..}" && pwd)"

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT

node_is_recent() {
  command -v node >/dev/null && command -v npm >/dev/null || return 1
  node -e 'const [major, minor] = process.versions.node.split(".").map(Number);
    process.exit((major === 20 && minor >= 19) || (major === 22 && minor >= 12) || major > 22 ? 0 : 1)'
}

download_node() {
  local arch name
  case "$(uname -m)" in
    x86_64) arch=x64 ;;
    aarch64 | arm64) arch=arm64 ;;
    armv7l) arch=armv7l ;;
    *)
      echo "There is no ready-made Node.js for this computer ($(uname -m))." >&2
      echo "Install Node.js 20.19 or newer yourself, then run this again." >&2
      return 1
      ;;
  esac
  # A 64-bit kernel under a 32-bit system (common on Raspberry Pi) needs the 32-bit build.
  if [[ "${arch}" == arm64 && "$(getconf LONG_BIT)" == 32 ]]; then arch=armv7l; fi
  name="node-v${node_version}-linux-${arch}"
  echo "Downloading Node.js ${node_version} for this build only..."
  curl --fail --silent --show-error --location --retry 3 --output "${work}/node.tar.xz" \
    "https://nodejs.org/dist/v${node_version}/${name}.tar.xz"
  if ! echo "${node_sha256[${arch}]}  ${work}/node.tar.xz" | sha256sum --check --status; then
    echo "The Node.js download does not match its checksum, so it was not used." >&2
    return 1
  fi
  tar -xJf "${work}/node.tar.xz" -C "${work}"
  export PATH="${work}/${name}/bin:${PATH}"
}

if ! node_is_recent; then download_node; fi

# npm and Node would otherwise leave caches in root's home directory and /tmp.
export TMPDIR="${work}" npm_config_cache="${work}/npm-cache" npm_config_update_notifier=false npm_config_fund=false
npm --prefix "${root}/frontend" ci --no-audit
npm --prefix "${root}/frontend" run build
rm -rf "${root}/frontend/node_modules"
test -f "${root}/frontend/dist/index.html"
