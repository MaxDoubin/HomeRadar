#!/usr/bin/env bash
# Install or upgrade Home Radar natively on Debian/Ubuntu (systemd).
# Safe to re-run: it backs up the database, stops the service, syncs the code,
# keeps your existing /etc/homeradar/homeradar.env values, and restarts.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this installer with sudo."
  exit 1
fi

# Always operate on the repository this script lives in, never the caller's cwd.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repo_root}"
if [[ ! -f backend/main.py || ! -d deploy || ! -f backend/requirements.txt ]]; then
  echo "Refusing to install: ${repo_root} does not look like a Home Radar checkout"
  echo "(expected backend/main.py, backend/requirements.txt and deploy/)."
  exit 1
fi

install_root=/opt/homeradar
config_root=/etc/homeradar
data_root=/var/lib/homeradar
service_user=homeradar
service_group=homeradar
env_file="${config_root}/homeradar.env"
min_node_major=20

apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates curl iproute2 net-tools nodejs npm python3 python3-pip python3-venv rsync

# The dashboard is built with Vite/Vitest, which need a reasonably modern Node.
# Debian bookworm ships Node 18, so fail early with a clear message instead of
# a confusing build error halfway through an upgrade.
node_major="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
if [[ "${node_major}" -lt "${min_node_major}" ]]; then
  echo "Node.js ${min_node_major}+ is required to build the dashboard; found $(node --version 2>/dev/null || echo none)."
  echo "Install a current Node.js (for example from https://nodejs.org or NodeSource), then re-run this script."
  exit 1
fi

if ! getent group "${service_group}" >/dev/null; then
  groupadd --system "${service_group}"
fi
if ! id -u "${service_user}" >/dev/null 2>&1; then
  useradd \
    --system \
    --gid "${service_group}" \
    --home-dir "${data_root}" \
    --shell /usr/sbin/nologin \
    "${service_user}"
fi

install -d -m 0755 -o root -g root "${install_root}" "${config_root}"
install -d -m 0750 -o "${service_user}" -g "${service_group}" "${data_root}"

restore_on_failure() {
  local rc=$?
  if [[ ${rc} -ne 0 ]]; then
    echo "Upgrade failed; restarting the previous service." >&2
    systemctl start homeradar.service || true
  fi
}

was_active=false
if systemctl is-active --quiet homeradar.service 2>/dev/null; then
  was_active=true
fi

# Upgrade safety: stop the service so the database is quiescent, then copy it
# aside before any new code runs against it.
if [[ "${was_active}" == true ]]; then
  systemctl stop homeradar.service
  # If anything below fails, bring the previous version back up.
  trap restore_on_failure EXIT
fi
# Everything in the data folder belongs to the service user, so work there as that user.
# As root, a link planted in the folder could make this script overwrite or hand over any
# file on the machine.
as_service() { runuser -u "${service_user}" -- "$@"; }

if [[ -f "${data_root}/homeradar.db" ]]; then
  backup_dir="${data_root}/backups"
  as_service install -d -m 0700 "${backup_dir}"
  backup_file="${backup_dir}/pre-upgrade-$(date +%Y%m%d-%H%M%S).db"
  # A complete copy, passwords included, so nobody else may read it, however loose the
  # mode of the database was. The app takes the passwords out after a day.
  for suffix in "" -wal -shm; do
    if [[ -f "${data_root}/homeradar.db${suffix}" ]]; then
      # shellcheck disable=SC2016  # expanded by the inner shell
      as_service bash -c 'umask 077; cp --preserve=timestamps -- "$1" "$2"' _ "${data_root}/homeradar.db${suffix}" "${backup_file}${suffix}"
    fi
  done
  echo "Database backed up to ${backup_file}"
fi

