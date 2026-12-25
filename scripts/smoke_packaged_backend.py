"""Launch the frozen Home Radar backend and use it like a family's first evening would.

It must start on an empty folder, serve the dashboard and the wall display, know vendor
names and time zones without help from the computer it runs on, scan, and keep its log free
of missing modules. This script is intentionally stdlib-only so GitHub Actions can run it on every
installer platform immediately after PyInstaller finishes.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_health(port: int, process: subprocess.Popen[bytes], log_path: Path, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/health"
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Packaged backend exited with code {process.returncode}.\n"
                f"{log_path.read_text(encoding='utf-8', errors='replace')}"
            )
        try:
            with urllib.request.urlopen(url, timeout=1.5) as response:
                if 200 <= response.status < 500:
                    return
        except (urllib.error.URLError, TimeoutError) as error:
            last_error = error
        time.sleep(0.25)
    raise TimeoutError(f"Backend did not become healthy within {timeout}s: {last_error}")


def fetch(port: int, path: str, timeout: float = 10.0, token: str = "") -> tuple[int, str]:
    url = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers={"X-HomeRadar-Token": token} if token else {},
    )
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


def fetch_json(port: int, path: str, token: str = "", method: str = "GET", body: dict | None = None) -> dict:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={"Content-Type": "application/json", "X-HomeRadar-Local": "1"}
        | ({"X-HomeRadar-Token": token} if token else {}),
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"{method} {path} returned {error.code}: {error.read()[:300]!r}") from error


def check_pages(port: int, executable: Path) -> None:
    status, body = fetch(port, "/status")
    if status != 200 or "device_count" not in body:
        raise RuntimeError(f"GET /status returned {status}: {body[:200]}")
    print("API /status OK")
    for path, folder, marker in (
        ("/", "frontend/dist", 'id="root"'),
        ("/kiosk/status-display.html", "kiosk", "status-display.js"),
    ):
        if not (executable.parent / folder).is_dir():
            raise RuntimeError(f"{folder} is not packaged next to the executable")
        status, body = fetch(port, path)
        if status != 200 or marker not in body:
            raise RuntimeError(f"GET {path} returned {status}: {body[:200]}")
        print(f"{path} OK")


def scan(port: int, token: str, timeout: float = 90.0) -> None:
    """The app scans by itself as soon as it runs, and answers 409 until that is done."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            fetch_json(port, "/scan", token, "POST", {})
            return
        except RuntimeError as error:
            if "returned 409" not in str(error) or time.monotonic() > deadline:
                raise
        time.sleep(1)


def check_features(port: int) -> None:
    token = fetch_json(port, "/pair/local-token")["token"]
    fetch_json(port, "/setup", token, "POST", {"household_name": "Smoke Test"})
    zone = fetch_json(port, "/bedtime/timezone", token, "PUT", {"timezone": "America/Los_Angeles"})
    if zone.get("timezone") != "America/Los_Angeles":
        raise RuntimeError(f"The time zone was not accepted: {zone}")
    print("Time zones OK")
    scan(port, token)
    print("Scan OK")
    # Whether this computer lets the app talk to the devices around it. Any answer may be the
    # right one on a build machine; only having none is a fault.
    access = fetch_json(port, "/protection/status", token).get("lan_access", {}).get("state")
    if access not in ("ok", "held_back", "no_network", "unknown"):
        raise RuntimeError(f"The app does not say whether it may talk to the local network: {access!r}")
    print(f"Local network: {access}")
    if fetch_json(port, "/backups", token, "POST", {})["backup"]["size_bytes"] <= 0:
        raise RuntimeError("The backup is empty")
    print("Backup OK")
    categories = fetch_json(port, "/dns/categories", token)["categories"]
    if len(categories) < 5:
        raise RuntimeError(f"Only {len(categories)} website categories are known")
    print("Website categories OK")


def check_vendor_list(executable: Path, env: dict[str, str]) -> None:
    # 00:03:93 is registered to Apple; the 30-entry fallback table lacks it,
    # so this fails if the vendored IEEE list was not bundled.
    result = subprocess.run(
        [str(executable), "--lookup-oui", "00:03:93:11:22:33"],
        capture_output=True, text=True, env=env, timeout=60, check=False,
    )
    if "apple" not in result.stdout.lower():
        raise RuntimeError(f"OUI lookup failed: stdout={result.stdout!r} stderr={result.stderr[-300:]!r}")
    print("OUI lookup OK")


