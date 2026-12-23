"""Home Radar appliance entrypoint: API, workers, DNS proxy, and dashboard."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import threading
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend import config, pairing, quarantine, services
from backend.api.hardening import install_hardening
from backend.api.routes import router as api_router
from backend.api.insights_routes import router as insights_router
from backend.api.websocket import router as websocket_router, shutdown_snapshot_hub
from backend.db import get_conn, init_db, migrations, models
from backend.discovery.scan_runner import run_discovery_scan, watch_for_stalls
from backend.dns import blocklist_schedule
from backend.alerts import digest_scheduler, smtp_settings
from backend.dns.proxy import DNSProxy
from backend.maintenance import backup_if_due, cleanup_database, forget_help_history
from backend.protection import dashboard_address, lan_ipv4 as _lan_ipv4
from backend.monitor import address_guard, lan_access
from backend.monitor.exposure_audit import audit_all
from backend.monitor.internet_health import run_health_check
from backend.monitor.cisa_kev import refresh_catalog_if_stale
from backend.monitor.traffic_analyzer import PassiveTrafficMonitor
from backend.monitor.trust_scoring import backfill_missing_trust, recalculate_all
from backend.security import ApplianceSecurityMiddleware, install_access_log_redaction
from backend.monitor import blocklist_status
from backend.runtime_helpers import start_parent_watchdog, warn_if_frontend_missing
from backend.services import blocklists

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("homeradar.main")
install_access_log_redaction()


# Group F: last_run / last_error per background loop (plain dict; exposed for diagnostics).
loop_status: dict[str, dict] = {}


def _record_loop(name: str, error: Exception | None = None) -> None:
    status = loop_status.setdefault(name, {"last_run": None, "last_error": None})
    status["last_run"] = datetime.now(timezone.utc).isoformat()
    status["last_error"] = None if error is None else f"{type(error).__name__}: {error}"


async def _discovery_loop():
    watch_for_stalls()
    while True:
        try:
            await asyncio.to_thread(_run_discovery)
            _record_loop("discovery")
        except Exception as exc:
            logger.exception("Discovery scan failed")
            _record_loop("discovery", exc)
        await _look_at_lan_access()
        await _rest_between_scans()


def _run_discovery() -> None:
    with get_conn() as conn:
        run_discovery_scan(conn)


def _run_lan_access() -> None:
    """Does this Mac let Home Radar talk to the home? One datagram to the router, only on a Mac."""
    with get_conn() as conn:
        lan_access.look(conn)


async def _look_at_lan_access() -> None:
    try:
        await asyncio.to_thread(_run_lan_access)
        _record_loop("lan_access")
    except Exception as exc:
        logger.exception("Could not tell whether this Mac lets Home Radar talk to the home")
        _record_loop("lan_access", exc)


HELD_BACK_LOOK_SECONDS = 15


async def _rest_between_scans() -> None:
    """Wait for the next scan. While a Mac holds Home Radar back, look more often, and scan
    as soon as it lets go: the family is sitting there waiting for their devices."""
    left = float(config.ARP_SCAN_INTERVAL_SECONDS)
    while lan_access.held_back() and left > HELD_BACK_LOOK_SECONDS:
        await asyncio.sleep(HELD_BACK_LOOK_SECONDS)
        left -= HELD_BACK_LOOK_SECONDS
        await _look_at_lan_access()
        if not lan_access.held_back():
            return
    await asyncio.sleep(left)


def _trust_pass() -> None:
    # The connection is opened inside the worker thread (sqlite3 objects are
    # thread-bound) so the event loop is never blocked by scoring work.
    with get_conn() as conn:
        audit_all(conn)
        recalculate_all(conn)


def _backfill_trust() -> None:
    with get_conn() as conn:
        backfill_missing_trust(conn)


def _maintenance_pass() -> None:
    with get_conn() as conn:
        forget_help_history(conn)  # before the backup below, so no copy keeps it
        cleanup_database(conn)
        migrations.continue_backfills(conn)
        quarantine.expire_guest_passes(conn)  # Group C: family
    backup_if_due()


async def _trust_loop():
    while True:
        try:
            await asyncio.to_thread(_trust_pass)
            _record_loop("trust")
        except Exception as exc:
            logger.exception("Trust score recalculation failed")
            _record_loop("trust", exc)
        await asyncio.sleep(config.TRUST_SCORE_INTERVAL_SECONDS)


def _run_health() -> None:
    with get_conn() as conn:
        run_health_check(conn)


def _run_address_check() -> None:
    """Is this computer still where the router sends everyone? Contacts nobody."""
    with get_conn() as conn:
        address = address_guard.check(conn)
    _announce_address(address)


async def _health_loop():
    # Sleep first so short-lived app startups (and tests) never probe the network.
    while True:
        await asyncio.sleep(max(10, config.HEALTH_CHECK_INTERVAL_SECONDS))
        try:
            await asyncio.to_thread(_run_address_check)
            _record_loop("address")
        except Exception as exc:
            logger.exception("Address check failed")
            _record_loop("address", exc)
        if not config.HEALTH_CHECK_ENABLED:  # that switch is about contacting the internet
            continue
        try:
            await asyncio.to_thread(_run_health)
            _record_loop("health")
        except Exception as exc:
            logger.exception("Internet health check failed")
            _record_loop("health", exc)


def _blocklist_refresh_sync() -> bool | None:
    """Download whatever lists are due. True = all fine, False = something failed,
    None = nothing was due. Runs in a worker thread."""
    if not config.LIST_DOWNLOADS:
        return None
    with get_conn() as conn:
        wanted = services.categories.wanted(conn)
    community, due_categories = blocklist_schedule.wanted_downloads(
        blocklists, services.categories, wanted, config.BLOCKLIST_AUTO_UPDATE,
        config.BLOCKLIST_URLS, config.BLOCKLIST_UPDATE_HOURS,
    )
    if not community and not due_categories:
        return None
    results = []
    # "updating" is the honest state while a download runs; a crash outside the
    # per-source handling (e.g. a disk write) is recorded as a failure, not lost.
    with blocklist_status.updating():
        if community:
            try:
                results += blocklists.update()
            except Exception as exc:
                with get_conn() as conn:
                    blocklist_status.record_failure(conn, list(config.BLOCKLIST_URLS), exc)
                raise
        if due_categories:
            results += services.categories.update(due_categories)
        if not results:
            return None
        with get_conn() as conn:
            # Sanitized errors plus per-source last_success_at.
            blocklist_status.record_results(conn, results)
    return all(result.status == "ok" for result in results)


async def _blocklist_loop():
    """Keep the lists fresh without ever blocking the event loop.

    First download shortly after start when a list is missing (even with auto-update
    off); refreshes only with auto-update on; failures retry with backoff (30 s up to
    1 h); a file rewritten by another process is picked up by the managers themselves.
    Blocking a kind of website whose list is missing starts its download within seconds.
    """
    failures = 0
    delay: float = blocklist_schedule.STARTUP_DELAY_SECONDS
    while True:
        if await services.list_downloads.sleep(delay):
            await asyncio.sleep(blocklist_schedule.WAKE_SETTLE_SECONDS)
        try:
            outcome = await asyncio.to_thread(_blocklist_refresh_sync)
            await asyncio.to_thread(services.categories.reload_if_changed)
            await asyncio.to_thread(blocklists.reload_if_changed)
            _record_loop("blocklist")
        except Exception as exc:
            logger.exception("Blocklist update failed")
            _record_loop("blocklist", exc)
            outcome = False
        if outcome is False:
            failures += 1
            delay = blocklist_schedule.backoff_seconds(failures)
            blocklists.next_retry_at = blocklist_schedule.iso_in(delay)
        else:
            failures = 0
            delay = blocklist_schedule.idle_check_seconds()
            blocklists.next_retry_at = None
        blocklists.next_update_at = (
            blocklist_schedule.iso_in(delay) if config.BLOCKLIST_AUTO_UPDATE else None
        )


def _refresh_kev() -> None:
    if not config.LIST_DOWNLOADS:
        return
    with get_conn() as conn:
        refresh_catalog_if_stale(conn)


async def _kev_loop():
    """Refresh CISA's catalog weekly; errors (e.g. offline) are logged, not raised."""
    await asyncio.sleep(120)  # let startup finish first
    while True:
        try:
            await asyncio.to_thread(_refresh_kev)
            _record_loop("kev")
        except Exception as exc:
            logger.exception("CISA KEV refresh failed")
            _record_loop("kev", exc)
        await asyncio.sleep(6 * 3600)


