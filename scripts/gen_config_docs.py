#!/usr/bin/env python3
"""Generate docs/CONFIGURATION.md from backend/config.py.

Parses config.py with ast, finds every os.environ.get("HOMERADAR_*", default)
call, and emits a table of variable, default, type, and meaning. Defaults and
types come from the code; the prose meanings come from the MEANINGS table below.

Usage:
    python3 scripts/gen_config_docs.py          # rewrite docs/CONFIGURATION.md
    python3 scripts/gen_config_docs.py --check  # exit 1 if the file is stale
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "backend" / "config.py"
OUT = ROOT / "docs" / "CONFIGURATION.md"

MEANINGS = {
    "HOMERADAR_DB_PATH": "SQLite database file.",
    "HOMERADAR_DATA_DIR": "Directory for the blocklist, backups and other runtime data.",
    "HOMERADAR_LAN_SUBNET": "CIDR to scan (for example `192.168.1.0/24`). `auto` detects it from the active interface.",
    "HOMERADAR_ARP_SCAN_INTERVAL": "Seconds between automatic discovery passes.",
    "HOMERADAR_PORT_SCAN_TIMEOUT": "Per-port TCP connect timeout (seconds) used for fingerprinting.",
    "HOMERADAR_MDNS_TIMEOUT": "How long (seconds) each mDNS browse waits for answers.",
    "HOMERADAR_SSDP_TIMEOUT": "How long (seconds) each SSDP/UPnP discovery waits for answers.",
    "HOMERADAR_FINGERPRINT_WORKERS": "Concurrent device fingerprinting workers.",
    "HOMERADAR_API_HOST": "Address the dashboard/API binds to. Loopback by default; set `0.0.0.0` for LAN access (the Docker and systemd installs do).",
    "HOMERADAR_API_PORT": "TCP port for the dashboard and API.",
    "HOMERADAR_CORS_ORIGINS": "Comma-separated list of trusted browser origins. Empty disables cross-origin access.",
    "HOMERADAR_DNS_ENABLED": "Turn the DNS proxy on (`1`, `true` or `yes`).",
    "HOMERADAR_DNS_HOST": "Address the DNS proxy binds to. Use `0.0.0.0` to serve the LAN.",
    "HOMERADAR_DNS_PORT": "UDP/TCP port for the DNS proxy. Appliance installs use 53; the default 5354 needs no privileges.",
    "HOMERADAR_DNS_ALLOW_PUBLIC_CLIENTS": "Allow DNS queries from non-private source addresses. Leave `false` to avoid becoming an open resolver.",
    "HOMERADAR_DNS_UPSTREAM": "Single upstream resolver; also the default for `HOMERADAR_DNS_UPSTREAMS`.",
    "HOMERADAR_DNS_UPSTREAMS": "Comma-separated upstream resolvers, tried in observed health/latency order.",
    "HOMERADAR_DNS_UPSTREAM_PORT": "Port used when contacting upstream resolvers.",
    "HOMERADAR_DNS_TIMEOUT": "Seconds to wait for an upstream answer before failing over.",
    "HOMERADAR_DNS_CACHE_SIZE": "Maximum number of cached DNS answers.",
    "HOMERADAR_DNS_CACHE_MAX_TTL": "Upper bound (seconds) on how long an answer is cached.",
    "HOMERADAR_BLOCKLIST_PATH": "Normalized blocklist file the proxy loads.",
    "HOMERADAR_BLOCKLIST_UPDATE_HOURS": "Hours between automatic blocklist refreshes.",
    "HOMERADAR_BLOCKLIST_AUTO_UPDATE": "Refresh blocklists from inside the running service. Off by default; the systemd timer or the API update them otherwise.",
    "HOMERADAR_BLOCKLIST_URLS": "Comma-separated blocklist sources (hosts or domain-list format). Defaults to StevenBlack and OISD.",
    "HOMERADAR_ABUSEIPDB_API_KEY": "Optional AbuseIPDB key. Without it no IP reputation lookups happen. Never commit it.",
    "HOMERADAR_ABUSEIPDB_MIN_CONFIDENCE": "Minimum AbuseIPDB confidence score (0-100) treated as malicious.",
    "HOMERADAR_THREAT_CACHE_HOURS": "How long reputation results are cached.",
    "HOMERADAR_TRUST_SCORE_INTERVAL": "Seconds between trust score recalculations (see [TRUST_SCORE.md](TRUST_SCORE.md)).",
    "HOMERADAR_MAINTENANCE_INTERVAL": "Seconds between maintenance runs (pruning, daily backup, integrity check).",
    "HOMERADAR_TRAFFIC_RETENTION_DAYS": "Days of DNS/traffic metadata kept.",
    "HOMERADAR_ALERT_RETENTION_DAYS": "Days resolved alerts are kept.",
    "HOMERADAR_BACKUP_RETENTION_COUNT": "Number of daily SQLite backups retained.",
    "HOMERADAR_BACKUP_DIR": "Where backups are written.",
    "HOMERADAR_TRAFFIC_MONITOR_ENABLED": "Enable passive Scapy flow observation (may need `NET_ADMIN`/raw sockets).",
    "HOMERADAR_TRAFFIC_INTERFACE": "Network interface for passive capture. Empty lets the backend choose.",
    "HOMERADAR_TRAFFIC_FLUSH_SECONDS": "Seconds between flushes of aggregated flows to the database.",
    "HOMERADAR_CISA_KEV_URL": "Source of the CISA Known Exploited Vulnerabilities catalog.",
    "HOMERADAR_DEMO_MODE": "Demo mode: exposes the labelled attack simulator and demo household. Never enable on a real appliance.",
    "HOMERADAR_MDNS_ADVERTISE": "Advertise the appliance over mDNS so phone apps can find it. The desktop app turns this off.",
    "HOMERADAR_HOUSEHOLD_NAME": "Household name shown in the dashboard and digest emails.",
    "HOMERADAR_PUBLIC_URL": "Base URL used in links inside digest emails.",
    "HOMERADAR_SMTP_HOST": "SMTP server for the weekly digest. Empty disables email.",
    "HOMERADAR_SMTP_PORT": "SMTP port.",
    "HOMERADAR_SMTP_USERNAME": "SMTP login name.",
    "HOMERADAR_SMTP_PASSWORD": "SMTP password.",
    "HOMERADAR_SMTP_FROM": "Digest sender address.",
    "HOMERADAR_SMTP_TO": "Digest recipient address.",
    "HOMERADAR_SMTP_USE_TLS": "Use STARTTLS for SMTP.",
}

# Read directly by other modules rather than backend/config.py.
EXTRA = [
    (
        "HOMERADAR_TIMEZONE",
        "(unset)",
        "str",
        "IANA timezone (for example `America/Los_Angeles`) used for quiet hours and bedtimes when no "
        "household timezone is saved. Falls back to `TZ`, then the system clock. "
        "Read in `backend/dns/policy.py`, not `config.py`.",
    ),
]


def env_call(node):
    """Return (name, default_node) if node is os.environ.get('HOMERADAR_*', ...)."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
        and node.args[0].value.startswith("HOMERADAR_")
    ):
        return node.args[0].value, (node.args[1] if len(node.args) > 1 else None)
    return None


