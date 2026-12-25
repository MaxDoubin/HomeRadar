# Base images are pinned by tag. For fully reproducible builds append the digest
# (FROM image:tag@sha256:...), obtained with:
#   docker buildx imagetools inspect node:24-bookworm-slim
# Dependabot's docker ecosystem can then bump tag and digest together.
FROM node:24-bookworm-slim AS dashboard
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Digest pin: docker buildx imagetools inspect python:3.11-slim-bookworm
FROM python:3.11-slim-bookworm
WORKDIR /app

# Debian security updates intentionally remain unpinned so image rebuilds receive
# patched package revisions from the selected stable base image.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl iproute2 net-tools \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system homeradar \
    && useradd --system --gid homeradar --home-dir /app --shell /usr/sbin/nologin homeradar \
    && mkdir -p /data /app/frontend \
    && chown -R homeradar:homeradar /data /app

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY --chown=homeradar:homeradar backend backend
# The root filesystem is read-only at run time; compile now instead of on every start.
RUN python3 -m compileall -q backend
COPY --chown=homeradar:homeradar kiosk kiosk
COPY --chown=homeradar:homeradar --from=dashboard /src/frontend/dist frontend/dist
# So a backup can be restored without a checkout (docs/INSTALL.md, "Restoring a backup").
COPY --chown=homeradar:homeradar scripts/restore_backup.py scripts/restore_backup.py
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/homeradar-entrypoint

ENV HOMERADAR_DB_PATH=/data/homeradar.db \
    HOMERADAR_DATA_DIR=/data \
    HOMERADAR_API_HOST=0.0.0.0 \
    HOMERADAR_DNS_ENABLED=true \
    HOMERADAR_DNS_HOST=0.0.0.0 \
    HOMERADAR_DNS_PORT=53 \
    HOMERADAR_BLOCKLIST_AUTO_UPDATE=true \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

VOLUME ["/data"]
# The web server listens on $HOMERADAR_API_PORT, else on $PORT, which keeps platforms
# such as Render working without overrides. The app is told the same number: it announces
# the port to the phone apps and puts it in the weekly email's link.
ENV PORT=8000
EXPOSE 53/udp 53/tcp 8000/tcp
# No USER here on purpose: the entrypoint starts as root only to drop to the
# "homeradar" user while keeping NET_BIND_SERVICE/NET_RAW as ambient
# capabilities, which a plain non-root USER can't receive via --cap-add.

# hadolint ignore=DL3025
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl --fail "http://127.0.0.1:${HOMERADAR_API_PORT:-${PORT:-8000}}/health" || exit 1

ENTRYPOINT ["/usr/local/bin/homeradar-entrypoint"]
# backend.main starts the web server itself, so every install gets the same settings:
# forwarded headers are ignored unless HOMERADAR_TRUST_PROXY is set.
CMD ["sh", "-c", "export HOMERADAR_API_PORT=\"${HOMERADAR_API_PORT:-${PORT:-8000}}\"; exec python3 -m backend.main"]