def feature_routes(root: Path = Path(__file__).resolve().parent.parent) -> list[str]:
    """The addresses of the feature files that can be asked for as they are: GET, nothing to
    fill in. Read from the source, because this script knows nothing but the standard library."""
    found = []
    for path in sorted((root / "backend" / "features").glob("*.py")):
        if path.stem in ("__init__", "core"):
            continue
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            targets = node.targets if isinstance(node, ast.Assign) else ()
            if any(getattr(target, "id", "") == "ROLES" for target in targets) and isinstance(node.value, ast.Dict):
                routes = [key.value for key in node.value.keys if isinstance(key, ast.Constant)]
                found += [route[4:] for route in routes if route.startswith("GET /") and "{" not in route]
    return found


def check_feature_files(port: int) -> None:
    """Feature files are found by looking into their folder, which a packaged program does not
    have: without --collect-submodules it would start, and miss every one of them."""
    token = fetch_json(port, "/pair/local-token")["token"]
    # What it exports are the tables that backend/features/core.py names.
    if not {"devices", "people", "traffic_logs"} <= fetch_json(port, "/privacy/export", token).keys():
        raise RuntimeError("The feature files are not packaged: GET /privacy/export has no tables")
    for path in feature_routes():
        status, body = fetch(port, path, token=token)
        if status in (404, 405) or status >= 500:
            raise RuntimeError(f"GET {path} of a feature file returned {status}: {body[:200]}")
    print("Feature files OK")


def check_log(log: str) -> None:
    for problem in ("ModuleNotFoundError", "ImportError", "No module named", "Traceback"):
        if problem in log:
            raise RuntimeError(f"The packaged backend logged {problem}:\n{log[-6000:]}")
    print("Log OK")


def terminate(process: subprocess.Popen[bytes]) -> None:
    """Stop the complete frozen-process tree on every supported platform."""
    if process.poll() is not None:
        return

    if os.name == "nt":
        # A PyInstaller one-file executable uses a bootloader parent and an
        # application child. Terminating only the parent can leave the child
        # holding SQLite files open, so stop the complete Windows process tree.
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=15,
        )
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        return

    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def cleanup_data_dir(path: Path, attempts: int = 20, delay: float = 0.5) -> None:
    """Best-effort removal of temporary data after all child processes stop."""
    last_error: OSError | None = None
    for _attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError as error:
            last_error = error
            time.sleep(delay)
    # A successful health check must not be converted into a product failure by
    # runner-specific antivirus/indexer file locks in the disposable temp tree.
    print(f"Warning: could not remove temporary smoke-test data: {last_error}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args()

    executable = args.executable.resolve()
    if not executable.is_file():
        raise FileNotFoundError(f"Packaged backend not found: {executable}")

    port = free_port()
    temp_dir = tempfile.mkdtemp(prefix="homeradar-smoke-")
    try:
        data_dir = Path(temp_dir)
        environment = {
            **os.environ,
            "HOMERADAR_API_HOST": "127.0.0.1",
            "HOMERADAR_API_PORT": str(port),
            "HOMERADAR_DATA_DIR": str(data_dir),
            "HOMERADAR_DB_PATH": str(data_dir / "homeradar.db"),
            "HOMERADAR_BACKUP_DIR": str(data_dir / "backups"),
            "HOMERADAR_DNS_ENABLED": "false",
            "HOMERADAR_TRAFFIC_MONITOR_ENABLED": "false",
            "HOMERADAR_BLOCKLIST_AUTO_UPDATE": "false",
            "HOMERADAR_MDNS_ADVERTISE": "false",
            "HOMERADAR_HEALTH_CHECK_ENABLED": "false",
            # Nothing here may depend on the lists being reachable from the build machine.
            "HOMERADAR_BLOCKLIST_URLS": "",
            # Ignore this computer's own time zone files, as if it were Windows.
            "PYTHONTZPATH": "",
            "PYTHONUNBUFFERED": "1",
        }
        log_path = data_dir / "smoke.log"
        with open(log_path, "wb") as log:
            started = time.monotonic()
            process = subprocess.Popen([str(executable)], stdout=log, stderr=log, env=environment)
            try:
                wait_for_health(port, process, log_path, args.timeout)
                print(f"Packaged backend is healthy after {time.monotonic() - started:.1f}s")
                check_pages(port, executable)
                check_features(port)
                check_feature_files(port)
                check_vendor_list(executable, environment)
            finally:
                terminate(process)
        check_log(log_path.read_text(encoding="utf-8", errors="replace"))
    finally:
        cleanup_data_dir(Path(temp_dir))

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"Packaged backend smoke test failed: {error}", file=sys.stderr)
        raise