def first_env_call(expr):
    for child in ast.walk(expr):
        found = env_call(child)
        if found:
            return found
    return None


def format_default(default_node, py_defaults):
    if default_node is None:
        return "(unset)"
    if isinstance(default_node, ast.Name) and default_node.id in py_defaults:
        return format_default(py_defaults[default_node.id], py_defaults)
    try:
        value = ast.literal_eval(default_node)
    except Exception:
        text = ast.unparse(default_node)
        if text.startswith("str(") and text.endswith(")"):
            text = text[4:-1]
        text = text.replace("BASE_DIR", "<install dir>").replace("DATA_DIR", "<data dir>")
        text = text.replace('"', "").replace("'", "").replace(" / ", "/")
        return f"`{text}`"
    return f"`{value}`" if value != "" else "(empty)"


def infer_type(expr):
    text = ast.unparse(expr)
    if text.startswith("int("):
        return "int"
    if text.startswith("float("):
        return "float"
    if ".lower() in" in text:
        return "bool"
    if ".split(" in text:
        return "list (comma-separated)"
    if text.startswith("Path("):
        return "path"
    return "str"


def collect():
    tree = ast.parse(CONFIG.read_text(encoding="utf-8"))
    py_defaults = {}
    rows = []
    seen = set()
    for stmt in tree.body:
        if not (isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name)):
            continue
        found = first_env_call(stmt.value)
        if not found:
            continue
        var, default_node = found
        py_defaults[stmt.targets[0].id] = default_node
        if var in seen:
            continue
        seen.add(var)
        rows.append(
            (var, format_default(default_node, py_defaults), infer_type(stmt.value), MEANINGS.get(var, "(undocumented)"))
        )
    return rows


def render(rows):
    out = [
        "# Configuration reference",
        "",
        "<!-- GENERATED by scripts/gen_config_docs.py from backend/config.py. Do not edit by hand; "
        "re-run `python3 scripts/gen_config_docs.py`. -->",
        "",
        "Home Radar is configured entirely through environment variables. Set them in `.env` "
        "(Docker Compose), with `-e` flags (`docker run`), or in `/etc/homeradar/homeradar.env` "
        "(native install). Booleans accept `1`, `true` or `yes` (case-insensitive); anything else is false. "
        "Restart the service after changing a value.",
        "",
        "| Variable | Default | Type | Meaning |",
        "|---|---|---|---|",
    ]
    for var, default, kind, meaning in rows + EXTRA:
        out.append(f"| `{var}` | {default} | {kind} | {meaning} |")
    out += [
        "",
        f"{len(rows) + len(EXTRA)} variables. The standard `TZ` variable (not prefixed) is also honoured; "
        "set it on Docker so quiet hours and bedtimes follow your clock.",
        "",
    ]
    return "\n".join(out)


def main():
    text = render(collect())
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("docs/CONFIGURATION.md is stale; run scripts/gen_config_docs.py", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
