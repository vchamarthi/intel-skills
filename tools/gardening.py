"""Shared plumbing for the gardening checks: findings, waivers, ratchet baselines, output.

Each check turns a mistake review kept catching into a rule. Sites that already exist sit
in a JSON baseline of per-file counts that may only shrink; a file over its count fails.
A site can also carry an in-line waiver with a reason, `<check>-ok: <reason>`, on its own
line or the line above. A failure prints at most ANNOTATIONS `::error` lines, and with
GARDENING_RESULTS set each check writes `<check>.json` there for tools/gardening_report.py.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
ANNOTATIONS = 5


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    what: str
    fix: str

    def annotation(self) -> str:
        return f"::error file={self.path},line={self.line}::{self.what}. Fix: {self.fix}"


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def waived(lines: list[str], line: int, tag: str) -> bool:
    """True when the line or the one above carries `<tag>-ok: <reason>` with a reason."""
    pattern = re.compile(rf"{re.escape(tag)}-ok:\s*(\S.*)")
    for index in (line - 1, line - 2):
        if 0 <= index < len(lines):
            match = pattern.search(lines[index])
            if match and match.group(1).strip(" ->*/").strip():
                return True
    return False


def load_baseline(path: Path) -> dict[str, int]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): int(v) for k, v in data.get("files", {}).items()}


def write_baseline(path: Path, counts: dict[str, int], note: str) -> None:
    body = {"note": note, "files": dict(sorted(counts.items()))}
    path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")


def ratchet(found: list[Finding], baseline: dict[str, int]) -> list[Finding]:
    """The findings in files that have more sites than their baseline allows.

    A file at or under its count passes quietly. A file over it reports every site it has,
    each saying how many the baseline allows, because which of them is new is the diff's
    to say, not this check's.
    """
    by_file: dict[str, list[Finding]] = {}
    for finding in found:
        by_file.setdefault(finding.path, []).append(finding)
    new: list[Finding] = []
    for path, items in sorted(by_file.items()):
        allowed = baseline.get(path, 0)
        if len(items) <= allowed:
            continue
        if allowed:
            items = [
                Finding(f.path, f.line, f"{f.what} ({len(items)} sites here, the baseline allows {allowed})", f.fix)
                for f in items
            ]
        new.extend(items)
    return new


def stale_baseline(found: list[Finding], baseline: dict[str, int]) -> list[str]:
    counts: dict[str, int] = {}
    for finding in found:
        counts[finding.path] = counts.get(finding.path, 0) + 1
    return [p for p, c in sorted(baseline.items()) if counts.get(p, 0) < c]


def emit(check: str, title: str, new: list[Finding], stale: list[str], checked: str) -> int:
    """Print the result, write it for the report, and return the exit code."""
    for finding in new[:ANNOTATIONS]:
        print(finding.annotation())
    if len(new) > ANNOTATIONS:
        print(f"::group::{len(new) - ANNOTATIONS} more")
        for finding in new[ANNOTATIONS:]:
            print(f"{finding.path}:{finding.line}: {finding.what}. Fix: {finding.fix}")
        print("::endgroup::")
    for path in stale:
        print(f"::warning file={path}::{check}: this file has fewer sites than its baseline; run with --update to lower it")
    status = "fail" if new else "ok"
    line = f"{'FAIL' if new else 'OK'} {check}: {len(new)} new site(s); {checked}"
    print(line, file=sys.stderr if new else sys.stdout)
    results = os.environ.get("GARDENING_RESULTS")
    if results:
        out = Path(results)
        out.mkdir(parents=True, exist_ok=True)
        payload = {
            "check": check,
            "title": title,
            "status": status,
            "checked": checked,
            "new": [asdict(f) for f in new],
            "stale": stale,
        }
        (out / f"{check}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 1 if new else 0


def skill_names(root: Path = SKILLS_DIR) -> set[str]:
    return {p.name for p in root.iterdir() if (p / "SKILL.md").is_file()} if root.is_dir() else set()


def rel(path: Path, root: Path = REPO_ROOT) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()
