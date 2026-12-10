#!/usr/bin/env python3
"""Turn the gardening checks' results into one short step summary.

    GARDENING_RESULTS=dir python3 tools/check_...py
    python3 tools/gardening_report.py --results dir >> "$GITHUB_STEP_SUMMARY"

One bold line says what was found. Each failing check gets its own folded section with what
it means in plain words, at most LISTED sites and how to fix them. When everything passes the
summary is that one line. Never fails: each check's own step is the gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LISTED = 10
PLAIN = {
    "retired-claims": "A skill, eval or verifier repeats something review already proved wrong.",
    "handoffs": "A skill tells the agent to hand off to a skill that does not exist in this catalog.",
    "frontmatter-yaml": "A SKILL.md header passes this repository's parser but breaks the YAML parsers agents and the site use.",
}


def render(results: list[dict], missing: list[str]) -> str:
    failing = [r for r in results if r["status"] != "ok"]
    total = sum(len(r["new"]) for r in failing)
    if not failing and not missing:
        return f"**Gardening checks: all {len(results)} passed.** No new problems.\n"
    head = (
        f"**Gardening checks: {total} new problem(s) in {len(failing)} of {len(results) + len(missing)} check(s).**"
        if failing else f"**Gardening checks: {len(missing)} check(s) did not report.**"
    )
    out = [head, ""]
    for result in failing:
        new = result["new"]
        out += [
            f"<details><summary>❌ {result['title']}: {len(new)} new</summary>",
            "",
            PLAIN.get(result["check"], ""),
            "",
        ]
        groups: dict[tuple[str, str], list[str]] = {}
        for finding in new[:LISTED]:
            line = f":{finding['line']}" if finding["line"] else ""
            groups.setdefault((finding["what"], finding["fix"]), []).append(f"`{finding['path']}{line}`")
        for (what, fix), where in groups.items():
            out.append(f"- {what}. **Fix:** {fix}. At {', '.join(where)}")
        if len(new) > LISTED:
            out.append(f"- …and {len(new) - LISTED} more in the job log")
        out += ["", "</details>", ""]
    passed = [r["title"] for r in results if r["status"] == "ok"]
    if passed:
        out.append("✅ Passed: " + "; ".join(passed) + ".")
    if missing:
        out.append("⚠️ No result from: " + ", ".join(missing) + ". See the job log.")
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--expect", nargs="*", default=sorted(PLAIN), help="checks that should have reported")
    args = parser.parse_args(argv)
    results = []
    if args.results.is_dir():
        for path in sorted(args.results.glob("*.json")):
            try:
                results.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
    seen = {r.get("check") for r in results}
    sys.stdout.write(render(results, [c for c in args.expect if c not in seen]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
