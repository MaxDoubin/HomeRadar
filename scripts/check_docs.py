#!/usr/bin/env python3
"""Check that the documentation still matches the repository.

    python3 scripts/check_docs.py

Looks at every Markdown file git tracks and reports:

* links to files that do not exist, and links to headings that do not exist;
* files named in `code` style (`backend/dns/proxy.py`) that do not exist;
* `HOMERADAR_*` settings that docs/CONFIGURATION.md does not know;
* pictures without alt text, larger than 300 KB, or that no page uses.

Web addresses are not visited. The audit record in docs/overhaul/audit/ describes the code
as it was before 2.0, so only its links are checked. Standard library only.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGE_DIR = "docs/images"
MAX_IMAGE_BYTES = 300_000
HISTORY = ("docs/overhaul/audit/", "docs/overhaul/group-f-perf.md", "docs/overhaul/BRANCHES.md", "CHANGELOG.md")
TOP_LEVEL = "backend|frontend|scripts|tests|e2e|docs|docker|deploy|iso|kiosk|desktop|mobile"

FENCE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.M | re.S)
COMMENT = re.compile(r"<!--.*?-->", re.S)
LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?[^)]*\)|(?:src|href|srcset)=\"([^\"]+)\"")
CODE_PATH = re.compile(rf"`((?:{TOP_LEVEL})/[\w./-]+\.\w+)(?::\d+)?`")
SETTING = re.compile(r"\bHOMERADAR_[A-Z][A-Z0-9_]*[A-Z0-9]\b")
MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(")
HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.S)


def tracked(root: Path, *patterns: str) -> list[str]:
    """Tracked files plus new ones git would offer to add, so a page can be checked before it is committed."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", *patterns],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout
    return sorted({name for name in out.split("\0") if name and (root / name).exists()})


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading.strip().lower())
    text = re.sub(r"[`*]", "", text)
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(markdown: str) -> set[str]:
    found: set[str] = set()
    counts: dict[str, int] = {}
    for line in FENCE.sub("", markdown).splitlines():
        heading = re.match(r"#{1,6}\s+(.*?)\s*#*$", line)
        if heading:
            base = slug(heading.group(1))
            seen = counts.get(base, 0)
            counts[base] = seen + 1
            found.add(f"{base}-{seen}" if seen else base)
    found.update(re.findall(r"<a\s+(?:id|name)=\"([^\"]+)\"", markdown))
    return found


def check(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    pages = {name: (root / name).read_text(encoding="utf-8") for name in tracked(root, "*.md")}
    headings = {name: anchors(text) for name, text in pages.items()}
    config = pages.get("docs/CONFIGURATION.md", "")
    used_images: set[Path] = set()

    for name, text in pages.items():
        prose = COMMENT.sub("", FENCE.sub("", text))
        for match in LINK.finditer(prose):
            target = match.group(1) or match.group(2)
            if re.match(r"[a-z][a-z0-9+.-]*:", target, re.I):
                continue
            path, _, fragment = target.partition("#")
            # GitHub's own pages (../../issues) live above the repository.
            resolved = (root / name).parent.joinpath(path).resolve() if path else root / name
            if not resolved.is_relative_to(root):
                continue
            if not resolved.exists():
                problems.append(f"{name}: link to a missing file: {target}")
                continue
            used_images.add(resolved)
            relative = resolved.relative_to(root).as_posix()
            if fragment and relative in headings and fragment not in headings[relative]:
                problems.append(f"{name}: link to a missing heading: {target}")
        for alt in MD_IMAGE.findall(prose):
            if not alt.strip():
                problems.append(f"{name}: a picture has no alt text")
        for tag in HTML_IMAGE.findall(prose):
            if not re.search(r"\balt=\"[^\"]+\"", tag):
                problems.append(f"{name}: a picture has no alt text: {tag[:80]}")
        if name.startswith(HISTORY):
            continue
        for path in sorted(set(CODE_PATH.findall(prose))):
            here = (root / name).parent / path  # e2e/README.md may say `scripts/serve.mjs`
            if not (root / path).exists() and not here.exists() and not path.startswith("frontend/dist/"):
                problems.append(f"{name}: names a file that does not exist: {path}")
        for setting in sorted(set(SETTING.findall(text))):
            if config and f"`{setting}`" not in config:
                problems.append(f"{name}: names an unknown setting: {setting}")

    for image in tracked(root, f"{IMAGE_DIR}/*"):
        file = root / image
        if file.resolve() not in used_images:
            problems.append(f"{image}: no page uses this picture")
        if file.stat().st_size > MAX_IMAGE_BYTES:
            problems.append(f"{image}: {file.stat().st_size // 1000} KB, more than {MAX_IMAGE_BYTES // 1000} KB")
    return problems


def main() -> int:
    problems = check()
    print("\n".join(problems) or "Documentation links, files, settings and pictures are fine.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
