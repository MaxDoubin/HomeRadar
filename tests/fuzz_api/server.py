"""Start an isolated Home Radar instance on 127.0.0.1 for fuzzing/attack scripts."""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Instance:
    def __init__(self, demo: bool = False, extra_env: dict | None = None):
        self.demo = demo
        self.tmp = tempfile.mkdtemp(prefix="hrfuzz-")
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log_path = Path(self.tmp) / "server.log"
        env = dict(os.environ)
        env.update(
            HOMERADAR_DATA_DIR=self.tmp,
            HOMERADAR_DB_PATH=str(Path(self.tmp) / "homeradar.db"),
            HOMERADAR_API_HOST="127.0.0.1",
            HOMERADAR_API_PORT=str(self.port),
            HOMERADAR_MDNS_ADVERTISE="false",
            HOMERADAR_ARP_SCAN_INTERVAL="86400",
            HOMERADAR_DEMO_MODE="true" if demo else "false",
            HOMERADAR_BLOCKLIST_AUTO_UPDATE="false",
            HOMERADAR_BLOCKLIST_URLS="",
            HOMERADAR_CISA_KEV_URL="http://127.0.0.1:9/none",
            HOMERADAR_BACKUP_DIR=str(Path(self.tmp) / "backups"),
            PYTHONPATH=str(REPO),
        )
        env.update(extra_env or {})
        self.log = open(self.log_path, "w")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "backend.main"], cwd=REPO, env=env,
            stdout=self.log, stderr=subprocess.STDOUT,
        )
        for _ in range(100):
            try:
                if httpx.get(self.base + "/health", timeout=1).status_code < 500:
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start:\n" + self.log_path.read_text())

    # -- helpers -----------------------------------------------------
    def local_token(self) -> str:
        return httpx.get(self.base + "/pair/local-token").json()["token"]

    def paired_token(self) -> str:
        """Obtain a token through the real code-based pairing flow."""
        tok = self.local_token()
        code = httpx.post(self.base + "/pair/start", headers={"X-HomeRadar-Token": tok}).json()["code"]
        return httpx.post(self.base + "/pair/claim", json={"code": code}).json()["token"]

    def log_text(self) -> str:
        self.log.flush()
        return self.log_path.read_text()

    def tracebacks(self) -> list[str]:
        return re.findall(r"Traceback \(most recent call last\):.*?(?=\n\S|\Z)", self.log_text(), re.S)

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except Exception:
            self.proc.kill()
        self.log.close()


@contextmanager
def instance(**kw):
    inst = Instance(**kw)
    try:
        yield inst
    finally:
        inst.stop()
