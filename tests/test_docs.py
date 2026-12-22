"""The documentation points at things that exist, and the generated pages are fresh."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def check_docs():
    spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts" / "check_docs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_documentation_links_files_settings_and_pictures(check_docs):
    assert check_docs.check(ROOT) == []


def test_configuration_reference_is_fresh():
    result = subprocess.run(
        [sys.executable, "scripts/gen_config_docs.py", "--check"], cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_checker_notices_each_kind_of_mistake(check_docs, tmp_path):
    def write(name, text):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")

    write("docs/CONFIGURATION.md", "`HOMERADAR_REAL`\n")
    write("docs/images/unused.png", "x")
    write("docs/images/huge.png", "x" * (check_docs.MAX_IMAGE_BYTES + 1))
    write("README.md", "\n".join([
        "# Home", "## Say \"hi\", twice", "## Say \"hi\", twice", "## ¿Qué es?",
        "[ok](#say-hi-twice-1) [ok](#qué-es) [bad](#nope) [gone](docs/gone.md) [web](https://example.com/x)",
        "![](docs/images/huge.png) <img src=\"docs/images/huge.png\">",
        "`backend/nothing.py` HOMERADAR_REAL HOMERADAR_MADE_UP",
        "```", "[ignored](docs/also-gone.md)", "```", "<!-- [ignored](docs/hidden.md) -->",
    ]))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    problems = "\n".join(check_docs.check(tmp_path))
    for expected in (
        "missing heading: #nope", "missing file: docs/gone.md", "README.md: a picture has no alt text\n",
        "no alt text: <img", "does not exist: backend/nothing.py", "unknown setting: HOMERADAR_MADE_UP",
        "unused.png: no page uses", "huge.png: 300 KB",
    ):
        assert expected in problems, expected
    assert len(problems.splitlines()) == 8, problems
