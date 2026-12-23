"""scripts/setup.sh, run for real in a temporary folder.

systemd, apt, the package downloads and the service user are stand-ins; everything the
script decides, copies, moves and puts back is the real thing. ``Installation`` plays the
computer: it has an old version with a family's database, and a new release to install.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
START_SECONDS = 3  # what the script gives a start here, instead of minutes
START_LIMIT = 5  # StartLimitBurst in deploy/homeradar.service
FAMILY_DATA = "a year of history\n"

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the installer is for Debian and Ubuntu")

# A release whose database step does what the test asks of it.
FAKE_DB = """
import os, time
from pathlib import Path

def init_db():
    how, database = os.environ["CONVERT"], Path(os.environ["HOMERADAR_DB_PATH"])
    with database.open("a") as handle:
        handle.write("half ")
        handle.flush()
        if how == "breaks":
            raise SystemExit("the disk said no")
        time.sleep(float(how))
        handle.write("converted")
"""


class Installation:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.installed, self.data = root / "opt/homeradar", root / "data"
        self.units, self.env_file = root / "units", root / "etc/homeradar.env"
        self.repo, self.state, self.tools = root / "repo", root / "state", root / "tools"
        for folder in (self.data, self.units, self.state, self.tools, root / "etc"):
            folder.mkdir(parents=True)
        self.database = self.data / "homeradar.db"
        self._release()
        self._tools()

    # ---- the computer before the upgrade

    def has_old_version(self, *, running: bool = True) -> None:
        (self.installed / "backend").mkdir(parents=True)
        (self.installed / "backend/main.py").touch()
        (self.installed / "VERSION").write_text("old")
        (self.units / "homeradar.service").write_text("the old unit")
        self.env_file.write_text('HOMERADAR_API_PORT="8080"\nHOMERADAR_TIMEZONE=America/Los_Angeles\n')
        self.database.write_text(FAMILY_DATA)
        (self.data / "blocklist.txt").write_text("ads.example\n")
        if running:
            (self.state / "homeradar.service").write_text("active")
            (self.state / "homeradar-blocklists.timer").write_text("active")

    def _release(self) -> None:
        (self.repo / "backend/db").mkdir(parents=True)
        (self.repo / "scripts").mkdir()
        shutil.copytree(ROOT / "deploy", self.repo / "deploy")
        (self.repo / "VERSION").write_text("new")
        for name in ("backend/main.py", "backend/__init__.py", "backend/requirements.txt"):
            (self.repo / name).touch()
        (self.repo / "backend/db/__init__.py").write_text(FAKE_DB)
        dashboard = self.repo / "scripts/build_dashboard.sh"
        dashboard.write_text("#!/bin/bash\nexit 0\n")
        dashboard.chmod(0o755)
        script = (ROOT / "scripts/setup.sh").read_text(encoding="utf-8")
        for before, after in {
            "install_root=/opt/homeradar\n": f"install_root={self.installed}\n",
            "config_root=/etc/homeradar\n": f"config_root={self.root}/etc\n",
            "data_root=/var/lib/homeradar\n": f"data_root={self.data}\n",
            "unit_root=/etc/systemd/system\n": f"unit_root={self.units}\n",
            "/run/lock/": f"{self.root}/",
            "health_timeout=300\n": f"health_timeout={START_SECONDS}\n",
            'if [[ "${EUID}" -ne 0 ]]; then': "if false; then",
        }.items():
            assert script.count(before) == 1, before
            script = script.replace(before, after)
        (self.repo / "scripts/setup.sh").write_text(script)

    def _tools(self) -> None:
        def tool(name: str, body: str) -> None:
            path = self.tools / name
            path.write_text(f"#!/bin/bash\n{body}\n")
            path.chmod(0o755)

        for name in ("apt-get", "getent", "id", "useradd", "groupadd", "chown", "journalctl"):
            tool(name, "exit 0")
        tool("hostname", "echo 192.168.1.5")
        tool("runuser", 'while [[ $1 != -- ]]; do shift; done; shift; exec "$@"')
        tool("rsync", 'cp -a "${@: -2:1}." "${@: -1}"')
        tool("df", 'printf "Avail\\n%s\\n" "${FREE_MB}"')
        # Without the owner options, which need root; can be made to run out of space.
        tool("install", f"""
            if [[ -n "${{COPY_FAILS}}" && "${{@: -1}}" == *pre-upgrade* ]]; then
              echo half > "${{@: -1}}"; echo "No space left on device" >&2; exit 1
            fi
            words=(); while (($#)); do case $1 in -o | -g) shift 2 ;; *) words+=("$1"); shift ;; esac; done
            exec {shutil.which("install")} "${{words[@]}}" """)
        # A virtual environment in which pip and compileall do nothing.
        tool("python3", f"""
            if [[ $2 != venv ]]; then exec {sys.executable} "$@"; fi
            mkdir -p "$3/bin"
            printf '#!/bin/bash\\n[[ $1 == -m ]] || exec {sys.executable} "$@"\\n' > "$3/bin/python"
            chmod +x "$3/bin/python" """)
        # A unit's file in the state folder holds its state. As in systemd, the program itself is
        # started at most START_LIMIT times (the test is over long before those are forgotten),
        # and its count of restarts outlives a stop: only reset-failed clears the two.
        tool("systemctl", f"""
            echo "$*" >> {self.root}/calls
            cd {self.state}; touch starts
            crashes() {{ [[ -n "$CRASHES" && $(cat {self.installed}/VERSION) == new ]]; }}
            start_program() {{
              if (($(wc -l < starts) >= {START_LIMIT})); then echo failed > homeradar.service; return 1; fi
              date +%s >> starts
              if crashes; then echo activating; else echo active; fi > homeradar.service
            }}
            action=$1; shift
            for unit in "$@"; do
              case $unit in -*) continue ;; esac
              case $action in
                show)  # each look finds a crashing program restarted once more
                  if crashes && start_program; then echo >> restarts; fi
                  cat restarts 2>/dev/null | wc -l; exit ;;
                is-active)
                  state=$(cat $unit 2>/dev/null || echo inactive)
                  [[ $1 == --quiet ]] || echo $state
                  [[ $state == active ]]; exit ;;
                stop) rm -f $unit ;;
                reset-failed)
                  if [[ ! -s starts ]]; then echo "Unit $unit not loaded." >&2; exit 1; fi
                  : > starts; rm -f restarts ;;
                start | restart)
                  if [[ $unit != homeradar.service ]]; then echo active > $unit
                  elif ! start_program; then echo "Job for $unit failed." >&2; exit 1; fi ;;
              esac
            done
            exit 0""")
        # The old version answers after a while. The new one needs a finished database, unless broken.
        tool("curl", f"""
            [[ "${{@: -1}}" == http://127.0.0.1:${{PORT}}/health && $(cat {self.state}/homeradar.service) == active ]] || exit 7
            if [[ $(cat {self.installed}/VERSION) == new ]]; then
              [[ -z "${{BROKEN}}" ]] || exit 22
              if [[ -e {self.database} ]]; then grep -q converted {self.database} || exit 22; fi
            elif (($(date +%s) < $(tail -n 1 {self.state}/starts) + OLD_NEEDS)); then exit 7
            fi
            echo '{{"dns": {{"enabled": true, "listening": true}}}}' """)

    # ---- running the installer

    def start(self, **scenario: str) -> subprocess.Popen[str]:
        env = {
            **os.environ, "PATH": f"{self.tools}:{os.environ['PATH']}", "TMPDIR": str(self.root),
            "PORT": "8080", "FREE_MB": "50000", "CONVERT": "0", "COPY_FAILS": "", "BROKEN": "", "CRASHES": "", "OLD_NEEDS": "0", **scenario,
        }
        return subprocess.Popen(
            ["bash", str(self.repo / "scripts/setup.sh")], env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    def upgrade(self, **scenario: str) -> tuple[int, str]:
        process = self.start(**scenario)
        output, _ = process.communicate(timeout=90)
        return process.returncode, output

    def active(self, unit: str = "homeradar.service") -> bool:
        return (self.state / unit).exists() and (self.state / unit).read_text().strip() == "active"

    def takes_time_for_slow_disks(self) -> None:
        script = self.repo / "scripts/setup.sh"
        script.write_text(script.read_text().replace(f"health_timeout={START_SECONDS}\n", "health_timeout=300\n"))

    def version(self) -> str:
        return (self.installed / "VERSION").read_text()

    def copies(self) -> list[Path]:
        return sorted((self.data / "backups").glob("pre-upgrade-*"))

    def calls(self) -> list[str]:
        return (self.root / "calls").read_text().splitlines()

    def assert_as_before(self) -> None:
        """The old version runs again, with its data, and nothing was left lying around."""
        assert self.version() == "old"
        assert self.database.read_text() == FAMILY_DATA
        assert self.active() and self.active("homeradar-blocklists.timer")
        assert (self.units / "homeradar.service").read_text() == "the old unit"
        assert self.copies() == []
        assert not self.installed.with_name("homeradar.new").exists()
        assert not self.installed.with_name("homeradar.old").exists()


@pytest.fixture
def computer(tmp_path):
    return Installation(tmp_path)


def test_a_new_installation(computer):
    code, output = computer.upgrade(PORT="8000")
    assert code == 0, output
    assert computer.version() == "new" and computer.active() and computer.active("homeradar-blocklists.timer")
    assert "HOMERADAR_API_PORT=8000" in computer.env_file.read_text()
    assert "Home Radar is running at http://192.168.1.5:8000" in output
    assert "start homeradar-blocklists.service" in computer.calls()  # lists before the first start
    assert not computer.database.exists()  # the program makes it, not the installer


def test_an_upgrade_keeps_settings_and_a_copy_of_the_data(computer):
    computer.has_old_version()
    code, output = computer.upgrade()
    assert code == 0, output
    assert computer.version() == "new" and computer.active() and computer.active("homeradar-blocklists.timer")
    assert computer.database.read_text() == FAMILY_DATA + "half converted"
    [copy] = computer.copies()
    assert copy.read_text() == FAMILY_DATA and copy.stat().st_mode & 0o777 == 0o600
    settings = computer.env_file.read_text()
    assert "America/Los_Angeles" in settings and settings.count("HOMERADAR_API_PORT=") == 1
    assert "Home Radar is running at http://192.168.1.5:8080" in output
    assert not computer.installed.with_name("homeradar.old").exists()


def test_only_the_newest_three_copies_are_kept(computer):
    computer.has_old_version()
    (computer.data / "backups").mkdir()
    for year in (2021, 2022, 2023, 2024):
        for suffix in ("", "-wal"):
            (computer.data / f"backups/pre-upgrade-{year}0101-000000.db{suffix}").touch()
    assert computer.upgrade()[0] == 0
    names = [path.name for path in computer.copies()]
    assert [name for name in names if "0101-" in name and not name.endswith("-wal")] == [
        "pre-upgrade-20230101-000000.db", "pre-upgrade-20240101-000000.db"]
    assert len(names) == 5  # two old ones with their side files, and today's


def test_a_large_database_may_take_longer_than_a_start_may(computer):
    """The new indexes on a month of lookups take minutes on an old disk."""
    computer.has_old_version()
    code, output = computer.upgrade(CONVERT=str(START_SECONDS + 1))
    assert code == 0, output
    assert computer.version() == "new" and computer.database.read_text().endswith("converted")
    assert "A long history can take several minutes" in output


@pytest.mark.parametrize("scenario, reason", [
    ({"BROKEN": "1"}, "This version of Home Radar does not start"),
    ({"CONVERT": "breaks"}, "the disk said no"),
    ({"COPY_FAILS": "1"}, "No space left on device"),
])
def test_a_failed_upgrade_changes_nothing(computer, scenario, reason):
    computer.has_old_version()
    code, output = computer.upgrade(**scenario)
    assert code != 0
    assert reason in output
    assert "The previous version is running again, with your data unchanged." in output
    computer.assert_as_before()


def test_a_release_that_keeps_crashing_is_given_up_early(computer):
    """The home has no filtered DNS meanwhile, so do not wait out the time for slow disks."""
    computer.has_old_version()
    computer.takes_time_for_slow_disks()
    code, output = computer.upgrade(CRASHES="1")  # upgrade() itself waits 90 seconds at most
    assert code != 0 and "does not start" in output
    computer.assert_as_before()


def test_the_crashes_of_a_release_do_not_count_against_another_version(computer):
    """systemd refuses a start after too many, whichever version crashed: the previous one must
    come back on an old computer, on a second try at once too, and a corrected release must start."""
    assert f"StartLimitBurst={START_LIMIT}\n" in (ROOT / "deploy/homeradar.service").read_text(encoding="utf-8")
    computer.has_old_version()
    computer.takes_time_for_slow_disks()
    for _ in range(2):
        code, output = computer.upgrade(CRASHES="1", OLD_NEEDS="2")
        assert code != 0
        assert "The previous version is running again, with your data unchanged." in output
        assert "did not start either" not in output
        computer.assert_as_before()
    (computer.state / "starts").write_text("1\n" * START_LIMIT)  # tried by hand meanwhile
    code, output = computer.upgrade()
    assert code == 0, output
    assert computer.version() == "new" and computer.active()


@pytest.mark.parametrize("state", ["activating", "failed"])
def test_a_home_radar_that_was_down_but_not_switched_off_is_started_again(computer, state):
    """Between two restarts, or given up by systemd: not running, but nobody stopped it."""
    computer.has_old_version()
    (computer.state / "homeradar.service").write_text(state)
    code, output = computer.upgrade(BROKEN="1")
    assert code != 0
    # Stopped first, or its next restart comes in the middle of the database upgrade.
    assert computer.calls().index("stop homeradar.service") < computer.calls().index("daemon-reload")
    assert "The previous version is running again, with your data unchanged." in output
    computer.assert_as_before()


def test_a_failed_upgrade_does_not_start_what_was_stopped(computer):
    computer.has_old_version(running=False)
    code, output = computer.upgrade(CRASHES="1", BROKEN="1")
    assert code != 0 and "It was not\nrunning before, so it was not started." in output
    assert computer.version() == "old" and computer.database.read_text() == FAMILY_DATA
    assert (computer.state / "starts").read_text() == ""  # systemd lets the owner start it
    assert not computer.active() and not computer.active("homeradar-blocklists.timer")


def test_too_little_space_is_noticed_before_anything_stops(computer):
    computer.has_old_version()
    code, output = computer.upgrade(FREE_MB="40")
    assert code != 0
    assert "not enough free disk space" in output and "there are 40 MB" in output
    assert not [call for call in computer.calls() if call.startswith("stop")]
    computer.assert_as_before()


def test_stopping_the_installer_half_way_puts_everything_back(computer):
    computer.has_old_version()
    process = computer.start(CONVERT="60")
    deadline = time.monotonic() + 60
    while "half" not in computer.database.read_text():
        assert process.poll() is None and time.monotonic() < deadline
        time.sleep(0.05)
    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=60)
    assert process.returncode == 130, output
    computer.assert_as_before()
