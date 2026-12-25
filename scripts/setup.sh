#!/usr/bin/env bash
# Install or upgrade Home Radar natively on Debian/Ubuntu (systemd).
#
#   sudo ./scripts/setup.sh
#
# Safe to run again. The new version is built next to the installed one while that keeps
# working, so DNS is down only for the switch. The database is copied aside first, your
# /etc/homeradar/homeradar.env values are kept, and if anything goes wrong, the previous
# version and its database come back.
set -euo pipefail

install_root=/opt/homeradar
config_root=/etc/homeradar
data_root=/var/lib/homeradar
unit_root=/etc/systemd/system
service_user=homeradar
service_group=homeradar
env_file="${config_root}/homeradar.env"
units=(homeradar.service homeradar-blocklists.service homeradar-blocklists.timer)
new_root="${install_root}.new"
old_root="${install_root}.old"
keep_upgrade_copies=3
# How long a start may take on a slow disk with a big database, and how many times systemd may
# have to restart it before it counts as broken without waiting for the rest of that time.
health_timeout=300
broken_after_restarts=3
# A month of history from a busy home takes minutes to convert on an old disk.
database_timeout=7200

fail() {
  printf '%s\n' "$@" >&2
  exit 1
}

if [[ "${EUID}" -ne 0 ]]; then fail "Run this installer with sudo."; fi

# Always operate on the repository this script lives in, never the caller's cwd.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${repo_root}"
if [[ ! -f backend/main.py || ! -d deploy || ! -f backend/requirements.txt ]]; then
  fail "Refusing to install: ${repo_root} does not look like a Home Radar checkout" \
    "(expected backend/main.py, backend/requirements.txt and deploy/)."
fi
if [[ "${repo_root}" == "${install_root}" ]]; then
  fail "Run this from your download of Home Radar, not from ${install_root}."
fi
if ! command -v apt-get >/dev/null || ! command -v systemctl >/dev/null; then
  fail "This installer needs Debian or Ubuntu with systemd." \
    "On other systems use Docker: see docs/INSTALL.md."
fi

exec 9>/run/lock/homeradar-setup.lock
flock --nonblock 9 || fail "Another Home Radar installation is already running."

apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates curl iproute2 net-tools python3 python3-venv rsync xz-utils
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  fail "Home Radar needs Python 3.11 or newer; this system has $(python3 --version)." \
    "Debian 12, Ubuntu 24.04 and later have it. On an older system use Docker: see docs/INSTALL.md."
fi

if ! getent group "${service_group}" >/dev/null; then groupadd --system "${service_group}"; fi
if ! id -u "${service_user}" >/dev/null 2>&1; then
  useradd --system --gid "${service_group}" --home-dir "${data_root}" \
    --shell /usr/sbin/nologin "${service_user}"
fi
install -d -m 0755 -o root -g root "${config_root}"
install -d -m 0750 -o "${service_user}" -g "${service_group}" "${data_root}"

# ---------------------------------------------------------------- build the new version

# An earlier run that was cut off between the two renames left only the old version.
if [[ ! -e "${install_root}" && -d "${old_root}" ]]; then mv "${old_root}" "${install_root}"; fi

previous=false
if [[ -f "${install_root}/backend/main.py" ]]; then previous=true; fi
# Only a service that was stopped on purpose stays off after a failed upgrade. One that is
# waiting for its next restart, or that systemd gave up on, is meant to run.
was_wanted=true
case "$(systemctl is-active homeradar.service 2>/dev/null || true)" in
  inactive | deactivating | unknown | "") was_wanted=false ;;
esac

timer_was_active=false
if systemctl is-active --quiet homeradar-blocklists.timer 2>/dev/null; then timer_was_active=true; fi

switched=false
db_copy=""
db_copied=false
unit_copies=""
database_job=""

# Everything in the data folder belongs to the service user, so work there as that user: as
# root, a link planted in the folder could make this script overwrite any file.
as_service() { runuser -u "${service_user}" -- "$@"; }