async def _digest_loop():
    while True:
        try:
            await asyncio.to_thread(_run_digest_tick)
            _record_loop("digest")
        except Exception as exc:
            logger.exception("Weekly digest check failed")
            _record_loop("digest", exc)
        await asyncio.sleep(digest_scheduler.CHECK_INTERVAL_SECONDS)


def _run_digest_tick() -> None:
    with get_conn() as conn:
        digest_scheduler.tick(conn)


async def _maintenance_loop():
    while True:
        try:
            await asyncio.to_thread(_maintenance_pass)
            _record_loop("maintenance")
        except Exception as exc:
            logger.exception("Maintenance pass failed")
            _record_loop("maintenance", exc)
        await asyncio.sleep(max(300, config.MAINTENANCE_INTERVAL_SECONDS))


def _seed_demo_household() -> None:
    """Fill a demo with the labelled sample household and skip first-run setup.

    Only with HOMERADAR_DEMO_MODE *and* HOMERADAR_DEMO_SEED: a real home must never
    find simulated devices in its list.
    """
    from backend.insights.demo_household import seed_household_activity, seed_household_allowlist

    with get_conn() as conn:
        if models.get_setting(conn, "setup_complete", "false") != "true":
            models.set_settings(conn, {"household_name": "Demo household", "setup_complete": "true"})
        seed_household_activity(conn)
    seed_household_allowlist()  # opens its own connection, so after the commit
    logger.info("Demo mode: loaded the simulated sample household")


