#!/usr/bin/env python3
"""Orchestrate the test stack in a run directory.

stack.py up      RUN_DIR --seed SEED.db --blocklist BL.txt [--devices 40]
stack.py down    RUN_DIR
stack.py ctl     RUN_DIR key=value ...       (qps=, dash_clients=, ws_clients=, dash_interval=)
stack.py upstream RUN_DIR stop|start
stack.py restart-app RUN_DIR
stack.py mark    RUN_DIR "label"             (append a stage marker to stages.csv)
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import time

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PY = os.path.join(ROOT, ".venv", "bin", "python")
API, DNS, UP = 18000, 15354, 15353


def pids_path(d):
    return os.path.join(d, "pids.json")


def load_pids(d):
    try:
        return json.load(open(pids_path(d)))
    except Exception:
        return {}


def save_pids(d, p):
    json.dump(p, open(pids_path(d), "w"))


def app_env(d, bl):
    e = dict(os.environ)
    e.update(
        {
            "HOMERADAR_DNS_ENABLED": "true",
            "HOMERADAR_DNS_HOST": "127.0.0.1",
            "HOMERADAR_DNS_PORT": str(DNS),
            "HOMERADAR_DNS_UPSTREAM": "127.0.0.1",
            "HOMERADAR_DNS_UPSTREAMS": "127.0.0.1",
            "HOMERADAR_DNS_UPSTREAM_PORT": str(UP),
            "HOMERADAR_API_HOST": "127.0.0.1",
            "HOMERADAR_API_PORT": str(API),
            "HOMERADAR_DB_PATH": os.path.join(d, "data", "homeradar.db"),
            "HOMERADAR_DATA_DIR": os.path.join(d, "data"),
            "HOMERADAR_BLOCKLIST_PATH": bl,
            "HOMERADAR_MDNS_ADVERTISE": "false",
            "HOMERADAR_ARP_SCAN_INTERVAL": "86400",
            "HOMERADAR_LAN_SUBNET": "127.0.0.0/30",
            "HOMERADAR_TRUST_SCORE_INTERVAL": e.get("HOMERADAR_TRUST_SCORE_INTERVAL", "60"),
            "HOMERADAR_MAINTENANCE_INTERVAL": e.get("HOMERADAR_MAINTENANCE_INTERVAL", "300"),
            "HOMERADAR_BLOCKLIST_AUTO_UPDATE": "false",
            "HOMERADAR_TRAFFIC_MONITOR_ENABLED": "false",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return e


def spawn(cmd, log, env=None):
    return subprocess.Popen(
        cmd,
        stdout=open(log, "a"),
        stderr=subprocess.STDOUT,
        env=env,
        cwd=ROOT,
        start_new_session=True,
    ).pid


def wait_api(timeout=180):
    t = time.time()
    while time.time() - t < timeout:
        try:
            if httpx.get(f"http://127.0.0.1:{API}/status", timeout=5).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def start_app(d):
    p = load_pids(d)
    p["app"] = spawn(
        [PY, os.path.join(HERE, "run_appliance.py")],
        os.path.join(d, "app.log"),
        app_env(d, p["blocklist"]),
    )
    save_pids(d, p)
    ok = wait_api()
    print("app up" if ok else "APP FAILED TO START", p["app"], flush=True)


def kill(pid, sig=signal.SIGTERM):
    try:
        os.killpg(os.getpgid(pid), sig)
    except Exception:
        pass


def mark(d, label):
    with open(os.path.join(d, "stages.csv"), "a") as f:
        f.write(f"{round(time.time(), 1)},{label}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("run_dir")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--seed")
    ap.add_argument("--blocklist")
    ap.add_argument("--devices", type=int, default=40)
    ap.add_argument("--procs", type=int, default=2)
    a = ap.parse_args()
    d = os.path.abspath(a.run_dir)
    if a.cmd == "up":
        os.makedirs(os.path.join(d, "data"), exist_ok=True)
        shutil.copy(a.seed, os.path.join(d, "data", "homeradar.db"))
        pids = {"blocklist": os.path.abspath(a.blocklist), "devices": a.devices, "procs": a.procs}
        pids["upstream"] = spawn(
            [PY, os.path.join(HERE, "fake_upstream.py"), "--port", str(UP), "--threads", "2"],
            os.path.join(d, "upstream.log"),
        )
        save_pids(d, pids)
        json.dump(
            {"qps": 0, "dash_clients": 0, "ws_clients": 0, "dash_interval": 5},
            open(os.path.join(d, "control.json"), "w"),
        )
        start_app(d)
        pids = load_pids(d)
        pids["loadgen"] = spawn(
            [
                PY,
                os.path.join(HERE, "loadgen.py"),
                "--dns",
                f"127.0.0.1:{DNS}",
                "--api",
                f"http://127.0.0.1:{API}",
                "--control",
                os.path.join(d, "control.json"),
                "--outdir",
                os.path.join(d, "metrics"),
                "--devices",
                str(a.devices),
                "--procs",
                str(a.procs),
            ],
            os.path.join(d, "loadgen.log"),
        )
        pids["sampler"] = spawn(
            [
                PY,
                os.path.join(HERE, "sampler.py"),
                "--pid",
                str(pids["app"]),
                "--db",
                os.path.join(d, "data", "homeradar.db"),
                "--api",
                f"http://127.0.0.1:{API}",
                "--out",
                os.path.join(d, "metrics", "samples.csv"),
                "--log",
                os.path.join(d, "app.log"),
                "--extra-pids",
                f"upstream={pids['upstream']}",
            ]
            + (["--no-probe"] if os.environ.get("LOADTEST_NO_PROBE") else []),
            os.path.join(d, "sampler.log"),
        )
        save_pids(d, pids)
        mark(d, "up")
    elif a.cmd == "down":
        p = load_pids(d)
        json.dump({"stop": True}, open(os.path.join(d, "control.json"), "w"))
        time.sleep(2)
        for k in ("loadgen", "sampler", "app", "upstream"):
            if k in p:
                kill(p[k])
        time.sleep(1)
        for k in ("loadgen", "sampler", "app", "upstream"):
            if k in p:
                kill(p[k], signal.SIGKILL)
    elif a.cmd == "ctl":
        c = json.load(open(os.path.join(d, "control.json")))
        for kv in a.rest:
            k, v = kv.split("=")
            c[k] = float(v) if "." in v else int(v)
        json.dump(c, open(os.path.join(d, "control.json"), "w"))
    elif a.cmd == "upstream":
        p = load_pids(d)
        if a.rest[0] == "stop":
            kill(p["upstream"], signal.SIGKILL)
            mark(d, "upstream_stop")
        else:
            p["upstream"] = spawn(
                [PY, os.path.join(HERE, "fake_upstream.py"), "--port", str(UP), "--threads", "2"],
                os.path.join(d, "upstream.log"),
            )
            save_pids(d, p)
            mark(d, "upstream_start")
    elif a.cmd == "restart-app":
        p = load_pids(d)
        mark(d, "app_kill")
        kill(p["app"], signal.SIGKILL)
        time.sleep(1)
        start_app(d)
        mark(d, "app_up")
        # sampler follows the old pid; restart it against the new one
        p = load_pids(d)
        kill(p["sampler"])
        p["sampler"] = spawn(
            [
                PY,
                os.path.join(HERE, "sampler.py"),
                "--pid",
                str(p["app"]),
                "--db",
                os.path.join(d, "data", "homeradar.db"),
                "--api",
                f"http://127.0.0.1:{API}",
                "--out",
                os.path.join(d, "metrics", "samples.csv"),
                "--log",
                os.path.join(d, "app.log"),
                "--extra-pids",
                f"upstream={p['upstream']}",
            ]
            + (["--no-probe"] if os.environ.get("LOADTEST_NO_PROBE") else []),
            os.path.join(d, "sampler.log"),
        )
        save_pids(d, p)
    elif a.cmd == "mark":
        mark(d, a.rest[0])


main()