# The port in the settings file, or the built-in one.
api_port() {
  local port
  port="$(sed -n 's/^HOMERADAR_API_PORT=["'\'']\{0,1\}\([0-9]\{1,\}\).*/\1/p' "${env_file}" | tail -n 1)"
  echo "${port:-8000}"
}

health() {
  curl --fail --silent --noproxy '*' --max-time 5 "http://127.0.0.1:$(api_port)/health"
}

# systemd counts the starts of the last minutes, crashed ones included, and refuses the next
# one after too many. The version started here must not pay for the crashes of another.
start_homeradar() {
  # Fails when systemd never saw the service, and then there is nothing to forget.
  systemctl reset-failed homeradar.service 2>/dev/null || true
  systemctl restart homeradar.service
}

wait_until_healthy() {
  local deadline=$((SECONDS + health_timeout)) restarts
  while ((SECONDS < deadline)); do
    if health >/dev/null; then return 0; fi
    restarts="$(systemctl show --property NRestarts --value homeradar.service)"
    if ((${restarts:-0} >= broken_after_restarts)); then return 1; fi
    sleep 1
  done
  return 1
}

# Say so before anything stops. The copy takes the size of the database once more; building
# the indexes 2.0 adds to a 1.x history takes a little more than that again.
check_free_space() {
  local size needed free
  if [[ ! -f "${data_root}/homeradar.db" ]]; then return 0; fi
  size="$({ du --total --block-size=1M "${data_root}/homeradar.db" "${data_root}/homeradar.db-wal" 2>/dev/null || true; } |
    tail -n 1 | cut -f 1)"
  needed=$((size * 5 / 2 + 50))
  free="$(df --output=avail --block-size=1M "${data_root}" | tail -n 1 | tr -d ' ')"
  if ((free >= needed)); then return 0; fi
  fail "There is not enough free disk space to upgrade safely, so nothing was changed." \
    "The upgrade needs ${needed} MB free in ${data_root}; there are ${free} MB." \
    "See what takes up space with: sudo du -xh --max-depth=2 / | sort -h | tail -n 20" \
    "Removing downloaded packages often helps: sudo apt-get clean"
}

# Upgrades the database as its own step. On a large one this takes longer than a start may
# take, and a slow disk must not look like a broken release.
upgrade_database() {
  local started=${SECONDS} next=30
  (
    cd "${install_root}"
    exec timeout "${database_timeout}" runuser -u "${service_user}" -- \
      env HOMERADAR_DATA_DIR="${data_root}" HOMERADAR_DB_PATH="${data_root}/homeradar.db" \
      "${install_root}/.venv/bin/python" -c 'from backend.db import init_db; init_db()'
  ) &
  database_job=$!
  while kill -0 "${database_job}" 2>/dev/null; do
    sleep 1
    if ((SECONDS - started >= next)); then
      echo "Still preparing the database (${next} seconds so far). Please leave the computer on."
      next=$((next * 2))
    fi
  done
  wait "${database_job}" || return 1
  database_job=""
}

# Puts the copy back by renaming it: that needs no free space and leaves no old copy behind.
restore_database() {
  as_service rm -f "${data_root}/homeradar.db" "${data_root}/homeradar.db-wal" "${data_root}/homeradar.db-shm"
  local suffix
  for suffix in -wal -shm ""; do
    if [[ -f "${db_copy}${suffix}" ]]; then
      as_service mv "${db_copy}${suffix}" "${data_root}/homeradar.db${suffix}"
    fi
  done
}

