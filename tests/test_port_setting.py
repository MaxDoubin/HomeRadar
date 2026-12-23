"""One port, everywhere: the server listens on it, the phone apps are told it, links use it."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import backend.main as main
from backend import mdns_advert

ROOT = Path(__file__).resolve().parent.parent
PRINT_PORTS = (
    "import json; from backend import config;"
    "print(json.dumps([config.API_PORT, config.PUBLIC_BASE_URL]))"
)


def _config(**env) -> list:
    clean = {key: value for key, value in os.environ.items() if not key.startswith("HOMERADAR_") and key != "PORT"}
    out = subprocess.run([sys.executable, "-c", PRINT_PORTS], cwd=ROOT, env={**clean, **env},
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _container_command(tmp_path, **env) -> tuple[str, list[str]]:
    """Run the image's CMD with a python3 that only writes down what it was started with."""
    command = json.loads(re.search(r"^CMD (\[.*\])$", (ROOT / "docker/Dockerfile").read_text(), re.M).group(1))
    fake = tmp_path / "python3"
    fake.write_text('#!/bin/sh\necho "$HOMERADAR_API_PORT"\nfor word in "$@"; do echo "$word"; done\n')
    fake.chmod(0o755)
    out = subprocess.run(command, env={"PATH": f"{tmp_path}:/usr/bin:/bin", **env}, capture_output=True, text=True, check=True)
    port, *words = out.stdout.splitlines()
    return port, words


@pytest.mark.skipif(os.name == "nt", reason="runs the Linux container's start command")
@pytest.mark.parametrize("env, expected", [
    ({}, "8000"),
    ({"PORT": "10000"}, "10000"),  # a hosting service chooses the port
    ({"PORT": "8000", "HOMERADAR_API_PORT": "8080"}, "8080"),  # Compose, or docker run -e
])
def test_the_container_listens_on_the_port_the_app_believes_in(tmp_path, env, expected):
    told, words = _container_command(tmp_path, **env)
    assert told == expected
    if "--port" in words:  # started through uvicorn, which has its own idea of the port
        assert words[words.index("--port") + 1] == expected
    assert _config(HOMERADAR_API_PORT=told) == [int(expected), f"http://homeradar.local:{expected}"]


def test_the_phone_apps_are_told_the_port_the_server_listens_on(monkeypatch):
    announced = []

    class Zeroconf:
        def register_service(self, info, allow_name_change):
            announced.append(info.port)

    monkeypatch.setattr("zeroconf.Zeroconf", Zeroconf)
    monkeypatch.setattr(mdns_advert, "_lan_ipv4", lambda: "192.168.1.5")
    monkeypatch.setattr(main.config, "API_PORT", 8080)
    mdns_advert._start_mdns_advertisement()
    assert announced == [8080]


def test_an_address_the_family_chose_wins_over_the_port():
    assert _config(HOMERADAR_API_PORT="8080", HOMERADAR_PUBLIC_URL="http://radar.home")[1] == "http://radar.home"
    assert _config(HOMERADAR_API_PORT="8080", HOMERADAR_PUBLIC_URL="")[1] == "http://homeradar.local:8080"


def test_compose_passes_the_port_and_the_address_on():
    compose = (ROOT / "docker/docker-compose.yml").read_text(encoding="utf-8")
    for name in ("HOMERADAR_API_PORT", "HOMERADAR_PUBLIC_URL"):
        assert len(re.findall(rf"^ +{name}:", compose, re.M)) == 1, name


@pytest.mark.skipif(os.name == "nt", reason="runs a line of the Linux installer")
@pytest.mark.parametrize("line, expected", [
    ("HOMERADAR_API_PORT=8080", "8080"), ('HOMERADAR_API_PORT="8081"', "8081"), ("", "8000"),
])
def test_the_installer_prints_the_address_that_works(tmp_path, line, expected):
    env_file = tmp_path / "homeradar.env"
    env_file.write_text(f"HOMERADAR_API_HOST=0.0.0.0\n#HOMERADAR_API_PORT=1\n{line}\n")
    script = (ROOT / "scripts/setup.sh").read_text(encoding="utf-8")
    find_port = re.search(r'^api_port\(\) \{\n.*?^\}$', script, re.M | re.S).group(0)
    say = re.search(r'^echo "Home Radar is running at .*$', script, re.M).group(0)
    out = subprocess.run(["bash", "-c", f"env_file={env_file}\nappliance_ip=192.168.1.5\n{find_port}\n{say}"],
                         capture_output=True, text=True, check=True).stdout
    assert out == f"Home Radar is running at http://192.168.1.5:{expected}\n"
