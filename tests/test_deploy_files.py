"""The install files (Docker, Compose, systemd, setup.sh, ISO) must agree with the code."""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NAME = r"HOMERADAR_[A-Z0-9_]+"

# Fixed inside the container: where things live there, and listening on its network.
CONTAINER_ONLY = {
    "HOMERADAR_API_HOST", "HOMERADAR_BACKUP_DIR", "HOMERADAR_BLOCKLIST_PATH",
    "HOMERADAR_DATA_DIR", "HOMERADAR_DB_PATH",
}
# Set by a wrapper for the program it starts, not by an owner.
INTERNAL = {"HOMERADAR_PARENT_PID"}


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _documented() -> set[str]:
    return set(re.findall(rf"^\| `({NAME})`", _text("docs/CONFIGURATION.md"), re.MULTILINE))


@pytest.mark.parametrize("path", [
    ".env.example", "deploy/homeradar.env.example", "deploy/homeradar.service", "deploy/homeradar-blocklists.service",
    "docker/Dockerfile", "docker/docker-compose.yml", "docker/entrypoint.sh", "render.yaml", "scripts/setup.sh",
    "kiosk/homeradar-kiosk.sh", "desktop/main.js",
])
def test_every_setting_an_install_file_uses_exists(path):
    assert set(re.findall(NAME, _text(path))) - _documented() - INTERNAL == set()


def test_compose_passes_every_setting_on():
    """A documented setting put into .env must not be ignored without a word."""
    passed = set(re.findall(rf"^      ({NAME}):", _text("docker/docker-compose.yml"), re.MULTILINE))
    assert passed == _documented() - CONTAINER_ONLY


def test_the_env_example_for_docker_is_understood_by_compose():
    offered = set(re.findall(rf"^({NAME})=", _text(".env.example"), re.MULTILINE))
    assert offered and offered <= set(re.findall(NAME, _text("docker/docker-compose.yml")))


def test_every_way_to_start_reads_the_same_settings():
    """backend.main reads host, port and the proxy setting; `uvicorn backend.main:app` ignores them."""
    for path in ("deploy/homeradar.service", "docker/Dockerfile"):
        assert "-m backend.main" in _text(path)
        assert "uvicorn" not in _text(path)


def test_the_image_contains_the_restore_command():
    ignored = _text(".dockerignore").splitlines()
    assert "scripts" not in ignored
    assert ignored.index("scripts/*") < ignored.index("!scripts/restore_backup.py")
    assert "scripts/restore_backup.py" in _text("docker/Dockerfile")


def test_the_guides_start_home_radar_again_after_it_kept_crashing():
    """Often the reason to restore or go back: systemd then refuses a plain start for minutes."""
    blocks = re.findall(r"^ *```bash\n(.*?)^ *```", _text("docs/INSTALL.md"), re.MULTILINE | re.DOTALL)
    stopping = [[line.strip() for line in block.splitlines()] for block in blocks if "systemctl stop homeradar" in block]
    assert len(stopping) == 2  # restoring a backup, and going back to 1.x
    for commands in stopping:
        stopped = commands.index("sudo systemctl stop homeradar")
        forgiven = commands.index("sudo systemctl reset-failed homeradar")
        started = [n for n, line in enumerate(commands) if line in ("sudo systemctl start homeradar", "sudo ./scripts/setup.sh")]
        assert stopped < forgiven < started[-1], commands


def test_setup_and_iso_build_the_dashboard_the_same_way():
    assert "scripts/build_dashboard.sh" in _text("scripts/setup.sh")
    assert "scripts/build_dashboard.sh" in _text("iso/config/hooks/normal/0100-homeradar.hook.chroot")
    assert not re.search(r"^(nodejs|npm)$", _text("iso/config/package-lists/homeradar.list.chroot"), re.MULTILINE)


