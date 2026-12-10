#!/usr/bin/env python3
"""Fail a SKILL.md whose frontmatter a real YAML parser would reject or read differently.

    python3 tools/check_frontmatter_yaml.py

tools/validate_skills.py reads frontmatter with its own small parser, which accepts a
description such as `description: Run X on Arc GPUs: pick a dtype`. YAML does not: an
unquoted value cannot hold ": ", and " #" starts a comment that silently drops the rest.
Agents, the skills CLI and the catalog site all load SKILL.md with a YAML library, so such
a file passes here and fails there. This checks each `key: value` of the frontmatter and
of `metadata:` against the YAML rules for that subset, standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gardening import REPO_ROOT, Finding, emit, rel  # noqa: E402

CHECK = "frontmatter-yaml"
TITLE = "SKILL.md frontmatter that YAML parsers reject"
BLOCK = {">", ">-", ">+", "|", "|-", "|+"}
INDICATORS = set("[]{},#&*!|>'\"%@`")
SINGLE = re.compile(r"'(?:[^']|'')*'")
DOUBLE = re.compile(r'"(?:[^"\\]|\\.)*"')
KEY = re.compile(r"^([A-Za-z0-9_.-]+):(?:\s+(.*))?$")
QUOTE_FIX = "wrap the value in single quotes and double any ' inside it, or use a folded block (description: >-)"


def plain_problem(value: str, first: bool) -> str | None:
    if first:
        if value[0] in INDICATORS:
            return f"an unquoted value cannot start with {value[0]!r}"
        if value[0] in "-?:" and (len(value) == 1 or value[1] == " "):
            return f"an unquoted value cannot start with {value[:2]!r}"
    if ": " in value or value.endswith(":"):
        return "an unquoted value cannot contain ': '"
    if " #" in value or "\t#" in value:
        return "' #' starts a YAML comment, so the rest of the value is dropped"
    return None


def quoted_problem(value: str) -> str | None:
    pattern = SINGLE if value[0] == "'" else DOUBLE
    match = pattern.match(value)
    if not match:
        return f"the {value[0]} quote is not closed, or an inner {value[0]} is not escaped"
    rest = value[match.end():].strip()
    if rest and not rest.startswith("#"):
        return f"text after the closing {value[0]} quote: {rest[:30]!r}"
    return None


def check_block(block: str) -> list[tuple[int, str, str]]:
    """(line within the block, key, problem) for each entry YAML would not read as written."""
    problems: list[tuple[int, str, str]] = []
    lines = block.split("\n")
    index = 0
    while index < len(lines):
        raw = lines[index]
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            problems.append((index + 1, "", "a tab in indentation is not allowed in YAML"))
            index += 1
            continue
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        match = KEY.match(stripped)
        if not match:
            index += 1
            continue
        key, value = match.group(1), (match.group(2) or "").strip()
        indent = len(raw) - len(raw.lstrip())
        start = index
        index += 1
        if not value:
            continue
        continuation: list[str] = []
        while index < len(lines) and lines[index].strip() and len(lines[index]) - len(lines[index].lstrip()) > indent:
            continuation.append(lines[index].strip())
            index += 1
        if value in BLOCK:
            continue
        if value[0] in "'\"":
            problem = quoted_problem(" ".join([value, *continuation]))
        else:
            problem = plain_problem(value, True)
            for extra in continuation:
                if problem:
                    break
                if KEY.match(extra) is None:
                    problem = plain_problem(extra, False)
        if problem:
            problems.append((start + 1, key, problem))
    return problems


def scan(root: Path) -> tuple[list[Finding], int]:
    found: list[Finding] = []
    paths = sorted((root / "skills").glob("*/SKILL.md")) if (root / "skills").is_dir() else []
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.startswith("---\n"):
            continue
        end = text.find("\n---", 4)
        if end == -1:
            continue
        for line, key, problem in check_block(text[4:end]):
            label = f"`{key}` " if key else ""
            found.append(Finding(rel(path, root), line + 1, f"frontmatter {label}is not valid YAML: {problem}", QUOTE_FIX))
    return found, len(paths)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    found, count = scan(args.root)
    return emit(CHECK, TITLE, found, [], f"{count} SKILL.md frontmatter block(s)")


if __name__ == "__main__":
    sys.exit(main())
