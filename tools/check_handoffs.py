#!/usr/bin/env python3
"""Fail a hand-off that names a skill this catalog does not have.

    python3 tools/check_handoffs.py            # check
    python3 tools/check_handoffs.py --update   # lower the baseline after removing sites
    python3 tools/check_handoffs.py --init     # write the first baseline

A skill hands a request on by name, and an agent follows the name. Review kept finding
names with nothing behind them: a skill authored alongside and left out, an upstream
skill never imported, a rename. This reads the hand-off forms the catalog writes, outside
code fences, in every SKILL.md and references/*.md:

    -> **name**   or  → **name**
    `name` skill  or  **name** skill,  and  skill `name`
    - `name` — ...   (a list item that opens with the name)

and requires each kebab-case name to be a directory under skills/. Sites that predate the
check are counted in tools/handoffs_baseline.json, which may only shrink. A line can keep a
match with `handoff-ok: <reason>` on it or on the line above.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gardening import (  # noqa: E402
    REPO_ROOT, Finding, emit, line_of, load_baseline, ratchet, rel, skill_names, stale_baseline, waived,
    write_baseline,
)

CHECK = "handoffs"
TITLE = "Hand-offs to skills the catalog does not have"
BASELINE = "tools/handoffs_baseline.json"
NAME = r"[a-z0-9]+(?:-[a-z0-9]+)+"
FORMS = (
    re.compile(rf"(?:→|->)\s*\*\*({NAME})\*\*"),
    re.compile(rf"(?:\*\*|`)({NAME})(?:\*\*|`)\s+skill\b"),
    re.compile(rf"\bskills?\s+(?:\*\*|`)({NAME})(?:\*\*|`)"),
    re.compile(rf"^\s*[-*]\s+(?:\*\*|`)({NAME})(?:\*\*|`)\s*(?:—|–|-|:)\s", re.MULTILINE),
)
FENCE = re.compile(r"^(```|~~~).*?^\1", re.DOTALL | re.MULTILINE)


def documents(root: Path) -> list[Path]:
    skills = root / "skills"
    if not skills.is_dir():
        return []
    found = list(skills.glob("*/SKILL.md")) + list(skills.glob("*/references/**/*.md"))
    return sorted(found)


def scan(root: Path) -> tuple[list[Finding], int]:
    names = skill_names(root / "skills")
    found: list[Finding] = []
    docs = documents(root)
    for path in docs:
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        prose = FENCE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
        sites: dict[tuple[int, str], None] = {}
        for form in FORMS:
            for match in form.finditer(prose):
                name = match.group(1)
                if name not in names:
                    sites[(line_of(prose, match.start(1)), name)] = None
        where = rel(path, root)
        for line, name in sorted(sites):
            if waived(lines, line, "handoff"):
                continue
            found.append(Finding(
                where, line, f"hands off to {name}, which is not a skill in this catalog",
                f"import or add skills/{name}, name a skill that exists, or, if {name} is not a skill, "
                "write it without the hand-off form",
            ))
    return found, len(docs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="lower the baseline to today's counts; never raises it")
    parser.add_argument("--init", action="store_true", help="write the first baseline; refused when one exists")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    found, count = scan(args.root)
    baseline_path = args.root / BASELINE
    baseline = load_baseline(baseline_path)
    counts: dict[str, int] = {}
    for finding in found:
        counts[finding.path] = counts.get(finding.path, 0) + 1
    if args.init:
        if baseline_path.exists():
            print(f"FAIL {BASELINE} exists; --update lowers it", file=sys.stderr)
            return 2
        write_baseline(baseline_path, counts, NOTE)
        print(f"{BASELINE}: {sum(counts.values())} site(s) in {len(counts)} file(s)")
        return 0
    if args.update:
        lowered = {p: min(c, counts.get(p, 0)) for p, c in baseline.items() if counts.get(p, 0)}
        write_baseline(baseline_path, lowered, NOTE)
        print(f"{BASELINE}: {sum(lowered.values())} site(s) in {len(lowered)} file(s)")
        return 0
    new = ratchet(found, baseline)
    return emit(CHECK, TITLE, new, stale_baseline(found, baseline), f"{count} document(s), {sum(baseline.values())} grandfathered site(s)")


NOTE = (
    "Hand-off sites that predate tools/check_handoffs.py, per file. Counts may only shrink: "
    "python3 tools/check_handoffs.py --update lowers them and never raises one."
)

if __name__ == "__main__":
    sys.exit(main())
