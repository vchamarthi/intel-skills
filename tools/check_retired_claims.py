#!/usr/bin/env python3
"""Fail a skill, eval or verifier that repeats a claim review already proved wrong.

    python3 tools/check_retired_claims.py

tools/retired_claims.json lists each retired claim: a pattern, the paths it applies to,
why it is wrong, the fix, and the pull request that retired it. Text files are matched as a
whole, so a claim wrapped across lines still matches. In an evals.json the prompt, the
expected output and must_include are matched; must_not_include is skipped, since naming
the wrong claim there is how an eval tests for it. A line can keep a match with
`retired-ok: <reason>` on it or on the line above.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gardening import REPO_ROOT, Finding, emit, line_of, rel, waived  # noqa: E402

CHECK = "retired-claims"
TITLE = "Claims review already proved wrong"
REGISTRY = "tools/retired_claims.json"
ROOTS = ("skills", "evaluation/harbor/tasks")
SUFFIXES = {".md", ".py", ".sh", ".json", ".toml", ".txt", ".yaml", ".yml", ".cpp", ".hpp", ".h", ".c"}


def load(root: Path) -> list[dict]:
    claims = json.loads((root / REGISTRY).read_text(encoding="utf-8"))["claims"]
    for claim in claims:
        missing = [k for k in ("id", "paths", "pattern", "why", "fix", "retired_in") if not claim.get(k)]
        if missing:
            raise ValueError(f"{REGISTRY}: claim {claim.get('id', '?')!r} lacks {', '.join(missing)}")
        claim["_re"] = re.compile(claim["pattern"])
        claim["_must"] = re.compile(claim["must_include"]) if claim.get("must_include") else None
    return claims


def files(root: Path) -> list[Path]:
    found: list[Path] = []
    for top in ROOTS:
        base = root / top
        if base.is_dir():
            found.extend(p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in SUFFIXES)
    return sorted(found)


def eval_strings(data: object) -> list[tuple[str, str]]:
    """(field, text) for each string an eval asks for, leaving out must_not_include."""
    out: list[tuple[str, str]] = []
    cases = data.get("evals", []) if isinstance(data, dict) else []
    for case in cases if isinstance(cases, list) else []:
        if not isinstance(case, dict):
            continue
        for field in ("prompt", "expected_output"):
            if isinstance(case.get(field), str):
                out.append((field, case[field]))
        checks = case.get("checks") if isinstance(case.get("checks"), dict) else {}
        for term in checks.get("must_include") or []:
            if isinstance(term, str):
                out.append(("must_include", term))
    return out


def locate(text: str, needle: str) -> int:
    encoded = json.dumps(needle, ensure_ascii=False)[1:-1]
    offset = text.find(encoded[:60])
    return line_of(text, offset) if offset >= 0 else 1


def scan(root: Path) -> tuple[list[Finding], int]:
    claims = load(root)
    found: list[Finding] = []
    count = 0
    for path in files(root):
        where = rel(path, root)
        applicable = [c for c in claims if any(fnmatch.fnmatch(where, g) for g in c["paths"])]
        if not applicable:
            continue
        count += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        is_evals = path.name == "evals.json" and path.parent.name == "evals"
        for claim in applicable:
            where_retired = ", ".join(re.sub(r"^https://github.com/([^/]+/[^/]+)/pull/", r"\1#", u) for u in claim["retired_in"])
            what = f"{claim['id']}: {claim['why']} (retired in {where_retired})"
            hits: list[int] = []
            if is_evals:
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    continue
                for field, value in eval_strings(data):
                    matcher = claim["_must"] if field == "must_include" and claim["_must"] else claim["_re"]
                    if matcher.search(value):
                        hits.append(locate(text, value))
            else:
                hits = [line_of(text, m.start()) for m in claim["_re"].finditer(text)]
            for line in dict.fromkeys(hits):
                if not waived(lines, line, "retired"):
                    found.append(Finding(where, line, what, claim["fix"]))
    return found, count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        found, count = scan(args.root)
    except (OSError, ValueError, re.error) as exc:
        print(f"FAIL {CHECK}: {exc}", file=sys.stderr)
        return 2
    claims = len(load(args.root))
    return emit(CHECK, TITLE, found, [], f"{claims} retired claim(s) over {count} file(s)")


if __name__ == "__main__":
    sys.exit(main())
