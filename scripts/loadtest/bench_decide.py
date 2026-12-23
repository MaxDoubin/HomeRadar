"""Is answering a lookup still as fast as before? Old and new code, alternating in one run.

    python scripts/loadtest/bench_decide.py --against <commit>      # exit 1 when over --limit

The code of ``--against`` is unpacked into a temporary folder. Two child processes, one per
version, build the same made-up household (devices, bedtimes, rules, a block list) and are
then asked in turn, old new new old, for the same lookups. Processor time of the answering
thread is what counts, so a busy computer changes the result little. Three things are timed:

* ``answer``    a whole lookup that is answered from memory: parse, rules, reply
* ``decision``  only putting the context together and ``decide()``
* ``search``    a lookup for a search engine or YouTube (safe search has to be looked at)

and the load of one snapshot, which happens at most every two seconds, is shown beside them.
Nothing outside this computer is contacted.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEVICES = 20
LISTED = 60_000
MEASURES = ("answer", "decision", "search")
SEARCH = ("www.google.com", "www.youtube.com", "duckduckgo.com", "www.bing.com")


# --------------------------------------------------------------- one version of the program

class _Nowhere:
    """Stands in for the queue of the log writer: this measures answers, not the disk."""

    unfinished_tasks = 0

    def put_nowait(self, _item) -> None:
        pass

    def empty(self) -> bool:
        return True


def _household(conn, models) -> None:
    for number in range(1, DEVICES + 1):
        device_id = models.upsert_device(
            conn, mac=f"A8:BB:CC:DD:EE:{number:02X}", ip=f"192.168.1.{number + 10}", hostname=f"device-{number}",
            vendor="Example", device_type="phone",
        )
        models.set_device_authorization(conn, device_id, 1)
        policy: dict = {}
        if number % 4 == 1:
            policy = {"block_start": "21:00", "block_end": "07:00"}
        elif number % 4 == 2:
            policy = {"blocked_domains": ["example.net", "games.example"], "allowed_domains": ["school.example"]}
        elif number % 8 == 3:
            policy = {"internet_enabled": False}
        if policy:
            models.set_device_policy(conn, device_id, **policy)
    models.set_settings(conn, {"household_timezone": "America/Los_Angeles",
                               "custom_dns_records": json.dumps({"printer.test": "192.168.1.9"})})
    for number in range(8):
        conn.execute(
            "INSERT INTO dns_allowlist (domain, scope, device_id, expires_at, threat_confirmed, note, created_at)"
            " VALUES (?, 'household', NULL, NULL, 0, NULL, '2026-01-01T00:00:00+00:00')", (f"allowed{number}.example",),
        )


def _child(tree: Path) -> None:
    sys.path.insert(0, str(tree))
    from dnslib import A, DNSRecord, RR

    from backend.db import get_conn, init_db, models
    from backend.dns import proxy as proxy_module
    from backend.dns.blocklists import BlocklistManager
    from backend.dns.category_lists import CategoryManager

    init_db()
    with get_conn() as conn:
        _household(conn, models)
    lists = BlocklistManager()
    lists.replace({f"ads{number}.example.org" for number in range(LISTED)})
    proxy = proxy_module.DNSProxy(lists, categories=CategoryManager())
    proxy._log_queue = _Nowhere()  # type: ignore[assignment]
    proxy._start_writer = lambda: None  # type: ignore[method-assign]
    proxy._log_limiter = proxy_module._RateLimiter(0, 1)

    def lookup(name: str) -> bytes:
        return DNSRecord.question(name, "A").pack()

    open_names = [f"www.site{number}.example" for number in range(40)]
    for name in (*open_names, *SEARCH):
        reply = DNSRecord.parse(lookup(name)).reply()
        reply.add_answer(RR(name, ttl=3000, rdata=A("192.0.2.1")))
        key = proxy_module.request_cache_key(DNSRecord.parse(lookup(name)))
        proxy.cache.put(key, reply.pack())
    names = [*open_names, *(f"ads{number * 7}.example.org" for number in range(12)),
             "printer.test", "www.example.net", "allowed3.example", "mask.icloud.com"]
    addresses = [f"192.168.1.{number + 10}" for number in range(1, DEVICES + 1)]
    questions = [(lookup(name), addresses[place % DEVICES]) for place, name in enumerate(names * 5)]
    searches = [(lookup(name), addresses[place % DEVICES]) for place, name in enumerate(SEARCH * 5)]
    sources = proxy.block_sources()
    snapshot = proxy._get_snapshot()
    snapshot.expires = float("inf")
    asked = [(snapshot.devices_by_ip[addresses[place % DEVICES]], name) for place, name in enumerate(names * 5)]

    def answer() -> int:
        for payload, address in questions:
            proxy._prepare(payload, address)
        return len(questions)

    def decision() -> int:
        for device, name in asked:
            proxy_module.decide(proxy_module.lookup_context(snapshot, device, name, "A", sources))
        return len(asked)

    def search() -> int:
        for payload, address in searches:
            proxy._prepare(payload, address)
        return len(searches)

    def load() -> int:
        with get_conn() as conn:
            proxy_module.read_snapshot(conn)
        return 1

    work = {"answer": answer, "decision": decision, "search": search, "snapshot": load}
    for run in work.values():
        for _ in range(3):
            run()
    gc.collect()
    gc.disable()
    print("ready", flush=True)
    for line in sys.stdin:
        name, rounds = line.split()
        done = 0
        start = time.thread_time()
        for _ in range(int(rounds)):
            done += work[name]()
        print(1e6 * (time.thread_time() - start) / done, flush=True)
        gc.collect()


# ------------------------------------------------------------------------- asking them in turn

class Version:
    def __init__(self, name: str, tree: Path, folder: Path):
        self.name = name
        data = folder / f"data-{name}"
        data.mkdir()
        self.process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--child", str(tree)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=folder,
            env={**os.environ, "HOMERADAR_DATA_DIR": str(data), "HOMERADAR_DB_PATH": str(data / "homeradar.db"),
                 "HOMERADAR_LIST_DOWNLOADS": "false", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert self.process.stdin and self.process.stdout
        self.ask, self.reply = self.process.stdin, self.process.stdout
        while (line := self.reply.readline()) and line.strip() != "ready":
            pass
        if not line:
            raise SystemExit(f"The {name} version did not start")

    def time(self, measure: str, rounds: int) -> float:
        self.ask.write(f"{measure} {rounds}\n")
        self.ask.flush()
        return float(self.reply.readline())

    def stop(self) -> None:
        self.ask.close()
        self.process.wait(timeout=30)


def unpack(commit: str, folder: Path) -> Path:
    """The program as it was at ``commit``, from this repository."""
    tree, packed = folder / "old", folder / "old.tar"
    with packed.open("wb") as out:
        subprocess.run(["git", "-C", str(ROOT), "archive", commit, "backend"], stdout=out, check=True)
    with tarfile.open(packed) as archive:
        archive.extractall(tree, filter="data")
    return tree


def compare(old: Version, new: Version, rounds: int) -> dict[str, dict[str, float]]:
    result = {}
    for measure, work in (("answer", 1), ("decision", 2), ("search", 8), ("snapshot", 4)):
        times: dict[str, list[float]] = {"old": [], "new": []}
        ratios = []
        for _ in range(rounds if measure in MEASURES else max(4, rounds // 5)):
            first, second, third, fourth = (version.time(measure, work) for version in (old, new, new, old))
            times["old"] += [first, fourth]
            times["new"] += [second, third]
            ratios.append((second + third) / (first + fourth))
        result[measure] = {
            "old_us": round(statistics.median(times["old"]), 2), "new_us": round(statistics.median(times["new"]), 2),
            "change_percent": round(100 * (statistics.median(ratios) - 1), 2),
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--against", default="HEAD", help="the commit to compare the working tree with")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--limit", type=float, default=3.0, help="percent a lookup may become slower")
    parser.add_argument("--json", type=Path, help="write the numbers here too")
    parser.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        _child(args.child)
        return 0
    folder = Path(tempfile.mkdtemp(prefix="homeradar-bench-"))
    versions: list[Version] = []
    try:
        versions = [Version("old", unpack(args.against, folder), folder), Version("new", ROOT, folder)]
        result = compare(*versions, args.rounds)
    finally:
        for version in versions:
            version.stop()
        shutil.rmtree(folder, ignore_errors=True)
    for measure, numbers in result.items():
        print(f"{measure:9} old {numbers['old_us']:9.2f} us   new {numbers['new_us']:9.2f} us   {numbers['change_percent']:+.2f} %")
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    slower = [name for name in MEASURES if result[name]["change_percent"] > args.limit]
    if slower:
        print(f"Slower than the {args.limit} % this may cost: {', '.join(slower)}")
    return 1 if slower else 0


if __name__ == "__main__":
    raise SystemExit(main())
