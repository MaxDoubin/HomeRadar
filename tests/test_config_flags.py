"""An on/off setting that touches trust is on only for the words the documentation names."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("word, trusted", [
    ("1", True), ("true", True), (" Yes ", True),
    (None, False), ("", False), ("0", False), ("off", False), ("disabled", False), ("none", False),
])
def test_forwarded_addresses_are_believed_only_when_asked_to(word, trusted):
    env = {key: value for key, value in os.environ.items() if key != "HOMERADAR_TRUST_PROXY"}
    if word is not None:
        env["HOMERADAR_TRUST_PROXY"] = word
    out = subprocess.run(
        [sys.executable, "-c", "from backend import config; print(config.TRUST_PROXY)"],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    ).stdout
    assert out.strip() == str(trusted)
