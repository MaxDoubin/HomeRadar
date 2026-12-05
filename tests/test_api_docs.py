"""Every endpoint is tagged and summarised, and docs/API.md matches the schema."""
import importlib.util
from pathlib import Path

from backend.main import app

ROOT = Path(__file__).resolve().parent.parent


def test_every_operation_has_tag_and_summary():
    for path, item in app.openapi()["paths"].items():
        for method, operation in item.items():
            assert operation.get("tags"), f"{method.upper()} {path} has no tag"
            summary = operation.get("summary", "")
            assert summary and "\n" not in summary, f"{method.upper()} {path} has no one-line summary"


def test_api_docs_are_current():
    spec = importlib.util.spec_from_file_location("gen_api_docs", ROOT / "scripts" / "gen_api_docs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        expected = module.render()
    finally:
        import logging

        logging.disable(logging.NOTSET)
    assert (ROOT / "docs" / "API.md").read_text(encoding="utf-8") == expected, (
        "docs/API.md is stale; run scripts/gen_api_docs.py"
    )
