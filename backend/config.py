"""Central configuration for the Home Radar backend, sourced from environment variables."""
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller case
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = os.environ.get("HOMERADAR_DB_PATH", str(BASE_DIR / "data" / "homeradar.db"))
DATA_DIR = Path(os.environ.get("HOMERADAR_DATA_DIR", str(BASE_DIR / "data")))

# Network scanning
LAN_SUBNET = os.environ.get("HOMERADAR_LAN_SUBNET", "auto")
ARP_SCAN_INTERVAL_SECONDS = int(os.environ.get("HOMERADAR_ARP_SCAN_INTERVAL", "60"))
PORT_SCAN_TIMEOUT_SECONDS = float(os.environ.get("HOMERADAR_PORT_SCAN_TIMEOUT", "0.5"))
MDNS_DISCOVERY_TIMEOUT_SECONDS = float(os.environ.get("HOMERADAR_MDNS_TIMEOUT", "2.0"))
SSDP_DISCOVERY_TIMEOUT_SECONDS = float(os.environ.get("HOMERADAR_SSDP_TIMEOUT", "2.0"))
# -- Group E: discovery. Presence ticks are cheap; heavy work is throttled.
PORT_SCAN_ENABLED = os.environ.get("HOMERADAR_PORT_SCAN", "true").lower() in {"1", "true", "yes"}
FINGERPRINT_INTERVAL_HOURS = float(os.environ.get("HOMERADAR_FINGERPRINT_INTERVAL_HOURS", "12"))
# Active UDP sweep of the subnet runs every Nth cycle (and whenever the device list is empty).
FULL_SWEEP_EVERY_N_SCANS = max(1, int(os.environ.get("HOMERADAR_FULL_SWEEP_EVERY", "10")))
MAX_PORT_SCAN_SOCKETS = int(os.environ.get("HOMERADAR_MAX_PORT_SCAN_SOCKETS", "48"))
MAX_FINGERPRINT_WORKERS = int(os.environ.get("HOMERADAR_FINGERPRINT_WORKERS", "12"))

# TCP services that reveal useful device identity without performing an invasive scan.
COMMON_PORTS = [
    21, 22, 23, 53, 80, 81, 139, 443, 445, 515, 548, 554, 631,
    1400, 1883, 2869, 3389, 3689, 5000, 5001, 5357, 7000, 8000,
    8008, 8009, 8060, 8080, 8123, 8443, 8883, 9000, 9090, 9100,
    32400, 49152, 62078,
    3000, 3001, 3074, 5555, 5900, 8001, 8002, 8554, 9295, 37777,
]

# API. Local-only by default; appliance deployments explicitly opt into LAN binding.
API_HOST = os.environ.get("HOMERADAR_API_HOST", "127.0.0.1")
API_PORT = int(os.environ.get("HOMERADAR_API_PORT", "8000"))
CORS_ALLOW_ORIGINS = [
    value.strip()
    for value in os.environ.get("HOMERADAR_CORS_ORIGINS", "").split(",")
    if value.strip()
]

