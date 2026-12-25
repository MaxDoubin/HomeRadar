#!/usr/bin/env python3
"""See Home Radar with one command, without touching a real home.

    python3 scripts/demo.py

Starts the real appliance in demo mode from this copy of the code, already filled with a
simulated household, and opens it in your browser. Everything it stores goes into a
temporary folder that is deleted when you press Ctrl+C.

* Only this computer can open it (it listens on 127.0.0.1).
* It leaves your network alone: with the sample household on, the appliance does not
  search for devices, contact your router or announce itself. It does use the internet,
  to download the public block lists and the US list of known security flaws (CISA), and
  to check that its own connection works.
* The DNS filter really runs, on a spare port of this computer that nothing else uses,
  so "Test my protection" and "Check a website" are real tests.

The first run creates .venv, installs the Python packages listed in
backend/requirements.txt and builds the dashboard, which takes a few minutes. After that
it starts in seconds. Needs Python 3.11 or newer, and Node.js 20 or newer to build the
dashboard. Only the Python standard library is used here.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 11)
MIN_NODE = 20


class DemoError(Exception):
    """Something the person can fix; shown without a traceback."""


def venv_python(root: Path = ROOT) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def has_packages(python: Path | str) -> bool:
    check = "import dnslib, fastapi, scapy, uvicorn, zeroconf"
    try:
        return subprocess.run([str(python), "-c", check], capture_output=True).returncode == 0
    except OSError:
        return False


def ensure_python(root: Path = ROOT) -> str:
    """A Python that can run the backend: this one, or .venv (created when missing)."""
    if has_packages(sys.executable):
        return sys.executable
    python = venv_python(root)
    if not has_packages(python):
        print("Installing the Python packages into .venv (first run only) ...", flush=True)
        if not python.exists():
            run([sys.executable, "-m", "venv", str(root / ".venv")], root)
        run([str(python), "-m", "pip", "install", "--quiet", "-r", "backend/requirements.txt"], root)
    return str(python)


def node_major() -> int:
    try:
        out = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout
        return int(out.strip().lstrip("v").split(".")[0])
    except (OSError, ValueError):
        return 0


def npm_for_build(root: Path = ROOT, rebuild: bool = False) -> str | None:
    """The npm that will build the dashboard, or None when it is built already.

    Asked before anything is installed, so nobody waits for the Python packages only to
    hear afterwards that Node.js is missing.
    """
    if (root / "frontend/dist/index.html").exists() and not rebuild:
        return None
    npm = shutil.which("npm")
    if npm is None or node_major() < MIN_NODE:
        raise DemoError(
            f"Building the dashboard needs Node.js {MIN_NODE} or newer (https://nodejs.org).\n"
            "Without it, use the Docker command in docs/EVALUATOR_QUICKSTART.md instead."
        )
    return npm


def build_dashboard(npm: str, root: Path = ROOT) -> None:
    print("Building the dashboard (first run only) ...", flush=True)
    run([npm, "ci", "--no-audit", "--no-fund"], root / "frontend")
    run([npm, "run", "build"], root / "frontend", quiet=True)


def run(command: list[str], cwd: Path, quiet: bool = False) -> None:
    result = subprocess.run(command, cwd=cwd, capture_output=quiet, text=True)
    if result.returncode != 0:
        if quiet:
            print(result.stdout[-2000:], result.stderr[-2000:], file=sys.stderr)
        raise DemoError(f"This step did not work: {' '.join(command)}")


def answers(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def free_port(preferred: int) -> int:
    """``preferred`` if nothing uses it (TCP and UDP), otherwise any free port."""
    for port in (preferred, 0):
        if port and answers(port):
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            try:
                if os.name == "posix":
                    # A port the last demo just closed counts as free, so a restart keeps
                    # its address. (On Windows this option would share a port in use.)
                    tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                tcp.bind(("127.0.0.1", port))
                udp.bind(("127.0.0.1", tcp.getsockname()[1]))
                return tcp.getsockname()[1]
            except OSError:
                continue
    raise DemoError("No free network port was found on this computer.")


def demo_environment(base: dict[str, str], data: Path, port: int, dns_port: int) -> dict[str, str]:
    """The appliance's settings for a demo. Settings of a real Home Radar on this
    computer (its database, email account, keys) are dropped, not reused."""
    env = {key: value for key, value in base.items() if not key.startswith("HOMERADAR_")}
    env.update({
        "HOMERADAR_DEMO_MODE": "true",
        "HOMERADAR_DEMO_SEED": "true",
        "HOMERADAR_DATA_DIR": str(data),
        "HOMERADAR_DB_PATH": str(data / "homeradar.db"),
        "HOMERADAR_API_HOST": "127.0.0.1",
        "HOMERADAR_API_PORT": str(port),
        "HOMERADAR_DNS_ENABLED": "true",
        "HOMERADAR_DNS_HOST": "127.0.0.1",
        "HOMERADAR_DNS_PORT": str(dns_port),
        "HOMERADAR_BLOCKLIST_AUTO_UPDATE": "true",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return env


def port_number(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError(f"{text!r} is not a port. Use a number from 1 to 65535.")
    return int(text)


def wait_until_up(url: str, process: subprocess.Popen, seconds: float = 60) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with opener.open(f"{url}/health", timeout=2) as reply:
                if reply.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="See Home Radar with a simulated household.")
    parser.add_argument("--port", type=port_number, default=8000, help="dashboard port (default 8000, or a free one)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    parser.add_argument("--rebuild", action="store_true", help="build the dashboard again first")
    args = parser.parse_args(argv)
    try:
        if sys.version_info < MIN_PYTHON:
            raise DemoError("Home Radar needs Python {}.{} or newer.".format(*MIN_PYTHON))
        npm = npm_for_build(rebuild=args.rebuild)
        python = ensure_python()
        if npm:
            build_dashboard(npm)
        port, dns_port = free_port(args.port), free_port(5354)
    except DemoError as problem:
        print(problem, file=sys.stderr)
        return 1

    # Closing the terminal or a service manager stops the demo as cleanly as Ctrl+C.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.default_int_handler)

    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="homeradar-demo-", ignore_cleanup_errors=True) as folder:
        data = Path(folder)
        log_path = data / "appliance.log"
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [python, "-m", "backend.main"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                env=demo_environment(dict(os.environ), data, port, dns_port),
            )
            try:
                if not wait_until_up(url, process):
                    print("The demo did not start. The end of its log:\n", file=sys.stderr)
                    print(log_path.read_text(encoding="utf-8", errors="replace")[-3000:], file=sys.stderr)
                    return 1
                print(f"\nHome Radar demo: {url}\n"
                      "The household is simulated. What to click: docs/EVALUATOR_QUICKSTART.md\n"
                      "Press Ctrl+C to stop. Everything it stored is deleted then.", flush=True)
                if not args.no_browser:
                    webbrowser.open(url)
                process.wait()
                print("The demo stopped by itself.", file=sys.stderr)
                return 1
            except KeyboardInterrupt:
                print("\nStopping the demo.")
                return 0
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