# Runs on every exit: tidies up, and on a failed upgrade puts the previous version back.
finish() {
  local rc=$?
  trap - EXIT
  set +e
  if [[ -n "${database_job}" ]]; then
    kill "${database_job}" 2>/dev/null
    wait "${database_job}" 2>/dev/null
  fi
  if [[ ${rc} -ne 0 && "${switched}" == true ]]; then
    systemctl stop homeradar.service
    if [[ "${db_copied}" == true ]]; then restore_database; fi
    if [[ "${previous}" == true && -d "${old_root}" ]]; then
      echo "The new version could not take over. Putting the previous one back..." >&2
      rm -rf "${install_root}"
      mv "${old_root}" "${install_root}"
      if [[ -n "${unit_copies}" ]]; then cp -p "${unit_copies}"/* "${unit_root}/"; fi
      systemctl daemon-reload
    fi
  elif [[ ${rc} -ne 0 && -n "${db_copy}" ]]; then
    # Unfinished, or no longer needed. An unfinished one may have filled the disk.
    as_service rm -f "${db_copy}" "${db_copy}-wal" "${db_copy}-shm"
  fi
  if [[ ${rc} -ne 0 && "${timer_was_active}" == true ]]; then
    systemctl start homeradar-blocklists.timer
  fi
  if [[ ${rc} -ne 0 && "${previous}" == true && "${was_wanted}" == true ]]; then
    start_homeradar
    if wait_until_healthy; then
      echo "The upgrade failed. The previous version is running again, with your data unchanged." >&2
    else
      echo "The upgrade failed and the previous version did not start either. Its log:" >&2
      echo "  sudo journalctl -u homeradar --no-pager -n 50" >&2
    fi
  elif [[ ${rc} -ne 0 && "${previous}" == true && "${switched}" == true ]]; then
    systemctl reset-failed homeradar.service 2>/dev/null
    echo "The upgrade failed. The previous version is back, with your data unchanged. It was not" >&2
    echo "running before, so it was not started. Start it with: sudo systemctl start homeradar" >&2
  fi
  rm -rf "${new_root}"
  if [[ -n "${unit_copies}" ]]; then rm -rf "${unit_copies}"; fi
  exit "${rc}"
}
trap finish EXIT
trap 'exit 130' INT TERM

check_free_space

rm -rf "${new_root}"
install -d -m 0755 -o root -g root "${new_root}"
rsync -a \
  --exclude .git \
  --exclude .github \
  --exclude .env \
  --exclude '.env.*' \
  --exclude .venv \
  --exclude node_modules \
  --exclude frontend/dist \
  --exclude backend/data \
  --exclude /data \
  --exclude /build \
  --exclude /dist \
  --exclude /tests \
  --exclude /e2e \
  --exclude /desktop \
  --exclude /mobile \
  --exclude /iso \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude .pytest_cache \
  --exclude .mypy_cache \
  --exclude .ruff_cache \
  --exclude '*.iso' \
  "${repo_root}/" "${new_root}/"

python3 -m venv "${new_root}/.venv"
"${new_root}/.venv/bin/python" -m pip install --quiet --no-cache-dir --upgrade pip
"${new_root}/.venv/bin/python" -m pip install --quiet --no-cache-dir -r "${new_root}/backend/requirements.txt"
# The service may not write here, so without this it would compile itself on every start.
"${new_root}/.venv/bin/python" -m compileall -q "${new_root}/backend"
"${new_root}/scripts/build_dashboard.sh" "${new_root}"

chown -R root:root "${new_root}"
chmod -R u=rwX,go=rX "${new_root}"

# ---------------------------------------------------------------- settings

if [[ ! -f "${env_file}" ]]; then
  install -m 0640 -o root -g "${service_group}" "${new_root}/deploy/homeradar.env.example" "${env_file}"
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
  done <"${new_root}/deploy/homeradar.env.example"
  chown root:"${service_group}" "${env_file}"
  chmod 0640 "${env_file}"
fi

# ---------------------------------------------------------------- switch over

check_free_space # again: the build took some, and history grows
if [[ "${was_wanted}" == true ]]; then systemctl stop homeradar.service; fi
systemctl stop homeradar-blocklists.timer homeradar-blocklists.service 2>/dev/null || true

if [[ -f "${data_root}/homeradar.db" ]]; then
  backup_dir="${data_root}/backups"
  as_service install -d -m 0700 "${backup_dir}"
  db_copy="${backup_dir}/pre-upgrade-$(date +%Y%m%d-%H%M%S).db"
  # A complete copy, passwords included, so nobody else may read it, however loose the mode of
  # the database was. The app takes the passwords out after a day.
  for suffix in "" -wal -shm; do
    if [[ -f "${data_root}/homeradar.db${suffix}" ]]; then
      as_service install -p -m 0600 "${data_root}/homeradar.db${suffix}" "${db_copy}${suffix}"
    fi
  done
  db_copied=true
  echo "Database copied to ${db_copy}"
fi

unit_copies="$(mktemp -d)"
for unit in "${units[@]}"; do
  if [[ -f "${unit_root}/${unit}" ]]; then cp -p "${unit_root}/${unit}" "${unit_copies}/"; fi
done

rm -rf "${old_root}"
switched=true
if [[ -e "${install_root}" ]]; then mv "${install_root}" "${old_root}"; fi
mv "${new_root}" "${install_root}"
# Files an owner may have kept inside the program folder.
for kept in .env data backend/data; do
  if [[ -e "${old_root}/${kept}" && ! -e "${install_root}/${kept}" ]]; then
    cp -a "${old_root}/${kept}" "${install_root}/${kept}"
  fi
done
for unit in "${units[@]}"; do install -m 0644 "${install_root}/deploy/${unit}" "${unit_root}/"; done
systemctl daemon-reload

if [[ "${db_copied}" == true ]]; then
  echo "Preparing the database for this version. A long history can take several minutes..."
  upgrade_database || fail \
    "The database could not be prepared. The reason is above, unless it took over two hours."
fi

if [[ ! -s "${data_root}/blocklist.txt" ]]; then
  # Before the very first start, so DNS blocking works at once. Best effort: a network
  # hiccup must not abort the install.
  echo "Downloading blocklists (one time, may take a minute)..."
  if ! systemctl start homeradar-blocklists.service; then
    echo "The blocklist download failed. It is tried again every day."
  fi
fi

systemctl enable --quiet homeradar.service homeradar-blocklists.timer
start_homeradar
if ! wait_until_healthy; then
  journalctl -u homeradar --no-pager -n 30 >&2 || true
  fail "This version of Home Radar does not start; the end of its log is above."
fi
systemctl start homeradar-blocklists.timer

switched=false
rm -rf "${old_root}"
# These copies can hold everything, the access token included, so keep only the newest few.
if [[ -d "${data_root}/backups" ]]; then
  # shellcheck disable=SC2016  # expanded by the inner shell
  as_service bash -c '
    cd "$1" && find . -maxdepth 1 -name "pre-upgrade-*.db" | sort -r | tail -n "+$2" |
      while IFS= read -r old; do rm -f -- "${old}" "${old}-wal" "${old}-shm"; done
  ' _ "${data_root}/backups" "$((keep_upgrade_copies + 1))"
fi

# ---------------------------------------------------------------- what to do next

appliance_ip="$(hostname -I | awk '{print $1}')"
echo
echo "Home Radar is running at http://${appliance_ip:-127.0.0.1}:$(api_port)"
echo "If it asks for a pairing code, this shows it:"
echo "  sudo journalctl -u homeradar --no-pager | grep 'PAIRING CODE:' | tail -n 1"
echo

listening="$(health | python3 -c '
import json, sys
dns = json.load(sys.stdin)["dns"]
print("no" if dns.get("enabled") and dns.get("listening") is False else "yes")' || echo yes)"
if [[ "${listening}" == no ]]; then
  echo "One thing is left: another program holds port 53, so websites are not filtered yet."
  if systemctl is-active --quiet systemd-resolved.service; then
    cat <<'EOF'
On this computer that is systemd-resolved. Hand the port over with:
  sudo mkdir -p /etc/systemd/resolved.conf.d
  printf '[Resolve]\nDNSStubListener=no\n' | sudo tee /etc/systemd/resolved.conf.d/homeradar.conf
  sudo ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf
  sudo systemctl restart systemd-resolved homeradar
EOF
  else
    echo "See which one with: sudo ss -lntup 'sport = :53'"
  fi
  echo "More help: docs/TROUBLESHOOTING.md"
else
  echo "Do not change your router DNS setting until one test client works correctly."
fi
echo "Settings: ${env_file}"