# DNS proxy and blocklists. Local-only by default. Docker/systemd appliance
# configurations explicitly bind to the LAN when DNS service is enabled.
DNS_ENABLED = os.environ.get("HOMERADAR_DNS_ENABLED", "false").lower() in {"1", "true", "yes"}
DNS_HOST = os.environ.get("HOMERADAR_DNS_HOST", "127.0.0.1")
DNS_PORT = int(os.environ.get("HOMERADAR_DNS_PORT", "5354"))
DNS_ALLOW_PUBLIC_CLIENTS = os.environ.get(
    "HOMERADAR_DNS_ALLOW_PUBLIC_CLIENTS", "false"
).lower() in {"1", "true", "yes"}
DNS_UPSTREAM = os.environ.get("HOMERADAR_DNS_UPSTREAM", "1.1.1.1")
DNS_UPSTREAMS = [
    value.strip()
    for value in os.environ.get("HOMERADAR_DNS_UPSTREAMS", DNS_UPSTREAM).split(",")
    if value.strip()
]
DNS_UPSTREAM_PORT = int(os.environ.get("HOMERADAR_DNS_UPSTREAM_PORT", "53"))
DNS_TIMEOUT_SECONDS = float(os.environ.get("HOMERADAR_DNS_TIMEOUT", "3"))
DNS_CACHE_SIZE = int(os.environ.get("HOMERADAR_DNS_CACHE_SIZE", "4096"))
DNS_CACHE_MAX_TTL = int(os.environ.get("HOMERADAR_DNS_CACHE_MAX_TTL", "3600"))
DNS_CACHE_MIN_TTL = int(os.environ.get("HOMERADAR_DNS_CACHE_MIN_TTL", "5"))
DNS_NEGATIVE_MAX_TTL = int(os.environ.get("HOMERADAR_DNS_NEGATIVE_MAX_TTL", "300"))
# Extra client networks allowed besides private/loopback/link-local (comma-separated CIDRs).
DNS_ALLOWED_NETWORKS = [
    value.strip()
    for value in os.environ.get("HOMERADAR_DNS_ALLOWED_NETWORKS", "").split(",")
    if value.strip()
]
# Per-client-IP token bucket; generous so a busy household never notices it.
DNS_RATE_LIMIT_QPS = float(os.environ.get("HOMERADAR_DNS_RATE_LIMIT_QPS", "300"))
DNS_RATE_LIMIT_BURST = float(os.environ.get("HOMERADAR_DNS_RATE_LIMIT_BURST", "600"))
DNS_WORKERS = int(os.environ.get("HOMERADAR_DNS_WORKERS", "8"))
DNS_UPSTREAM_WORKERS = int(os.environ.get("HOMERADAR_DNS_UPSTREAM_WORKERS", "32"))
DNS_QUEUE_SIZE = int(os.environ.get("HOMERADAR_DNS_QUEUE_SIZE", "512"))
DNS_STALE_SECONDS = float(os.environ.get("HOMERADAR_DNS_STALE_SECONDS", "2"))
DNS_TCP_WORKERS = int(os.environ.get("HOMERADAR_DNS_TCP_WORKERS", "16"))
DNS_TCP_MAX_PER_IP = int(os.environ.get("HOMERADAR_DNS_TCP_MAX_PER_IP", "8"))
DNS_TCP_IDLE_SECONDS = float(os.environ.get("HOMERADAR_DNS_TCP_IDLE_SECONDS", "8"))
DNS_TCP_CONNECTION_SECONDS = float(os.environ.get("HOMERADAR_DNS_TCP_CONNECTION_SECONDS", "30"))
DNS_SNAPSHOT_TTL_SECONDS = float(os.environ.get("HOMERADAR_DNS_SNAPSHOT_TTL", "2"))
DNS_LOG_QUEUE_SIZE = int(os.environ.get("HOMERADAR_DNS_LOG_QUEUE_SIZE", "5000"))
BLOCKLIST_PATH = Path(
    os.environ.get("HOMERADAR_BLOCKLIST_PATH", str(DATA_DIR / "blocklist.txt"))
)
BLOCKLIST_UPDATE_HOURS = int(os.environ.get("HOMERADAR_BLOCKLIST_UPDATE_HOURS", "24"))
BLOCKLIST_AUTO_UPDATE = os.environ.get(
    "HOMERADAR_BLOCKLIST_AUTO_UPDATE", "false"
).lower() in {"1", "true", "yes"}
# False: Home Radar never downloads a public list by itself, not even once when it is
# missing. The update buttons in the app still work.
LIST_DOWNLOADS = os.environ.get("HOMERADAR_LIST_DOWNLOADS", "true").lower() in {"1", "true", "yes"}
BLOCKLIST_URLS = [
    url.strip()
    for url in os.environ.get(
        "HOMERADAR_BLOCKLIST_URLS",
        (
            "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts,"
            "https://big.oisd.nl/domainswild2"
        ),
    ).split(",")
    if url.strip()
]

# Threat intelligence and scoring
ABUSEIPDB_API_KEY = os.environ.get("HOMERADAR_ABUSEIPDB_API_KEY", "")
ABUSEIPDB_MIN_CONFIDENCE = int(os.environ.get("HOMERADAR_ABUSEIPDB_MIN_CONFIDENCE", "70"))
THREAT_CACHE_HOURS = int(os.environ.get("HOMERADAR_THREAT_CACHE_HOURS", "24"))
TRUST_SCORE_INTERVAL_SECONDS = int(os.environ.get("HOMERADAR_TRUST_SCORE_INTERVAL", "300"))
MAINTENANCE_INTERVAL_SECONDS = int(os.environ.get("HOMERADAR_MAINTENANCE_INTERVAL", "3600"))
TRAFFIC_RETENTION_DAYS = int(os.environ.get("HOMERADAR_TRAFFIC_RETENTION_DAYS", "30"))
ALERT_RETENTION_DAYS = int(os.environ.get("HOMERADAR_ALERT_RETENTION_DAYS", "180"))
BACKUP_RETENTION_COUNT = int(os.environ.get("HOMERADAR_BACKUP_RETENTION_COUNT", "7"))
BACKUP_DIR = Path(os.environ.get("HOMERADAR_BACKUP_DIR", str(DATA_DIR / "backups")))
TRAFFIC_MONITOR_ENABLED = os.environ.get(
    "HOMERADAR_TRAFFIC_MONITOR_ENABLED", "false"
).lower() in {"1", "true", "yes"}
TRAFFIC_INTERFACE = os.environ.get("HOMERADAR_TRAFFIC_INTERFACE", "") or None
TRAFFIC_FLUSH_SECONDS = int(os.environ.get("HOMERADAR_TRAFFIC_FLUSH_SECONDS", "30"))
CISA_KEV_URL = os.environ.get(
    "HOMERADAR_CISA_KEV_URL",
    "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
)

