"""The gardening checks: retired claims, hand-offs, frontmatter YAML, and their report."""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import check_frontmatter_yaml as fy  # noqa: E402
import check_handoffs as ho  # noqa: E402
import check_retired_claims as rc  # noqa: E402
import gardening  # noqa: E402
import gardening_report as report  # noqa: E402

GOOD_FRONT = "---\nname: {name}\ndescription: Does one thing well.\n---\n\n# {name}\n"


class Tree:
    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tools").mkdir()
        shutil.copy(TOOLS / "retired_claims.json", self.root / "tools" / "retired_claims.json")

    def skill(self, name: str, body: str = "", front: str | None = None) -> Path:
        path = self.root / "skills" / name / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((front if front is not None else GOOD_FRONT.format(name=name)) + body, encoding="utf-8")
        return path

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def close(self) -> None:
        self.tmp.cleanup()


def quiet(fn, *args):
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
        code = fn(*args)
    return code, out.getvalue()


class RetiredClaims(unittest.TestCase):
    def setUp(self) -> None:
        self.tree = Tree()
        self.addCleanup(self.tree.close)

    def ids(self):
        return [f.what.split(":")[0] for f in rc.scan(self.tree.root)[0]]

    def test_the_tree_passes(self):
        code, _ = quiet(rc.main, [])
        self.assertEqual(code, 0)

    def test_the_opencl_cpu_selector_fails_in_a_dpnp_skill(self):
        self.tree.skill("dpnp-x", "Run `ONEAPI_DEVICE_SELECTOR=opencl:cpu python a.py`.\n")
        self.assertEqual(self.ids(), ["dpnp-cpu-selector-names-opencl"])

    def test_saying_not_to_use_it_passes(self):
        self.tree.skill("dpnp-x", "Write `'*:cpu'`, not `opencl:cpu`: it can leave no device.\n")
        self.assertEqual(self.ids(), [])

    def test_a_claim_wrapped_across_lines_still_fails(self):
        self.tree.skill("dpnp-x", "mixing the two does the same\n   thing implicitly.\n")
        found = rc.scan(self.tree.root)[0]
        self.assertEqual([(f.what.split(":")[0], f.line) for f in found], [("dpnp-numpy-copies-implicitly", 7)])

    def test_paths_scope_a_claim(self):
        self.tree.skill("torch-x", "pip install intel-cmplr-lib-rt\n")
        self.assertEqual(self.ids(), [])

    def test_an_eval_that_asks_for_the_claim_fails(self):
        self.tree.skill("dpnp-x")
        case = {"id": "a", "prompt": "p", "expected_output": "e", "checks": {"must_include": ["opencl:cpu"]}}
        self.tree.write("skills/dpnp-x/evals/evals.json", json.dumps({"evals": [case]}, indent=2))
        self.assertEqual(self.ids(), ["dpnp-cpu-selector-names-opencl"])

    def test_an_eval_that_forbids_the_claim_passes(self):
        self.tree.skill("dpnp-x")
        case = {"id": "a", "prompt": "p", "expected_output": "e",
                "checks": {"must_include": ["x"], "must_not_include": ["intel-cmplr-lib-rt", "opencl:cpu"]}}
        self.tree.write("skills/dpnp-x/evals/evals.json", json.dumps({"evals": [case]}, indent=2))
        self.assertEqual(self.ids(), [])

    def test_a_verifier_is_checked_too(self):
        self.tree.write("evaluation/harbor/tasks/onetbb-a/tests/test_a.py", "KEYWORDS = ['parallel_for', 'oneapi/tbb']\n")
        self.assertEqual(self.ids(), ["onetbb-verifier-requires-oneapi-include"])

    def test_a_waiver_needs_a_reason(self):
        self.tree.skill("dpnp-x", "<!-- retired-ok: -->\nONEAPI_DEVICE_SELECTOR=opencl:gpu\n")
        self.assertEqual(len(self.ids()), 1)
        self.tree.skill("dpnp-x", "<!-- retired-ok: quoting the old advice to explain it -->\nONEAPI_DEVICE_SELECTOR=opencl:gpu\n")
        self.assertEqual(self.ids(), [])

    def test_an_entry_without_a_reason_is_refused(self):
        registry = json.loads((self.tree.root / rc.REGISTRY).read_text())
        del registry["claims"][0]["retired_in"]
        (self.tree.root / rc.REGISTRY).write_text(json.dumps(registry))
        code, _ = quiet(rc.main, ["--root", str(self.tree.root)])
        self.assertEqual(code, 2)

    def test_every_claim_is_absent_from_the_tree(self):
        found, _ = rc.scan(gardening.REPO_ROOT)
        self.assertEqual(found, [])