DEMO_REFRESH_SECONDS = 60
DEMO_RESEED_AFTER = timedelta(hours=24)


def _keep_demo_current(seeded_at: datetime, now: datetime | None = None) -> datetime:
    """One pass of the demo loop; returns when the household was last filled."""
    from backend.api.protection_routes import check_domain
    from backend.insights.demo_activity import add_recent_activity

    now = now or datetime.now(timezone.utc)
    if now - seeded_at >= DEMO_RESEED_AFTER:
        _seed_demo_household()
        return now
    with get_conn() as conn:
        add_recent_activity(conn, check_domain, now)
    return seeded_at


async def _demo_loop():
    """Keep the sample household looking lived in. A device counts as protected only while
    it keeps asking for websites, so without this a demo opened an hour after it started
    would show a home that nothing protects. Once a day it is filled again from the start.
    """
    seeded_at = datetime.now(timezone.utc)
    while True:
        try:
            seeded_at = await asyncio.to_thread(_keep_demo_current, seeded_at)
            _record_loop("demo")
        except Exception as exc:
            logger.exception("Could not refresh the demo household")
            _record_loop("demo", exc)
        await asyncio.sleep(DEMO_REFRESH_SECONDS)


def _prepare_first_run_pairing() -> None:
    """Create a temporary code when nobody is paired yet.

    That is a first run, or a restored backup: backups carry no pairing token, and a
    box without a screen would otherwise have no way to let its family back in.

    A desktop or kiosk browser can bootstrap through loopback. Docker and
    headless Debian users instead read this code from the local service logs and
    enter it into the remote browser pairing screen. The code is replaced on
    each such restart and expires after thirty minutes.
    """
    with get_conn() as conn:
        setup_complete = models.get_setting(conn, "setup_complete", "false") == "true"
        if setup_complete and pairing.anyone_paired(conn):
            return
        result = pairing.issue_pairing_code(conn, ttl_seconds=1800)
    logger.warning("=" * 72)
    logger.warning(
        "HOME RADAR %sPAIRING CODE: %s", "" if setup_complete else "FIRST-RUN ", result["code"]
    )
    if setup_complete:
        logger.warning("No device is paired (this happens after a backup is restored).")
    logger.warning("Enter this code in the dashboard within 30 minutes.")
    address = dashboard_address()
    if address:
        logger.warning("Dashboard address: http://%s", address)
    logger.warning("Docker: docker logs homeradar | grep 'PAIRING CODE'")
    logger.warning("systemd: journalctl -u homeradar | grep 'PAIRING CODE'")
    logger.warning("=" * 72)


