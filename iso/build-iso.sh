#!/usr/bin/env bash
# Build the amd64 Home Radar live ISO (Debian bookworm, live-build).
#
# i386 is intentionally NOT built: uvloop and pydantic-core publish no i386
# manylinux wheels and the chroot has no compiler/Rust toolchain, so the hook
# cannot install backend/requirements.txt there. Old 32-bit-only machines should
# use Debian i386 netinst or the other documented install paths instead.
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]] || ! command -v lb >/dev/null 2>&1; then
  echo "Build on Debian 12/13 with: sudo apt install live-build rsync git"
  exit 1
fi

iso_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${iso_root}/.." && pwd)"
cd "${iso_root}"

# A maintainer's secrets must never be baked into a distributable image.
for secret in "${repo_root}/.env" "${repo_root}"/.env.[!e]* "${repo_root}/backend/.env"; do
  if [[ -e "${secret}" ]]; then
    echo "Refusing to build: ${secret} exists. Move it away; it would leak into the ISO." >&2
    exit 1
  fi
done

if ! git -C "${repo_root}" rev-parse --git-dir >/dev/null 2>&1; then
  echo "Refusing to build: ${repo_root} is not a git checkout (only tracked files are packaged)." >&2
  exit 1
fi

# Start from an empty tree: with --files-from, rsync --delete cannot prune files
# left over from an earlier build (for example a since-removed .env).
rm -rf config/includes.chroot/opt/homeradar
mkdir -p config/package-lists config/includes.chroot/opt/homeradar
# Package only git-tracked files, minus the ISO config itself and non-runtime
# trees, so caches, previous ISOs, local databases and build output stay out.
rsync -a \
  --files-from=<(git -C "${repo_root}" ls-files -z \
      | grep -zEv '^(iso|desktop|mobile|tests|docs|\.github)/' ) --from0 \
  "${repo_root}/" config/includes.chroot/opt/homeradar/

arch=amd64
lb clean
lb config \
  --distribution bookworm \
  --architectures "${arch}" \
  --binary-images iso-hybrid \
  --debian-installer live \
  --archive-areas "main contrib non-free-firmware" \
  --bootappend-live "boot=live components quiet splash"
lb build

if [[ -f "live-image-${arch}.hybrid.iso" ]]; then
  mv "live-image-${arch}.hybrid.iso" "${iso_root}/live-image-${arch}.hybrid.iso.new"
  mv "${iso_root}/live-image-${arch}.hybrid.iso.new" "${iso_root}/live-image-${arch}.hybrid.iso"
  echo "ISO created: ${iso_root}/live-image-${arch}.hybrid.iso"
else
  echo "Build finished but live-image-${arch}.hybrid.iso was not found." >&2
  exit 1
fi