class Handoffs(unittest.TestCase):
    def setUp(self) -> None:
        self.tree = Tree()
        self.addCleanup(self.tree.close)
        self.tree.skill("vllm-xpu-run")

    def names(self):
        return [f.what.split()[3].rstrip(",") for f in ho.scan(self.tree.root)[0]]

    def test_each_form_is_read(self):
        self.tree.skill("a-skill", "\n".join([
            "- Diffusion serving → **sglang-diffusion-xpu-run**.",
            "See `xe2-nbarrier-pipelining` skill for patterns.",
            "- `geti-ui-dev` — the web UI.",
            "Use the skill **model-fit-x** first.",
        ]) + "\n")
        self.assertEqual(sorted(self.names()),
                         ["geti-ui-dev", "model-fit-x", "sglang-diffusion-xpu-run", "xe2-nbarrier-pipelining"])

    def test_a_skill_in_the_catalog_passes(self):
        self.tree.skill("a-skill", "Serving → **vllm-xpu-run**. See `vllm-xpu-run` skill.\n")
        self.assertEqual(self.names(), [])

    def test_code_fences_and_plain_mentions_are_ignored(self):
        self.tree.skill("a-skill", "```\n→ **not-here**\n```\nThe `cache-misses` counter.\n| `page-faults` | x |\n")
        self.assertEqual(self.names(), [])

    def test_references_are_read(self):
        self.tree.skill("a-skill")
        self.tree.write("skills/a-skill/references/more.md", "Then → **gone-skill**.\n")
        self.assertEqual(self.names(), ["gone-skill"])

    def test_the_baseline_grandfathers_and_only_shrinks(self):
        self.tree.skill("a-skill", "→ **old-one**\n")
        root = str(self.tree.root)
        self.assertEqual(quiet(ho.main, ["--root", root])[0], 1)
        self.assertEqual(quiet(ho.main, ["--root", root, "--init"])[0], 0)
        self.assertEqual(quiet(ho.main, ["--root", root])[0], 0)
        self.assertEqual(quiet(ho.main, ["--root", root, "--init"])[0], 2)
        self.tree.skill("a-skill", "→ **old-one**\n→ **new-one**\n")
        self.assertEqual(quiet(ho.main, ["--root", root])[0], 1)
        self.tree.skill("a-skill", "nothing\n")
        quiet(ho.main, ["--root", root, "--update"])
        self.assertEqual(gardening.load_baseline(self.tree.root / ho.BASELINE), {})
        self.tree.skill("a-skill", "→ **old-one**\n")
        self.assertEqual(quiet(ho.main, ["--root", root])[0], 1)

    def test_a_waiver_keeps_a_site(self):
        self.tree.skill("a-skill", "<!-- handoff-ok: memory-bound is a diagnosis, not a skill -->\n→ **memory-bound**\n")
        self.assertEqual(self.names(), [])

    def test_the_tree_passes(self):
        self.assertEqual(quiet(ho.main, [])[0], 0)