def _start_mdns_advertisement(address: str | None = None):
    """Advertise `_http._tcp` as "HomeRadar on <host>" so the phone apps can find this appliance."""
    try:
        from zeroconf import ServiceInfo, Zeroconf

        address = address or _lan_ipv4()
        if address is None:
            logger.info("mDNS advertisement skipped: no LAN address")
            return None
        hostname = socket.gethostname().split(".")[0] or "appliance"
        info = ServiceInfo(
            "_http._tcp.local.",
            f"HomeRadar on {hostname}._http._tcp.local.",
            addresses=[socket.inet_aton(address)],
            port=config.API_PORT,
            properties={"path": "/", "app": "homeradar"},
            server=f"{hostname}.local.",
        )
        zeroconf = Zeroconf()
        try:
            zeroconf.register_service(info, allow_name_change=True)
        except Exception:
            zeroconf.close()
            raise
        if not info.name.startswith(f"HomeRadar on {hostname}._http"):
            logger.warning(
                "Another device on the network already uses the name 'HomeRadar on %s'. "
                "When pairing a phone, check that it shows the address %s:%s.",
                hostname, address, config.API_PORT,
            )
        logger.info("Advertising Home Radar over mDNS at %s:%s", address, config.API_PORT)
        return zeroconf, info
    except Exception:
        logger.warning("mDNS advertisement unavailable; phone apps can still connect by IP address", exc_info=True)
        return None


def _stop_mdns_advertisement(advertisement) -> None:
    zeroconf, info = advertisement
    with contextlib.suppress(Exception):
        zeroconf.unregister_service(info)
    with contextlib.suppress(Exception):
        zeroconf.close()


class _Announcement:
    """What the phone apps are told right now, and at which address."""

    lock = threading.Lock()
    active = False
    current = None  # (zeroconf, info)
    address: str | None = None


def _begin_announcing() -> None:
    with _Announcement.lock:
        _Announcement.active = True
        _Announcement.current = _start_mdns_advertisement()
        info = _Announcement.current[1] if _Announcement.current else None
        packed = getattr(info, "addresses", None)
        _Announcement.address = socket.inet_ntoa(packed[0]) if packed else None


def _announce_address(address: str | None) -> None:
    """Announce again when the address changed, or when there was no network at start.

    The old announcement is closed first: its sockets belong to the old address.
    """
    with _Announcement.lock:
        if not _Announcement.active or address is None or address == _Announcement.address:
            return
        if _Announcement.current:
            _stop_mdns_advertisement(_Announcement.current)
        _Announcement.current = _start_mdns_advertisement(address)
        _Announcement.address = address  # also after a failure, so it isn't retried every minute