def test_setup_never_changes_the_data_folder_as_root():
    """The service owns that folder: as root, a link planted there could overwrite any file."""
    changing = re.compile(r"^(?:rm|cp|mv|install|mkdir|chown|chmod|find|touch|rsync)\b")
    code = _text("scripts/setup.sh").replace("\\\n", " ")
    as_root = [
        line.strip() for line in code.splitlines()
        if changing.match(line.strip()) and re.search(r"\$\{(?:data_root\}/|backup_dir|db_copy|copy)", line)
    ]
    assert as_root == []
    assert code.count("as_service ") >= 5


def test_scripts_people_run_are_executable():
    tracked = subprocess.run(
        ["git", "ls-files", "-s"], cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    modes = {line.split("\t")[1]: line.split()[0] for line in tracked}
    for path in ("scripts/setup.sh", "scripts/build_dashboard.sh", "desktop/build.sh", "iso/build-iso.sh",
                 "iso/config/hooks/normal/0100-homeradar.hook.chroot", "docker/entrypoint.sh",
                 "kiosk/homeradar-kiosk.sh"):
        assert modes[path] == "100755", path


# ------------------------------------------------------------------ build_dashboard.sh


@pytest.fixture
def dashboard_build(tmp_path):
    """Runs the script with stand-ins for node, npm, curl and uname; returns (result, calls)."""
    root = tmp_path / "root"
    (root / "frontend").mkdir(parents=True)
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls"

    def tool(name: str, body: str) -> None:
        path = tools / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def run(*, node: str | None, machine: str = "x86_64"):
        major, minor = (node or "0.0").split(".")
        tool("node", f"m={major}; n={minor}; "
             "(( (m == 20 && n >= 19) || (m == 22 && n >= 12) || m > 22 ))")
        tool("npm", f'echo "npm $*" >> {calls}; '
             f'[[ "$*" == *"run build"* ]] && mkdir -p {root}/frontend/dist && touch {root}/frontend/dist/index.html; true')
        tool("curl", f'echo "curl ${{@: -1}}" >> {calls}; while [[ $1 != --output ]]; do shift; done; echo fake > "$2"')
        tool("uname", f"echo {machine}")
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "build_dashboard.sh"), str(root)],
            env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)},
            capture_output=True, text=True, timeout=60, check=False,
        )
        return result, calls.read_text().splitlines() if calls.exists() else []

    return run


def test_a_recent_node_is_used_without_downloading(dashboard_build):
    result, calls = dashboard_build(node="22.12")
    assert result.returncode == 0, result.stderr
    assert [call.split()[0] for call in calls] == ["npm", "npm"]


def test_an_altered_node_download_is_never_run(dashboard_build):
    result, calls = dashboard_build(node="18.20")
    assert result.returncode != 0
    assert "does not match its checksum" in result.stderr
    assert len(calls) == 1 and calls[0].startswith("curl https://nodejs.org/dist/v22.")


def test_an_unusual_computer_gets_an_explanation(dashboard_build):
    result, calls = dashboard_build(node="18.20", machine="riscv64")
    assert result.returncode != 0 and calls == []
    assert "Install Node.js 20.19 or newer yourself" in result.stderr


def test_a_blocklist_download_that_got_nothing_is_reported(tmp_path):
    """setup.sh and the systemd timer rely on the exit status."""
    env = {
        **os.environ, "HOMERADAR_DATA_DIR": str(tmp_path), "HOMERADAR_DB_PATH": str(tmp_path / "homeradar.db"),
        "HOMERADAR_BLOCKLIST_URLS": "http://127.0.0.1:9/list.txt",
        # The threat category is always wanted; keep this test off the internet.
        "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", "NO_PROXY": "", "no_proxy": "",
    }
    env.pop("PYTHONPATH", None)  # systemd sets none either
    command = [sys.executable, "scripts/update_blocklists.py"]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 1 and "Is this computer online?" in result.stderr
    (tmp_path / "blocklist.txt").write_text("ads.example.com\n")
    assert subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=120, check=False).returncode == 0