rsync -a --delete \
  --exclude .git \
  --exclude .github \
  --exclude .env \
  --exclude '.env.*' \
  --exclude .venv \
  --exclude node_modules \
  --exclude frontend/dist \
  --exclude backend/data \
  --exclude /data \
  --exclude /tests \
  --exclude /desktop \
  --exclude /mobile \
  --exclude /iso \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude .pytest_cache \
  --exclude .mypy_cache \
  --exclude .ruff_cache \
  --exclude '*.iso' \
  "${repo_root}/" "${install_root}/"

python3 -m venv "${install_root}/.venv"
"${install_root}/.venv/bin/python" -m pip install --quiet --upgrade pip
"${install_root}/.venv/bin/python" -m pip install --quiet -r "${install_root}/backend/requirements.txt"

# Build needs devDependencies (vite), so a plain `npm ci` is required here; the
# runtime appliance never executes Node. node_modules is removed afterwards.
npm --prefix "${install_root}/frontend" ci
npm --prefix "${install_root}/frontend" run build
rm -rf "${install_root}/frontend/node_modules"

chown -R root:root "${install_root}"
chmod -R go-w "${install_root}"

if [[ ! -f "${env_file}" ]]; then
  install -m 0640 -o root -g "${service_group}" \
    "${install_root}/deploy/homeradar.env.example" "${env_file}"
else
  # Never overwrite the owner's values; only append variables that are new in
  # this release (keys absent from the file), so upgrades pick up new settings.
  added=0
  while IFS= read -r line; do
    [[ "${line}" =~ ^[A-Z][A-Z0-9_]*= ]] || continue
    key="${line%%=*}"
    if ! grep -Eq "^[#[:space:]]*${key}=" "${env_file}"; then
      if [[ "${added}" -eq 0 ]]; then
        printf '\n# Added by setup.sh on %s\n' "$(date +%F)" >>"${env_file}"
      fi
      printf '%s\n' "${line}" >>"${env_file}"
      added=$((added + 1))
      echo "Added new setting to ${env_file}: ${key}"
    fi
  done <"${install_root}/deploy/homeradar.env.example"
  chown root:"${service_group}" "${env_file}"
  chmod 0640 "${env_file}"
fi

install -m 0644 "${install_root}/deploy/homeradar.service" /etc/systemd/system/
install -m 0644 "${install_root}/deploy/homeradar-blocklists.service" /etc/systemd/system/
install -m 0644 "${install_root}/deploy/homeradar-blocklists.timer" /etc/systemd/system/
systemctl daemon-reload

# Fetch blocklists once before the first start so DNS blocking works at once.
# Run the real (hardened) oneshot unit rather than sourcing the env file in a
# shell: systemd's EnvironmentFile syntax allows unquoted spaces that a shell
# would misparse. Best effort: a network hiccup must not abort the install.
echo "Downloading blocklists (one-time, may take a minute)..."
if ! systemctl start homeradar-blocklists.service; then
  echo "Blocklist download failed; the daily timer will retry."
fi

systemctl enable homeradar.service homeradar-blocklists.timer
systemctl restart homeradar.service
systemctl start homeradar-blocklists.timer

# These copies can hold everything, the access token included, so keep only the newest three.
# The list is read once the new version is running.
if [[ -d "${data_root}/backups" ]]; then
  # shellcheck disable=SC2016  # expanded by the inner shell
  as_service bash -c '
    ls -1t "$1"/pre-upgrade-*.db 2>/dev/null | tail -n +4 | while IFS= read -r old; do
      rm -f -- "${old}" "${old}-wal" "${old}-shm"
    done' _ "${data_root}/backups"
fi

port="$(sed -n 's/^HOMERADAR_API_PORT=["'\'']\{0,1\}\([0-9]\{1,\}\).*/\1/p' "${env_file}" | tail -n 1)"
appliance_ip="$(hostname -I | awk '{print $1}')"
echo
echo "Home Radar is running at http://${appliance_ip:-127.0.0.1}:${port:-8000}"
echo "Retrieve the temporary first-run code with:"
echo "  sudo journalctl -u homeradar --no-pager | grep 'PAIRING CODE'"
echo
echo "Do not change your router DNS setting until one test client works correctly."
echo "Configuration: ${env_file}"