def _stop_announcing() -> None:
    with _Announcement.lock:
        _Announcement.active = False
        if _Announcement.current:
            _stop_mdns_advertisement(_Announcement.current)
        _Announcement.current = None
        _Announcement.address = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    # uvicorn's dictConfig runs after this module is imported and resets the
    # filters on its loggers, so the redaction must be (re)installed at startup.
    install_access_log_redaction()
    init_db()
    try:
        await asyncio.to_thread(_backfill_trust)  # Group F: scoring stays off the event loop
    except Exception:
        logger.exception("Trust backfill failed")
    if config.simulated_home():
        try:
            await asyncio.to_thread(_seed_demo_household)
        except Exception:
            logger.exception("Could not load the demo household")
    with get_conn() as conn:
        smtp_settings.remind_after_restore(conn)
    _prepare_first_run_pairing()
    tasks = [
        asyncio.create_task(_discovery_loop()),
        asyncio.create_task(_trust_loop()),
        asyncio.create_task(_blocklist_loop()),
        asyncio.create_task(_maintenance_loop()),
        asyncio.create_task(_kev_loop()),
        asyncio.create_task(_digest_loop()),
        asyncio.create_task(_health_loop()),
    ]
    if config.simulated_home():
        tasks.append(asyncio.create_task(_demo_loop()))
    dns_proxy: DNSProxy | None = None
    dns_thread: threading.Thread | None = None
    traffic_monitor: PassiveTrafficMonitor | None = None
    traffic_thread: threading.Thread | None = None
    if config.DNS_ENABLED:
        dns_proxy = DNSProxy(blocklists)
        dns_proxy.categories = services.categories
        services.dns_proxy = dns_proxy
        dns_thread = threading.Thread(
            target=dns_proxy.serve_forever,
            daemon=True,
            name="homeradar-dns",
        )
        dns_thread.start()
    if config.TRAFFIC_MONITOR_ENABLED and not config.simulated_home():
        traffic_monitor = PassiveTrafficMonitor()
        traffic_thread = threading.Thread(
            target=traffic_monitor.run,
            daemon=True,
            name="homeradar-traffic",
        )
        traffic_thread.start()
    announcing: asyncio.Task | None = None
    if config.MDNS_ADVERTISE and not config.simulated_home():
        # Announcing takes a second or two; the dashboard does not wait for it.
        announcing = asyncio.create_task(asyncio.to_thread(_begin_announcing))
    try:
        yield
    finally:
        if announcing:  # finished first, or stopping would miss what is still being announced
            await asyncio.gather(announcing, return_exceptions=True)
            await asyncio.to_thread(_stop_announcing)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        watch_for_stalls(False)
        await shutdown_snapshot_hub()
        if dns_proxy:
            dns_proxy.stop()
            services.dns_proxy = None
        if dns_thread:
            dns_thread.join(timeout=2)
        if traffic_monitor:
            traffic_monitor.stop()
        if traffic_thread:
            traffic_thread.join(timeout=2)


app = FastAPI(
    title="Home Radar",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Cross-origin access is disabled by default. The dashboard is served from this
# same process, and native mobile clients do not require browser CORS. Operators
# can explicitly opt in trusted origins through HOMERADAR_CORS_ORIGINS.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ALLOW_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-HomeRadar-Token", "X-HomeRadar-Local"],
)
app.add_middleware(ApplianceSecurityMiddleware)
install_hardening(app)  # Group F: body limit, error envelope, API version header


@app.middleware("http")
async def _refresh_dns_policy_after_changes(request, call_next):
    """A settings, policy, allowlist or device change takes effect on the next lookup
    instead of waiting for the DNS policy snapshot to expire."""
    response = await call_next(request)
    if request.method not in ("GET", "HEAD", "OPTIONS") and response.status_code < 400:
        proxy = services.dns_proxy
        if proxy is not None:
            proxy.invalidate_snapshot()
    return response


app.include_router(api_router)
app.include_router(insights_router)
app.include_router(websocket_router)

kiosk_dir = config.BASE_DIR / "kiosk"
if kiosk_dir.exists():
    app.mount("/kiosk", StaticFiles(directory=kiosk_dir, html=True), name="kiosk")

frontend_dist = config.BASE_DIR / "frontend" / "dist"
if not warn_if_frontend_missing(frontend_dist):
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="dashboard")


if __name__ == "__main__":
    import sys

    import uvicorn

    if "--lookup-oui" in sys.argv:
        # Packaged-build self check: print the vendor for a MAC and exit.
        from backend.discovery.oui_lookup import lookup_vendor

        print(lookup_vendor(sys.argv[sys.argv.index("--lookup-oui") + 1]) or "")
        raise SystemExit(0)

    start_parent_watchdog()
    # Pass the already-imported ASGI object. A string such as
    # ``backend.main:app`` asks Uvicorn to import this source module again, which
    # is unreliable once PyInstaller freezes this file as ``__main__``.
    # Forwarded headers are ignored unless the operator opts in (see INSTALL.md).
    uvicorn.run(
        app,
        host=config.API_HOST,
        port=config.API_PORT,
        reload=False,
        server_header=False,
        proxy_headers=config.TRUST_PROXY,
    )