# Demo mode: exposes POST /demo/simulate-attack, which injects a clearly-labeled
# synthetic alert (and, for the malicious-connection kind, a traffic_logs row)
# through the exact same create_alert/log_traffic code paths a real detection
# would use. Off by default -- a real appliance should never expose a button
# that fabricates security events.
DEMO_MODE_ENABLED = os.environ.get("HOMERADAR_DEMO_MODE", "false").lower() in {"1", "true", "yes"}
# With demo mode on, also fill the home with the labelled sample household at every
# start, so a visitor's first page is not an empty home. Ignored without demo mode.
DEMO_SEED_ON_START = os.environ.get("HOMERADAR_DEMO_SEED", "false").lower() in {"1", "true", "yes"}


def simulated_home() -> bool:
    """True when the home shown is the sample household, not the network around this computer.

    A demo runs in classrooms and offices, so nothing may then look at, probe or announce
    itself on the real network: every place that would asks this first.
    """
    return DEMO_MODE_ENABLED and DEMO_SEED_ON_START


# Advertise the appliance over mDNS so the phone apps can find it. The desktop
# app turns this off: a personal laptop shouldn't announce itself as an appliance.
MDNS_ADVERTISE = os.environ.get("HOMERADAR_MDNS_ADVERTISE", "true").lower() in {"1", "true", "yes"}

# Household and digest settings
HOUSEHOLD_NAME = os.environ.get("HOMERADAR_HOUSEHOLD_NAME", "My Home")
# Believe the client address in forwarded headers: only behind a proxy that overwrites them.
TRUST_PROXY = os.environ.get("HOMERADAR_TRUST_PROXY", "false").strip().lower() in {"1", "true", "yes"}
PUBLIC_BASE_URL = os.environ.get("HOMERADAR_PUBLIC_URL") or f"http://homeradar.local:{API_PORT}"
SMTP_HOST = os.environ.get("HOMERADAR_SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("HOMERADAR_SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("HOMERADAR_SMTP_USERNAME", "")
SMTP_PASSWORD = os.environ.get("HOMERADAR_SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("HOMERADAR_SMTP_FROM", "")
SMTP_TO = os.environ.get("HOMERADAR_SMTP_TO", "")
SMTP_USE_TLS = os.environ.get("HOMERADAR_SMTP_USE_TLS", "true").lower() in {"1", "true", "yes"}

# Group D: internet health checker, router checkup, privacy transparency.
HEALTH_CHECK_ENABLED = os.environ.get("HOMERADAR_HEALTH_CHECK_ENABLED", "true").lower() in {"1", "true", "yes"}
HEALTH_CHECK_INTERVAL_SECONDS = int(os.environ.get("HOMERADAR_HEALTH_CHECK_INTERVAL", "60"))
HEALTH_HTTPS_PROBE_URL = os.environ.get("HOMERADAR_HEALTH_PROBE_URL", "https://www.gstatic.com/generate_204")
HEALTH_HTTPS_PROBE_ENABLED = os.environ.get("HOMERADAR_HEALTH_PROBE_ENABLED", "true").lower() in {"1", "true", "yes"}
HEALTH_RETENTION_DAYS = int(os.environ.get("HOMERADAR_HEALTH_RETENTION_DAYS", "14"))
HEALTH_SLOW_DNS_MS = float(os.environ.get("HOMERADAR_HEALTH_SLOW_DNS_MS", "500"))
HEALTH_SLOW_HTTPS_MS = float(os.environ.get("HOMERADAR_HEALTH_SLOW_HTTPS_MS", "2000"))

# -- Group F: hardening ------------------------------------------------------
EVENT_RETENTION_DAYS = int(os.environ.get("HOMERADAR_EVENT_RETENTION_DAYS", "90"))
TRUST_HISTORY_KEEP = int(os.environ.get("HOMERADAR_TRUST_HISTORY_KEEP", "200"))
FINDING_RETENTION_DAYS = int(os.environ.get("HOMERADAR_FINDING_RETENTION_DAYS", "30"))
INFO_ALERT_EXPIRE_DAYS = int(os.environ.get("HOMERADAR_INFO_ALERT_EXPIRE_DAYS", "30"))
MAX_REQUEST_BODY_BYTES = int(os.environ.get("HOMERADAR_MAX_BODY_BYTES", str(256 * 1024)))
BACKUP_UPLOAD_MAX_BYTES = int(os.environ.get("HOMERADAR_BACKUP_UPLOAD_MAX_BYTES", str(1024 * 1024 * 1024)))
WARNING_ALERT_EXPIRE_DAYS = int(os.environ.get("HOMERADAR_WARNING_ALERT_EXPIRE_DAYS", "90"))
MAX_OPEN_ALERTS = int(os.environ.get("HOMERADAR_MAX_OPEN_ALERTS", "5000"))
