#!/bin/sh
# Launch the Home Radar wall display in Chromium kiosk mode.
# Waits for the local backend to answer /health (it can take a while to start
# on old hardware), keeps the screen awake, shows the LAN address on the page,
# and restarts the browser if it ever exits or crashes.
set -u

PORT="${HOMERADAR_API_PORT:-8000}"
BASE="http://127.0.0.1:${PORT}"

# Never let the display blank or power down.
if command -v xset >/dev/null 2>&1; then
    xset s off || true
    xset s noblank || true
    xset -dpms || true
fi

while true; do
    until curl -fsS --max-time 3 "${BASE}/health" >/dev/null 2>&1; do
        sleep 2
    done

    ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
    url="${BASE}/kiosk/status-display.html"
    [ -n "${ip}" ] && url="${url}#lan=http://${ip}:${PORT}"

    chromium --kiosk --no-first-run --noerrdialogs --disable-infobars \
        --disable-session-crashed-bubble --check-for-update-interval=31536000 \
        "${url}"
    sleep 3
done