class FrontmatterYaml(unittest.TestCase):
    def problems(self, value: str) -> list:
        return fy.check_block(f"name: x\ndescription: {value}")

    def test_valid_values_pass(self):
        for value in ("Plain words, with commas.", "'Run it: now'", "'It''s quoted'", '"Say \\"hi\\": ok"',
                      ">-", "C++ and a:b and issue#1", "x-y: no wait"[:3]):
            self.assertEqual(self.problems(value), [], value)

    def test_a_colon_space_in_an_unquoted_value_fails(self):
        self.assertIn("': '", self.problems("Run on Arc GPUs: pick a dtype")[0][2])

    def test_a_comment_that_drops_text_fails(self):
        self.assertIn("comment", self.problems("Use it #fast")[0][2])

    def test_indicators_and_broken_quotes_fail(self):
        for value in ("[x] y", "*star", "- dash", "'open", "'It's'", '"a" b', "@at"):
            self.assertTrue(self.problems(value), value)

    def test_a_folded_continuation_is_checked(self):
        block = "name: x\ndescription: Starts fine\n  then says: this\n"
        self.assertTrue(fy.check_block(block))
        block = "name: x\ndescription: >-\n  then says: this\n"
        self.assertEqual(fy.check_block(block), [])

    def test_metadata_values_are_checked(self):
        block = "name: x\ndescription: ok\nmetadata:\n  version: \"1.0.0\"\n  note: a: b\n"
        self.assertEqual([p[1] for p in fy.check_block(block)], ["note"])

    def test_a_tab_in_indentation_fails(self):
        self.assertTrue(fy.check_block("name: x\nmetadata:\n\tversion: 1\n"))

    def test_the_line_points_into_the_file(self):
        tree = Tree()
        self.addCleanup(tree.close)
        tree.skill("a-skill", front="---\nname: a-skill\ndescription: Bad: value\n---\n")
        found, _ = fy.scan(tree.root)
        self.assertEqual([(f.path, f.line) for f in found], [("skills/a-skill/SKILL.md", 3)])

    def test_the_tree_passes(self):
        self.assertEqual(quiet(fy.main, [])[0], 0)


class Report(unittest.TestCase):
    def run_report(self, results: list[dict], expect: list[str]) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            for r in results:
                Path(tmp, f"{r['check']}.json").write_text(json.dumps(r))
            with redirect_stdout(io.StringIO()) as out:
                report.main(["--results", tmp, "--expect", *expect])
            return out.getvalue()

    def result(self, check: str, n: int) -> dict:
        new = [{"path": "skills/a/SKILL.md", "line": i + 1, "what": "w", "fix": "f"} for i in range(n)]
        return {"check": check, "title": check.title(), "status": "fail" if n else "ok", "checked": "", "new": new, "stale": []}

    def test_all_passing_is_one_line(self):
        out = self.run_report([self.result("handoffs", 0), self.result("retired-claims", 0)], ["handoffs", "retired-claims"])
        self.assertEqual(out, "**Gardening checks: all 2 passed.** No new problems.\n")

    def test_a_failure_leads_and_folds(self):
        out = self.run_report([self.result("handoffs", 12), self.result("retired-claims", 0)], ["handoffs", "retired-claims"])
        first = out.splitlines()[0]
        self.assertEqual(first, "**Gardening checks: 12 new problem(s) in 1 of 2 check(s).**")
        self.assertIn("<details><summary>❌ Handoffs: 12 new</summary>", out)
        self.assertEqual(out.count("**Fix:**"), 1)
        self.assertEqual(out.count("`skills/a/SKILL.md:"), report.LISTED)
        self.assertIn("…and 2 more", out)
        self.assertIn("✅ Passed: Retired-Claims.", out)

    def test_a_missing_result_is_named(self):
        out = self.run_report([self.result("handoffs", 0)], ["handoffs", "frontmatter-yaml"])
        self.assertIn("No result from: frontmatter-yaml", out)


class Output(unittest.TestCase):
    def test_annotations_are_capped_and_results_written(self):
        found = [gardening.Finding("skills/a/SKILL.md", i, "w", "f") for i in range(1, 9)]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"GARDENING_RESULTS": tmp}):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                code = gardening.emit("handoffs", "T", found, [], "x")
            written = json.loads(Path(tmp, "handoffs.json").read_text())
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue().count("::error"), gardening.ANNOTATIONS)
        self.assertEqual(len(written["new"]), 8)


if __name__ == "__main__":
    unittest.main()
