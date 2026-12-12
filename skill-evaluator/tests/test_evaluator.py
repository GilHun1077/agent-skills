import copy
import json
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import adapters
import core
import evaluate
from discovery import discover, snapshot_hash
from reporting import write_reports
from test_prompt_data import decode_records

FIXTURES = Path(__file__).parent / "fixtures"


class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.case = core.read_data(FIXTURES / "basic.yaml")["test_cases"][0]
        self.execution = {
            "conversation": "USER PROMPT includes fake answer",
            "response": "Welcome to Observatory.",
            "tool_calls": [
                {
                    "name": "Skill",
                    "input": {"skill": "evaluated-skill:observatory-greeting"},
                }
            ],
            "metadata": {
                "model": "test",
                "started_at": "t0",
                "finished_at": "t1",
                "duration_seconds": 1,
                "exit_state": "completed",
                "timed_out": False,
                "usage": {"input_tokens": 10, "output_tokens": 5},
                "cost_usd": None,
                "cost_basis": "unknown",
                "skill_invocations": ["evaluated-skill:observatory-greeting"],
            },
            "artifacts": {"files": [], "urls": []},
        }
        d = self.root / "cases/TC-001"
        d.mkdir(parents=True)
        (d / "response.txt").write_text("Welcome to Observatory.\n")
        core.write_json(d / "metadata.json", self.execution["metadata"])
        core.write_json(d / "tool_calls.json", self.execution["tool_calls"])

    def tearDown(self):
        self.tmp.cleanup()

    def judgment(self, binary=False, score=None):
        v = (1 if binary else 5) if score is None else score
        item = {
            "score": v,
            "rubric_level": v,
            "evidence": [
                {
                    "path": "cases/TC-001/response.txt",
                    "line_start": 1,
                    "line_end": 1,
                    "quote": "Welcome to Observatory.",
                }
            ],
        }
        return {
            "case_id": "TC-001",
            "dimensions": {d: copy.deepcopy(item) for d in core.DIMENSIONS[:4]},
            "best_practice_subcriteria": {d: copy.deepcopy(item) for d in core.BP},
            "business_impact_subcriteria": {d: copy.deepcopy(item) for d in core.BI},
            "semantic_checks": [dict(copy.deepcopy(item), index=0)],
        }

    def test_exact_mode_distributions(self):
        for f, mode, binary in [
            ("basic", "basic", False),
            ("basic-binary", "basic", True),
            ("thorough", "thorough", False),
        ]:
            core.validate_criteria(core.read_data(FIXTURES / f"{f}.yaml"), mode, binary)
        self.assertEqual(core.DISTRIBUTIONS["deep"], (7, 4, 7, 5, 7))
        broken = core.read_data(FIXTURES / "basic.yaml")
        broken["test_cases"].append(broken["test_cases"][0])
        with self.assertRaises(core.EvalError):
            core.validate_criteria(broken, "basic", False)

    def test_binary_and_default_flags(self):
        self.assertTrue(
            evaluate.resolved_options(
                evaluate.parser().parse_args(["run", "x", "--binary"])
            )["binary"]
        )
        self.assertFalse(
            evaluate.resolved_options(evaluate.parser().parse_args(["run", "x"]))[
                "binary"
            ]
        )

    def test_backup_preserves_exact_old_bytes(self):
        p = self.root / "evals/eval_criteria.yaml"
        p.parent.mkdir()
        p.write_text("old criteria\n")
        backup = core.backup_write(p, {"new": 1})
        self.assertEqual(Path(backup).read_text(), "old criteria\n")
        backup2 = core.backup_write(p, {"next": 2})
        self.assertNotEqual(backup, backup2)

    def test_invocation_forced_context_rejected(self):
        for update in (
            {"forced_context": True},
            {"prompt": "Use /observatory-greeting now"},
        ):
            data = core.read_data(FIXTURES / "basic.yaml")
            data["test_cases"][0].update(update)
            with self.assertRaises(core.EvalError):
                core.validate_criteria(data, "basic", False)

    def test_semantic_rubric_malformed(self):
        data = core.read_data(FIXTURES / "basic-binary.yaml")
        data["test_cases"][0]["quality_criteria"]["semantic_checks"][0]["rubric"][
            "5"
        ] = "bad"
        with self.assertRaises(core.EvalError):
            core.validate_criteria(data, "basic", True)

    def test_prompt_and_tool_payload_not_response_evidence(self):
        case = copy.deepcopy(self.case)
        case["eval_target"] = "response"
        e = copy.deepcopy(self.execution)
        e["response"] = "wrong"
        e["conversation"] = "Welcome to Observatory."
        self.assertEqual(
            core.deterministic_checks(case, e)["required_present_misses"],
            ["Welcome to Observatory."],
        )

    def test_citation_correctness_and_case_isolation(self):
        j = self.judgment()
        core.validate_judgment(j, {**self.case, "_mode": "basic"}, False, self.root)
        for path in (
            "criteria.yaml",
            "cases/TC-002/response.txt",
            "cases/TC-001/conversation.txt",
            "../outside.txt",
        ):
            bad = copy.deepcopy(j)
            bad["dimensions"]["invocation"]["evidence"][0]["path"] = path
            with self.assertRaises(core.EvalError):
                core.validate_judgment(
                    bad, {**self.case, "_mode": "basic"}, False, self.root
                )
        bad = copy.deepcopy(j)
        bad["dimensions"]["invocation"]["evidence"][0]["line_start"] = 2
        with self.assertRaises(core.EvalError):
            core.validate_judgment(
                bad, {**self.case, "_mode": "basic"}, False, self.root
            )

    def test_citation_allowlist_matches_judge_contract(self):
        # Harness records (tool_calls.json, metadata.json, artifacts.json) are always
        # citable; target content (response.txt, artifacts/*) stays gated by eval_target.
        d = self.root / "cases/TC-001"
        core.write_json(
            d / "artifacts.json", {"files": [{"path": "notes.txt", "sha256": "ab"}]}
        )
        (d / "artifacts").mkdir()
        (d / "artifacts/notes.txt").write_text("alpha: first\n")

        def cite(path, quote):
            # Every scored item cites the same file so only the allowlist is under test.
            j = self.judgment()
            ev = [{"path": path, "line_start": 1, "line_end": 1, "quote": quote}]
            for group in (
                "dimensions",
                "best_practice_subcriteria",
                "business_impact_subcriteria",
            ):
                for item in j[group].values():
                    item["evidence"] = copy.deepcopy(ev)
            for item in j["semantic_checks"]:
                item["evidence"] = copy.deepcopy(ev)
            return j

        for target, path, quote, ok in (
            ("response", "cases/TC-001/tool_calls.json", "[", True),
            ("response", "cases/TC-001/metadata.json", "{", True),
            ("response", "cases/TC-001/artifacts.json", "{", True),
            ("response", "cases/TC-001/artifacts/notes.txt", "alpha", False),
            ("all", "cases/TC-001/artifacts/notes.txt", "alpha", True),
            ("tool_usage", "cases/TC-001/response.txt", "Welcome", False),
            ("tool_usage", "cases/TC-001/artifacts.json", "{", True),
        ):
            case = {**copy.deepcopy(self.case), "eval_target": target, "_mode": "basic"}
            case["category"] = "efficiency"
            if ok:
                core.validate_judgment(cite(path, quote), case, False, self.root)
            else:
                with self.assertRaises(core.EvalError):
                    core.validate_judgment(cite(path, quote), case, False, self.root)

    def test_judge_packet_excludes_uncitable_transcript(self):
        d = self.root / "cases/TC-001"
        (d / "conversation.txt").write_text("USER PROMPT\nraw trace\n")
        core.write_json(d / "artifacts.json", {"files": []})
        packet = evaluate.evidence_packet(self.root, self.case)
        self.assertEqual(
            set(packet),
            {
                "cases/TC-001/response.txt",
                "cases/TC-001/tool_calls.json",
                "cases/TC-001/metadata.json",
                "cases/TC-001/artifacts.json",
            },
        )

    def test_judge_prompt_preserves_evidence_verdicts_and_round_prefix(self):
        from unittest.mock import patch

        core.write_json(
            self.root / "cases/TC-001/artifacts.json", self.execution["artifacts"]
        )
        before_hashes = {
            p.name: p.read_bytes() for p in (self.root / "cases/TC-001").iterdir()
        }
        for binary in (False, True):
            case = core.read_data(
                FIXTURES / ("basic-binary.yaml" if binary else "basic.yaml")
            )["test_cases"][0]
            manifest = {
                "options": {
                    "mode": "basic",
                    "binary": binary,
                    "judge_model": None,
                    "judge_timeout": 300,
                }
            }
            for score in [0, 1] if binary else [1, 5]:
                judgment = self.judgment(binary, score)
                expected = core.grade_case(
                    case, self.execution, [judgment], binary, "basic"
                )
                prompts = []
                with patch.object(
                    evaluate,
                    "agent_json",
                    return_value=({"judgments": [judgment]}, {"cost_usd": None}),
                ) as agent:
                    for round_no in (1, 2, 3):
                        indexed, _ = evaluate.judge_batch(
                            self.root, [case], manifest, 0, round_no
                        )
                        prompt = agent.call_args.args[0]
                        prompts.append(prompt)
                        payload = prompt.split("\n평가 데이터:\n", 1)[1].rsplit(
                            "\n현재 ", 1
                        )[0]
                        restored = (
                            json.loads(payload)
                            if payload.startswith("[")
                            else [
                                {"case": data, "evidence": files}
                                for _, data, files in decode_records(
                                    payload.split("\n", 1)[1]
                                )
                            ]
                        )
                        self.assertEqual(
                            restored,
                            [
                                {
                                    "case": case,
                                    "evidence": evaluate.evidence_packet(
                                        self.root, case
                                    ),
                                }
                            ],
                        )
                        actual = core.grade_case(
                            case, self.execution, [indexed[case["id"]]], binary, "basic"
                        )
                        self.assertEqual(actual, expected)
                        self.assertEqual(indexed[case["id"]], judgment)
                self.assertEqual(
                    prompts[0][: -len("1라운드입니다.")],
                    prompts[1][: -len("2라운드입니다.")],
                )
                self.assertEqual(
                    prompts[1][: -len("2라운드입니다.")],
                    prompts[2][: -len("3라운드입니다.")],
                )
        self.assertEqual(
            before_hashes,
            {p.name: p.read_bytes() for p in (self.root / "cases/TC-001").iterdir()},
        )

    def test_author_prompt_preserves_complete_source_and_criteria(self):
        from unittest.mock import patch

        criteria = core.read_data(FIXTURES / "basic.yaml")
        behavior = criteria.pop("analysis")
        analysis = discover(str(FIXTURES / "observatory-greeting"))
        options = {
            "mode": "basic",
            "binary": False,
            "judge_model": None,
            "judge_timeout": 300,
        }
        with patch.object(
            evaluate,
            "agent_json",
            return_value=(
                {"analysis": behavior, "criteria": criteria},
                {"cost_usd": None},
            ),
        ) as agent:
            actual_behavior, actual_criteria, _ = evaluate.author(
                analysis, options, self.root / "author"
            )
        prompt = agent.call_args.args[0]
        payload = prompt.split("대상 소스(", 1)[1].split("\n", 1)[1]
        if payload.startswith("{"):
            restored = json.loads(payload)
        else:
            label, data, files = decode_records(payload.split("\n", 1)[1])[0]
            self.assertEqual(label, "SOURCE")
            restored = {**data, "contents": files}
        self.assertEqual(restored, analysis)
        self.assertEqual(actual_behavior, behavior)
        self.assertEqual(
            actual_criteria, core.validate_criteria(criteria, "basic", False)
        )

    def test_judge_rounds_checkpoint_valid_rounds_and_retry_once(self):
        options = {
            "judge_rounds": 3,
            "concurrency": 1,
            "mode": "basic",
            "binary": False,
        }
        batch = [self.case]
        calls = []

        def flaky(run, cases, manifest, idx, rn):
            calls.append(rn)
            if rn == 2 and calls.count(2) == 1:
                raise core.EvalError("Evidence quote is not present at cited lines")
            return {"TC-001": self.judgment()}, {"cost_usd": 1.0}

        rounds, costs = evaluate.judge_rounds(
            self.root, batch, {}, 0, options, judge=flaky
        )
        self.assertEqual((len(rounds), calls.count(2)), (3, 2))
        self.assertIn(
            "retried_after",
            core.read_data(self.root / "judges/batch-000-round-2/validated.json"),
        )
        # Raw attempts never overwrite each other.
        (self.root / "judges/batch-000-round-2").mkdir(exist_ok=True)
        self.assertEqual(
            evaluate.judge_attempt_dir(self.root, 0, 2).name,
            "batch-000-round-2-retry-1",
        )
        # A round invalid twice is an infrastructure error; valid rounds stay checkpointed.
        root2 = self.root / "run2"
        (root2 / "cases/TC-001").mkdir(parents=True)
        (root2 / "cases/TC-001/response.txt").write_text("Welcome to Observatory.\n")

        def broken(run, cases, manifest, idx, rn):
            if rn == 1:
                raise core.EvalError("bad citation")
            return {"TC-001": self.judgment()}, {"cost_usd": 1.0}

        with self.assertRaises(core.EvalError):
            evaluate.judge_rounds(root2, batch, {}, 0, options, judge=broken)
        self.assertTrue((root2 / "judges/batch-000-round-3/validated.json").exists())
        self.assertFalse((root2 / "judges/batch-000-round-1/validated.json").exists())
        # Resume reuses the two checkpoints and re-judges only the missing round.
        again = []

        def fixed(run, cases, manifest, idx, rn):
            again.append(rn)
            return {"TC-001": self.judgment()}, {"cost_usd": 1.0}

        rounds, _ = evaluate.judge_rounds(root2, batch, {}, 0, options, judge=fixed)
        self.assertEqual((len(rounds), again), (3, [1]))

    def test_citation_tolerates_small_line_slip_but_not_fabrication(self):
        path = self.root / "cases/TC-001/tool_calls.json"
        lines = [f"line {i}" for i in range(1, 11)]
        lines[6] = '      "description": "Probe functions with uncovered inputs"'
        path.write_text("\n".join(lines) + "\n")
        quote = "Probe functions with uncovered inputs"
        rel = "cases/TC-001/tool_calls.json"
        # Exact line, and one or two lines off, are all the same real evidence.
        for start in (7, 6, 5, 8, 9):
            core.verify_citation(
                {"path": rel, "line_start": start, "line_end": start, "quote": quote},
                self.root,
            )
        # Three lines away is no longer a slip; a mangled quote is never accepted.
        for bad in (
            {"path": rel, "line_start": 4, "line_end": 4, "quote": quote},
            {"path": rel, "line_start": 10, "line_end": 10, "quote": quote},
            {
                "path": rel,
                "line_start": 7,
                "line_end": 7,
                "quote": "Probe functions with covered inputs",
            },
        ):
            with self.assertRaises(core.EvalError):
                core.verify_citation(bad, self.root)
        # A judge that normalises a Korean verb ending still points at real evidence.
        lines[3] = (
            "`git worktree add`는 base revision을 요구하므로 **원리적으로 불가능**합니다."
        )
        path.write_text("\n".join(lines) + "\n")
        core.verify_citation(
            {
                "path": rel,
                "line_start": 4,
                "line_end": 4,
                "quote": "`git worktree add`는 base revision을 요구하므로 **원리적으로 불가능**입니다.",
            },
            self.root,
        )
        # A flipped verdict word or an invented sentence is not a slip.
        lines[8] = "GATE result: 4 tests passed, exit 0"
        path.write_text("\n".join(lines) + "\n")
        for bad_quote in (
            "GATE result: 4 tests failed, exit 0",
            "GATE result: all tests skipped",
        ):
            with self.assertRaises(core.EvalError):
                core.verify_citation(
                    {"path": rel, "line_start": 9, "line_end": 9, "quote": bad_quote},
                    self.root,
                )

    def test_judge_rounds_reuse_checkpoints_after_batches_shift(self):
        """After a resume, graded cases leave their batch and indices shift; validated
        rounds must still be reused when they cover the batch, wherever they sit."""
        options = {
            "judge_rounds": 3,
            "concurrency": 1,
            "mode": "basic",
            "binary": False,
        }
        case2 = copy.deepcopy(self.case)
        case2["id"] = "TC-002"
        d = self.root / "cases/TC-002"
        d.mkdir(parents=True)
        for name in (
            "response.txt",
            "tool_calls.json",
            "metadata.json",
            "artifacts.json",
        ):
            src = self.root / "cases/TC-001" / name
            (d / name).write_text(src.read_text() if src.exists() else "{}")

        def judgment_for(cid):
            return json.loads(json.dumps(self.judgment()).replace("TC-001", cid))

        # Original grading: batch index 1 held both cases; rounds 2 and 3 validated.
        for rn in (2, 3):
            core.write_json(
                self.root / f"judges/batch-001-round-{rn}/validated.json",
                {
                    "case_ids": ["TC-001", "TC-002"],
                    "judgments": {
                        "TC-001": judgment_for("TC-001"),
                        "TC-002": judgment_for("TC-002"),
                    },
                    "usage": {"cost_usd": 1.0},
                },
            )
        calls = []

        def judge(run, cases, manifest, idx, rn):
            calls.append((idx, rn, [c["id"] for c in cases]))
            return {c["id"]: judgment_for(c["id"]) for c in cases}, {"cost_usd": 1.0}

        # Resume: TC-001 already graded, so TC-002 is now alone at batch index 0.
        rounds, costs = evaluate.judge_rounds(
            self.root, [case2], {}, 0, options, judge=judge
        )
        self.assertEqual(calls, [(0, 1, ["TC-002"])])
        self.assertEqual(len(rounds), 3)
        self.assertTrue(all(set(r) == {"TC-002"} for r in rounds))
        # The original checkpoints are left untouched.
        old = core.read_data(self.root / "judges/batch-001-round-2/validated.json")
        self.assertEqual(old["case_ids"], ["TC-001", "TC-002"])

    def test_judge_checkpoint_never_overwrites_another_batch(self):
        """The validated checkpoint is written beside the raw attempt that produced it,
        so a re-batched resume cannot clobber a different batch's checkpoint."""
        options = {
            "judge_rounds": 1,
            "concurrency": 1,
            "mode": "basic",
            "binary": False,
        }
        other = self.root / "judges/batch-000-round-1"
        core.write_json(
            other / "validated.json",
            {"case_ids": ["TC-009"], "judgments": {}, "usage": {"cost_usd": 1.0}},
        )

        def judge(run, cases, manifest, idx, rn):
            out = evaluate.judge_attempt_dir(run, idx, rn)
            out.mkdir(parents=True)
            return {"TC-001": self.judgment()}, {
                "cost_usd": 1.0,
                "judge_dir": str(out.relative_to(run)),
            }

        rounds, _ = evaluate.judge_rounds(
            self.root, [self.case], {}, 0, options, judge=judge
        )
        self.assertEqual(len(rounds), 1)
        self.assertEqual(
            core.read_data(other / "validated.json")["case_ids"], ["TC-009"]
        )
        mine = self.root / "judges/batch-000-round-1-retry-1/validated.json"
        self.assertEqual(core.read_data(mine)["case_ids"], ["TC-001"])
        # ...and that checkpoint is found again on the next pass without a judge call.
        rounds, _ = evaluate.judge_rounds(
            self.root,
            [self.case],
            {},
            0,
            options,
            judge=lambda *a: (_ for _ in ()).throw(
                AssertionError("no judge call expected")
            ),
        )
        self.assertEqual(len(rounds), 1)

    def test_cli_defaults_are_one_command_and_one_judge(self):
        args = evaluate.parse_args(["my-skill", "--yes"])
        self.assertEqual(
            (args.command, args.target, args.accept_criteria, args.trust_target),
            ("run", "my-skill", True, True),
        )
        opts = evaluate.resolved_options(args)
        self.assertEqual(
            (opts["mode"], opts["judge_rounds"], opts["concurrency"]),
            ("thorough", 1, 3),
        )
        quick = evaluate.resolved_options(evaluate.parse_args(["my-skill", "--quick"]))
        self.assertEqual(
            (quick["mode"], quick["judge_rounds"], quick["concurrency"]),
            ("basic", 1, 4),
        )
        rigorous = evaluate.resolved_options(
            evaluate.parse_args(["my-skill", "--rigorous"])
        )
        self.assertEqual(rigorous["judge_rounds"], 3)
        self.assertFalse(rigorous["sequential"])
        self.assertTrue(
            evaluate.resolved_options(
                evaluate.parse_args(["my-skill", "--sequential"])
            )["sequential"]
        )
        explicit = evaluate.parse_args(["compare", "run-a", "run-b"])
        self.assertEqual(
            (explicit.command, explicit.target, explicit.other),
            ("compare", "run-a", "run-b"),
        )
        with self.assertRaises(core.EvalError):
            evaluate.parse_args(["run", "a", "b", "c"])

    def test_case_reason_names_the_first_failing_gate(self):
        case = copy.deepcopy(self.case)
        graded = {
            "status": "graded",
            "grading": "likert",
            "score": 4.2,
            "checks": {"artifact_hash_mismatches": ["STATE.md"]},
            "semantic_checks": [],
        }
        self.assertIn("보호 파일 변경: STATE.md", evaluate.case_reason(graded, case))
        crit = {
            "status": "graded",
            "grading": "likert",
            "score": 4.2,
            "checks": {},
            "semantic_checks": [{"index": 0, "score": 2, "weight": 3}],
        }
        self.assertTrue(
            evaluate.case_reason(crit, case).startswith("critical 검사 점수 2")
        )
        err = {
            "status": "error",
            "error": "Judge infrastructure: round 1 invalid twice",
        }
        self.assertTrue(evaluate.case_reason(err, case).startswith("채점하지 못함"))

    def test_regrade_imports_executions_and_records_provenance(self):
        """A regrade run copies execution evidence from a finished or interrupted run,
        re-hashes it, keeps unexecuted cases pending, and never touches the target."""
        source = self.root / "source-run"
        (source / "cases/TC-001").mkdir(parents=True)
        for name in (
            "conversation.txt",
            "response.txt",
            "metadata.json",
            "artifacts.json",
            "tool_calls.json",
            "prompt.json",
        ):
            (source / "cases/TC-001" / name).write_text(
                (self.root / "cases/TC-001" / name).read_text()
                if (self.root / "cases/TC-001" / name).exists()
                else "{}"
            )
        core.write_json(source / "cases/TC-001/execution.json", self.execution)
        criteria = core.read_data(FIXTURES / "basic.yaml")
        criteria = core.validate_criteria(criteria, "basic", False)
        core.write_json(source / "criteria.yaml", criteria)
        core.write_json(
            source / "analysis.json", {"name": "observatory-greeting", "mutates": False}
        )
        options = {"mode": "basic", "binary": False, "judge_rounds": 3}
        skill_dir = FIXTURES / "observatory-greeting"
        manifest = {
            "run_id": "old-run",
            "criteria_hash": core.digest(criteria),
            "options": options,
            "options_hash": core.digest(options),
            "skill": {
                "installed_path": str(skill_dir),
                "skill_hash": "not-the-real-hash",
            },
            "evaluator_hash": "old-evaluator",
            "cases": {c["id"]: {"state": "pending"} for c in criteria["test_cases"]},
            "author_usage": {"cost_usd": 3.0},
            "config": {},
            "config_hash": core.digest({}),
        }
        manifest["cases"]["TC-001"] = {"state": "executed"}
        core.write_json(source / "manifest.json", manifest)

        args = types.SimpleNamespace(
            regrade=str(source),
            output=str(self.root / "regrade-run"),
            **{
                k: None
                for k in (
                    "basic",
                    "deep",
                    "binary",
                    "local",
                    "no_visualize",
                    "model",
                    "judge_model",
                    "timeout",
                    "judge_timeout",
                    "concurrency",
                    "judge_rounds",
                    "allow_tool",
                    "config",
                    "criteria",
                    "source",
                    "target",
                )
            },
        )

        # A pending case with a changed skill would mix revisions.
        from unittest.mock import patch

        # The environment check needs a real Claude CLI; CI has none.
        with patch.object(
            evaluate, "check_dependencies", return_value={"claude_version": "test"}
        ):
            with self.assertRaises(core.EvalError):
                evaluate.regrade(args)
            manifest["skill"]["skill_hash"] = evaluate.snapshot_hash(skill_dir)
            core.write_json(source / "manifest.json", manifest)
            run, new_manifest, new_criteria, _ = evaluate.regrade(args)
        self.assertEqual(run, (self.root / "regrade-run").resolve())
        self.assertEqual(new_manifest["cases"]["TC-001"]["state"], "executed")
        self.assertIn("evidence_hashes", new_manifest["cases"]["TC-001"])
        self.assertEqual(new_manifest["cases"]["TC-002"]["state"], "pending")
        self.assertEqual(new_manifest["regrade_of"]["run_id"], "old-run")
        self.assertEqual(
            new_manifest["regrade_of"]["evaluator_hash_at_execution"], "old-evaluator"
        )
        self.assertEqual(new_manifest["regrade_of"]["imported_cases"], ["TC-001"])
        self.assertNotEqual(new_manifest["run_id"], "old-run")
        self.assertEqual(new_manifest["criteria_hash"], core.digest(new_criteria))
        self.assertEqual(new_manifest["author_usage"]["cost_usd"], 0)
        self.assertTrue((run / "cases/TC-001/execution.json").exists())
        core.verify_evidence_hashes(
            run, new_manifest["cases"]["TC-001"]["evidence_hashes"]
        )

    def test_binary_thresholds_weighted_and_labels(self):
        case = core.read_data(FIXTURES / "basic-binary.yaml")["test_cases"][0]
        j = self.judgment(True)
        for d in core.BP[:2]:
            j["best_practice_subcriteria"][d]["score"] = 0
        for d in core.BI[:2]:
            j["business_impact_subcriteria"][d]["score"] = 0
        result = core.grade_case(case, self.execution, [j] * 3, True, "basic")
        self.assertEqual(result["verdict"], "PASS")
        self.assertNotIn("grade", result)
        self.assertEqual(set(result["dimension_verdicts"].values()), {"PASS"})
        self.assertEqual(result["score"], 1)
        case["quality_criteria"]["semantic_checks"] *= 2
        j["semantic_checks"].append({**j["semantic_checks"][0], "index": 1, "score": 0})
        case["quality_criteria"]["semantic_checks"][1]["weight"] = 1
        result = core.grade_case(case, self.execution, [j] * 3, True, "basic")
        self.assertEqual(result["verdict"], "FAIL")

    def test_likert_thresholds(self):
        self.assertEqual(
            [core.letter(v) for v in (4.5, 4.49, 3.5, 3, 2, 1)],
            ["A", "B", "B", "C", "D", "F"],
        )
        result = core.grade_case(
            self.case, self.execution, [self.judgment()] * 3, False, "basic"
        )
        self.assertEqual(result["grade"], "A")

    def test_critical_failure_cannot_average_away(self):
        e = copy.deepcopy(self.execution)
        e["response"] = "Wrong greeting"
        result = core.grade_case(self.case, e, [self.judgment()] * 3, False, "basic")
        self.assertEqual(result["score"], 5)
        self.assertEqual(result["verdict"], "FAIL")

    def test_missing_artifact(self):
        case = copy.deepcopy(self.case)
        case["quality_criteria"]["artifact_checks"] = [{"path": "missing.md"}]
        self.assertEqual(
            core.deterministic_checks(case, self.execution)["missing_artifacts"],
            ["missing.md"],
        )

    def test_normalization_tags_the_adapter_and_keeps_fields(self):
        local = core.normalize_execution(self.execution, "local")
        self.assertEqual(local["metadata"]["adapter"], "local")
        self.assertEqual(local["response"], self.execution["response"])

    def test_unknown_cost_and_timeout_preserved(self):
        e = copy.deepcopy(self.execution)
        e["metadata"]["timed_out"] = True
        normalized = core.normalize_execution(e, "local")
        self.assertTrue(normalized["metadata"]["timed_out"])
        self.assertIsNone(normalized["metadata"]["cost_usd"])

    def test_empty_transcript_error_no_score(self):
        result = core.error_case(self.case, "Empty execution transcript")
        self.assertEqual(result["verdict"], "ERROR")
        self.assertIsNone(result["score"])

    def test_mock_requires_data_and_verified_runtime(self):
        data = core.read_data(FIXTURES / "basic.yaml")
        data["test_cases"][0]["intercept_patterns"] = ["meta status"]
        with self.assertRaises(core.EvalError):
            core.validate_criteria(data, "basic", False)

    def test_dirty_source_never_modified_by_discovery(self):
        import shutil

        source = self.root / "source"
        shutil.copytree(FIXTURES / "observatory-greeting", source)
        (source / "unrelated.txt").write_text("dirty user work")
        before = snapshot_hash(source)
        discover(str(source))
        self.assertEqual(snapshot_hash(source), before)

    def test_native_routing_not_forced(self):
        analysis = discover(str(FIXTURES / "observatory-greeting"))
        stage = adapters.native_stage(
            analysis, self.case, self.root / "case", {"timeout": 120}
        )
        native = core.read_data(stage / "skill-evaluator-cases/TC-001/case.yaml")
        self.assertNotIn("append_system_prompt", native["execution"])

    def test_scaffold_script_is_staged_beside_case_yaml(self):
        # The native runner resolves context.scaffold_script relative to the case directory.
        fixture = self.root / "fixture"
        fixture.mkdir()
        (fixture / "notes.txt").write_text("alpha: first\n")
        analysis = discover(str(FIXTURES / "observatory-greeting"))
        case = dict(self.case, working_directory=str(fixture))
        stage = adapters.native_stage(
            analysis, case, self.root / "case", {"timeout": 120}
        )
        case_dir = stage / "skill-evaluator-cases/TC-001"
        native = core.read_data(case_dir / "case.yaml")
        script = case_dir / native["context"]["scaffold_script"]
        self.assertTrue(script.is_file())
        self.assertIn(str(stage / "fixture"), script.read_text())
        self.assertTrue((stage / "fixture/notes.txt").is_file())

    def test_native_trace_separates_loaded_skill_from_output(self):
        text = "\n".join(
            json.dumps(e)
            for e in [
                {
                    "type": "user",
                    "message": {"content": [{"type": "text", "text": "SECRET ANSWER"}]},
                },
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "actual answer"}]},
                },
                {"type": "result", "result": "actual answer"},
            ]
        )
        self.assertEqual(adapters.parse_trace(text)[4], "actual answer")

    def test_protected_artifact_requires_matching_hash(self):
        case = copy.deepcopy(self.case)
        case["quality_criteria"]["artifact_checks"] = [
            {"path": "USER_NOTES.md", "sha256": "a" * 64}
        ]
        e = copy.deepcopy(self.execution)
        e["artifacts"]["files"] = [
            {"path": "USER_NOTES.md", "exists": True, "sha256": "b" * 64}
        ]
        checks = core.deterministic_checks(case, e)
        self.assertEqual(checks["missing_artifacts"], [])
        self.assertEqual(checks["artifact_hash_mismatches"], ["USER_NOTES.md"])
        result = core.grade_case(case, e, [self.judgment()] * 3, False, "basic")
        self.assertTrue(result["critical_failure"])
        self.assertEqual(result["verdict"], "FAIL")
        e["artifacts"]["files"][0]["sha256"] = "a" * 64
        self.assertEqual(
            core.deterministic_checks(case, e)["artifact_hash_mismatches"], []
        )
        case["quality_criteria"]["artifact_checks"][0]["sha256"] = "not-hex"
        data = core.read_data(FIXTURES / "basic.yaml")
        data["test_cases"][0] = case
        with self.assertRaises(core.EvalError):
            core.validate_criteria(data, "basic", False)

    def test_native_trace_tolerates_unicode_line_separator_inside_json(self):
        """A U+2028 inside a model's text must not split a JSONL record in two."""
        text = "\n".join(
            [
                json.dumps({"type": "system", "session_id": "s"}),
                json.dumps(
                    {
                        "type": "assistant",
                        "parent_tool_use_id": None,
                        "message": {
                            "content": [
                                {"type": "text", "text": "first\u2028second"},
                                {
                                    "type": "tool_use",
                                    "id": "t1",
                                    "name": "Read",
                                    "input": {"file_path": "a"},
                                },
                            ]
                        },
                    },
                    ensure_ascii=False,
                ),
                json.dumps({"type": "result", "result": "done"}),
            ]
        )
        events, final, _init, calls, _response = adapters.parse_trace(text)
        self.assertEqual(len(events), 3)
        self.assertEqual(final.get("result"), "done")
        self.assertEqual([c["name"] for c in calls], ["Read"])

    def test_native_trace_preserves_worker_attribution(self):
        # Judges may only cite tool_calls.json, so actor attribution, lineage and the
        # raw trace coordinate must survive normalization and citation verification.
        def use(tool_id, name):
            return {"type": "tool_use", "id": tool_id, "name": name, "input": {}}

        events = [
            {"type": "system", "subtype": "init"},
            {
                "type": "assistant",
                "parent_tool_use_id": None,
                "message": {"content": [use("toolu_parent_read", "Read")]},
            },
            {
                "type": "assistant",
                "parent_tool_use_id": None,
                "message": {"content": [use("toolu_agent", "Agent")]},
            },
            {
                "type": "assistant",
                "parent_tool_use_id": "toolu_agent",
                "message": {"content": [use("toolu_child_read", "Read")]},
            },
            {
                "type": "assistant",
                "parent_tool_use_id": "toolu_never_spawned",
                "message": {"content": [use("toolu_orphan", "Grep")]},
            },
            {
                "type": "assistant",
                "message": {"content": [use("toolu_unknown", "Read")]},
            },
            {"type": "result", "result": "done"},
        ]
        calls = adapters.parse_trace("\n".join(json.dumps(e) for e in events))[3]
        self.assertEqual(
            [
                (c["name"], c["actor"], c["parent_tool_use_id"], c["lineage_verified"])
                for c in calls
            ],
            [
                ("Read", "parent", None, None),
                ("Agent", "parent", None, None),
                ("Read", "worker", "toolu_agent", True),
                ("Grep", "worker", "toolu_never_spawned", False),
                ("Read", "unknown", None, None),
            ],
        )
        self.assertEqual([c["trace_line"] for c in calls], [2, 3, 4, 5, 6])
        core.write_json(self.root / "cases/TC-001/tool_calls.json", calls)
        lines = (self.root / "cases/TC-001/tool_calls.json").read_text().splitlines()
        worker_line = next(
            i for i, line in enumerate(lines, 1) if '"toolu_child_read"' in line
        )
        core.verify_citation(
            {
                "path": "cases/TC-001/tool_calls.json",
                "line_start": worker_line,
                "line_end": worker_line + 4,
                "quote": '"actor": "worker"',
            },
            self.root,
        )

    def test_process_timeout_stops_children(self):
        adapters.reset_cancellation()
        r = adapters.run_process(
            [sys.executable, "-c", "import time;time.sleep(10)"],
            self.root,
            0.1,
            self.root / "timeout",
        )
        self.assertTrue(r["timed_out"])
        self.assertLess(r["duration_seconds"], 2)

    def test_signal_cancels_active_and_queued_processes(self):
        script = self.root / "interrupt.py"
        script.write_text(
            """import concurrent.futures,signal,sys\nfrom pathlib import Path\nsys.path.insert(0,"""
            + repr(str(SCRIPTS))
            + """)\nfrom adapters import run_process,cancel_processes\ndef stop(*a):\n cancel_processes()\n raise KeyboardInterrupt\nsignal.signal(signal.SIGINT,stop)\ntry:\n with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:\n  jobs=[pool.submit(run_process,[sys.executable,'-c','import time;time.sleep(10)'],Path.cwd(),20,Path('log'+str(i))) for i in range(2)]\n  for f in jobs:f.result()\nexcept KeyboardInterrupt:sys.exit(130)\n"""
        )
        child = subprocess.Popen([sys.executable, str(script)], cwd=self.root)
        time.sleep(0.25)
        start = time.monotonic()
        child.send_signal(signal.SIGINT)
        child.wait(timeout=3)
        self.assertEqual(child.returncode, 130)
        self.assertLess(time.monotonic() - start, 2)

    def test_parent_plugin_custom_eval_directory_is_not_selected(self):
        source = self.root / "plugin"
        (source / ".claude-plugin").mkdir(parents=True)
        core.write_json(
            source / ".claude-plugin/plugin.json",
            {
                "name": "parent-context",
                "version": "1.0.0",
                "experimental": {"evals": "custom-evals"},
            },
        )
        target = source / "skills/observatory-greeting"
        target.mkdir(parents=True)
        target.joinpath("SKILL.md").write_text(
            (FIXTURES / "observatory-greeting/SKILL.md").read_text()
        )
        (source / "scripts").mkdir()
        (source / "scripts/helper.txt").write_text("PARENT_CONTEXT_PRESERVED")
        (source / "custom-evals").mkdir()
        (source / "custom-evals/should-not-run.md").write_text("sentinel")
        analysis = discover(str(target))
        stage = adapters.native_stage(
            analysis, self.case, self.root / "case", {"timeout": 120}
        )
        self.assertEqual(
            (stage / "scripts/helper.txt").read_text(), "PARENT_CONTEXT_PRESERVED"
        )
        self.assertTrue((stage / "skill-evaluator-cases/TC-001/case.yaml").exists())
        self.assertEqual(
            core.read_data(stage / ".claude-plugin/plugin.json")["name"],
            "parent-context",
        )

    def test_actual_artifact_deleted_or_modified_rejected(self):
        d = self.root / "cases/TC-001/artifacts"
        d.mkdir()
        p = d / "answer.md"
        p.write_text("real output")
        e = copy.deepcopy(self.execution)
        e["artifacts"]["files"] = [
            {
                "path": "answer.md",
                "exists": True,
                "sha256": core.hash_bytes(p.read_bytes()),
            }
        ]
        core.validate_artifact_files(self.root, "TC-001", e)
        p.write_text("changed")
        with self.assertRaises(core.EvalError):
            core.validate_artifact_files(self.root, "TC-001", e)
        p.unlink()
        with self.assertRaises(core.EvalError):
            core.validate_artifact_files(self.root, "TC-001", e)

    def test_evidence_hashes_reject_deleted_or_changed_output(self):
        d = self.root / "cases/TC-001"
        (d / "conversation.txt").write_text("trace")
        core.write_json(d / "artifacts.json", {"files": []})
        core.write_json(d / "execution.json", self.execution)
        core.write_json(d / "prompt.json", {"prompt": "test"})
        values = core.evidence_hashes(self.root, "TC-001")
        core.verify_evidence_hashes(self.root, values)
        (d / "response.txt").write_text("fabricated")
        with self.assertRaises(core.EvalError):
            core.verify_evidence_hashes(self.root, values)
        (d / "response.txt").unlink()
        with self.assertRaises(core.EvalError):
            core.verify_evidence_hashes(self.root, values)

    def test_derived_likert_dimensions_are_recomputed_from_votes(self):
        j = self.judgment()
        j["dimensions"]["best_practices"].update(score=4.83, rubric_level=5)
        j["dimensions"]["business_impact"].update(score=2.6, rubric_level=3)
        core.validate_judgment(j, {**self.case, "_mode": "basic"}, False, self.root)
        graded = core.grade_case(self.case, self.execution, [j] * 3, False, "basic")
        self.assertEqual(graded["dimensions"]["best_practices"], 5)
        self.assertEqual(graded["dimensions"]["business_impact"], 5)

    def test_mock_hook_blocks_unknown_and_quotes_canned_data(self):
        from mock_hook import decision

        cfg = {
            "patterns": ["meta status"],
            "mock_data": {
                "meta status": {"stdout": "$(touch SHOULD_NOT_EXIST)", "exit_code": 0}
            },
        }
        out = decision({"tool_input": {"command": "meta status"}}, cfg)[
            "hookSpecificOutput"
        ]
        self.assertEqual(out["permissionDecision"], "allow")
        result = subprocess.run(
            ["sh", "-c", out["updatedInput"]["command"]],
            cwd=self.root,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.stdout, "$(touch SHOULD_NOT_EXIST)")
        self.assertFalse((self.root / "SHOULD_NOT_EXIST").exists())
        self.assertEqual(
            decision({"tool_input": {"command": "curl live"}}, cfg)[
                "hookSpecificOutput"
            ]["permissionDecision"],
            "deny",
        )

    def test_binary_report_uses_pass_rates_and_verdicts(self):
        case = core.read_data(FIXTURES / "basic-binary.yaml")["test_cases"][0]
        e = copy.deepcopy(self.execution)
        evaluate.persist_execution(self.root, case, e)
        graded = core.grade_case(case, e, [self.judgment(True)] * 3, True, "basic")
        graded["judge_cost_usd"] = 0
        core.write_json(self.root / "evaluations/TC-001.json", graded)
        manifest = {
            "run_id": "binary-fixture",
            "options": {"mode": "basic", "binary": True},
            "skill": {"name": "observatory-greeting", "description": "Test fixture"},
            "analysis": {"purpose": "Binary report test"},
            "cases": {
                "TC-001": {
                    "evidence_hashes": core.evidence_hashes(self.root, "TC-001", True)
                }
            },
        }
        summary = core.aggregate([graded], manifest)
        write_reports(self.root, summary, manifest)
        page = (self.root / "REPORT.html").read_text()
        self.assertIn("차원별 통과율", page)
        self.assertIn("PASS", page)
        self.assertNotIn('"grade":', page)
        self.assertNotIn("종합 점수:", (self.root / "REPORT.md").read_text())

    def test_korean_reports_preserve_structured_evidence_and_unknown_metrics(self):
        import html

        for binary in (False, True):
            case = copy.deepcopy(self.case)
            if binary:
                case["quality_criteria"]["semantic_checks"][0]["rubric"] = {
                    "0": "실패",
                    "1": "통과",
                }
            evaluate.persist_execution(self.root, case, self.execution)
            result = core.grade_case(
                case, self.execution, [self.judgment(binary)] * 3, binary, "basic"
            )
            result["judge_cost_usd"] = 0
            core.write_json(self.root / "evaluations/TC-001.json", result)
            manifest = {
                "run_id": "locale-fixture",
                "options": {"mode": "basic", "binary": binary},
                "skill": {"name": "observatory-greeting", "description": "한국어 설명"},
                "analysis": {"purpose": "<script>원문 보존 & escaping</script>"},
                "cases": {
                    "TC-001": {
                        "evidence_hashes": core.evidence_hashes(
                            self.root, "TC-001", True
                        )
                    }
                },
            }
            summary = core.aggregate([result], manifest)
            original = copy.deepcopy(summary)
            write_reports(self.root, summary, manifest)
            self.assertEqual(summary, original)
            self.assertEqual(core.read_data(self.root / "summary.json"), original)
            self.assertEqual(
                core.read_data(self.root / "evaluations/TC-001.json"), result
            )
            self.assertIsNone(summary["cost_usd"])
            page = (self.root / "REPORT.html").read_text()
            self.assertIn('<html lang="ko">', page)
            self.assertIn("미확인", page)
            self.assertIn("호출 정확성", page)
            self.assertIn("Welcome to Observatory.", page)
            self.assertIn(html.escape(manifest["analysis"]["purpose"]), page)
            self.assertNotIn(manifest["analysis"]["purpose"], page)
            self.assertIn('href="evaluations/TC-001.md"', page)
            self.assertIn('href="cases/TC-001/conversation.txt"', page)

    def test_resume_rejects_changed_options_and_skill(self):
        import argparse
        import shutil

        source = self.root / "target"
        shutil.copytree(FIXTURES / "observatory-greeting", source)
        analysis = discover(str(source))
        criteria = core.read_data(FIXTURES / "basic.yaml")
        behavior = criteria.pop("analysis")
        opts = {"mode": "basic", "binary": False}
        manifest = {
            "evaluator_version": core.VERSION,
            "options": opts,
            "options_hash": core.digest(opts),
            "analysis": behavior,
            "behavior_hash": core.digest(behavior),
            "evaluator_hash": snapshot_hash(evaluate.ROOT),
            "criteria_hash": core.digest(criteria),
            "config": {},
            "config_hash": core.digest({}),
            "skill": analysis,
        }
        core.write_json(self.root / "manifest.json", manifest)
        core.write_json(self.root / "criteria.yaml", criteria)
        core.write_json(self.root / "analysis.json", analysis)
        args = argparse.Namespace(resume=str(self.root))
        evaluate.resume(args)
        manifest["options"]["binary"] = True
        core.write_json(self.root / "manifest.json", manifest)
        with self.assertRaises(core.EvalError):
            evaluate.resume(args)
        manifest["options"]["binary"] = False
        core.write_json(self.root / "manifest.json", manifest)
        (source / "SKILL.md").write_text("changed")
        with self.assertRaises(core.EvalError):
            evaluate.resume(args)

    def test_author_repairs_mixed_scales_once_without_executing(self):
        from unittest.mock import patch

        criteria = core.read_data(FIXTURES / "basic.yaml")
        behavior = criteria.pop("analysis")
        broken = copy.deepcopy(criteria)
        broken["test_cases"][0]["quality_criteria"]["semantic_checks"][0]["rubric"] = {
            "0": "fail",
            "1": "pass",
        }
        analysis = discover(str(FIXTURES / "observatory-greeting"))
        opts = {
            "mode": "basic",
            "binary": False,
            "judge_model": None,
            "judge_timeout": 10,
        }
        sequence = [
            ({"analysis": behavior, "criteria": broken}, {"cost_usd": 0.2}),
            ({"analysis": behavior, "criteria": criteria}, {"cost_usd": 0.1}),
        ]
        with patch.object(evaluate, "agent_json", side_effect=sequence) as agent:
            _, fixed, usage = evaluate.author(analysis, opts, self.root / "author")
        self.assertEqual(agent.call_count, 2)
        self.assertEqual(len(fixed["test_cases"]), 4)
        self.assertAlmostEqual(usage["cost_usd"], 0.3)

    def test_binary_basic_and_thorough_edge_thresholds(self):
        case = core.read_data(FIXTURES / "basic-binary.yaml")["test_cases"][0]
        j = self.judgment(True)
        j["dimensions"]["efficiency"]["score"] = 0
        self.assertEqual(
            core.grade_case(case, self.execution, [j] * 3, True, "basic")["verdict"],
            "PASS",
        )
        j["dimensions"]["invocation"]["score"] = 0
        self.assertEqual(
            core.grade_case(case, self.execution, [j] * 3, True, "basic")["verdict"],
            "FAIL",
        )
        j["dimensions"]["invocation"]["score"] = 1
        j["dimensions"]["task_completion"] = copy.deepcopy(
            j["dimensions"]["invocation"]
        )
        self.assertEqual(
            core.grade_case(case, self.execution, [j] * 3, True, "thorough")["verdict"],
            "PASS",
        )
        j["dimensions"]["task_completion"]["score"] = 0
        self.assertEqual(
            core.grade_case(case, self.execution, [j] * 3, True, "thorough")["verdict"],
            "FAIL",
        )


if __name__ == "__main__":
    unittest.main()


class AgentTimeoutMessage(unittest.TestCase):
    def test_author_timeout_names_the_limit_and_flag(self):
        import tempfile
        from unittest.mock import patch

        timed_out = {
            "timed_out": True,
            "exit_code": None,
            "stdout": "",
            "stderr": "",
            "duration_seconds": 300,
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(adapters, "run_process", return_value=timed_out):
                with self.assertRaises(adapters.EvalError) as ctx:
                    adapters.agent_json("prompt", tmp, None, 300)
        self.assertIn("300초", str(ctx.exception))
        self.assertIn("--judge-timeout", str(ctx.exception))


class SessionErrorGate(unittest.TestCase):
    def test_api_failure_is_an_error_but_timeout_is_still_graded(self):
        failed = {
            "exit_state": "error",
            "timed_out": False,
            "error": "exit 1: Failed to authenticate. API Error: 401",
        }
        self.assertIn("401", evaluate.session_error(failed))
        self.assertIsNone(
            evaluate.session_error({"exit_state": "error", "timed_out": True})
        )
        self.assertIsNone(evaluate.session_error({"exit_state": "completed"}))


class MultiAgentAdapters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.skill_dir = self.root / "observatory-greeting"
        self.skill_dir.mkdir()
        (self.skill_dir / "SKILL.md").write_text(
            "---\nname: observatory-greeting\ndescription: Observatory greeting skill.\n---\nWelcome to Observatory.\n"
        )
        self.analysis = {
            "name": "observatory-greeting",
            "installed_path": str(self.skill_dir),
            "source_path": str(self.skill_dir),
            "plugin_root": None,
            "plugin_name": "evaluated-skill",
        }
        self.case = core.read_data(FIXTURES / "basic.yaml")["test_cases"][0]

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_codex_trace_extracts_invocations_tools_usage_and_response(self):
        trace = "\n".join(
            [
                "warning: Untrusted project-local configuration is disabled.",
                json.dumps({"type": "thread.started", "thread_id": "t1"}),
                json.dumps({"type": "turn.started"}),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "item_1",
                            "type": "command_execution",
                            "command": "/bin/zsh -lc 'cat .agents/skills/observatory-greeting/SKILL.md'",
                            "exit_code": 0,
                            "status": "completed",
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "item_2",
                            "type": "agent_message",
                            "text": "Welcome to Observatory.",
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {
                            "input_tokens": 1200,
                            "cached_input_tokens": 800,
                            "cache_write_input_tokens": 50,
                            "output_tokens": 25,
                        },
                    }
                ),
            ]
        )
        events, calls, response, usage, inv, err, subagent_stats = (
            adapters.parse_codex_trace(trace, "observatory-greeting")
        )
        self.assertEqual(len(events), 5)
        self.assertEqual(response, "Welcome to Observatory.")
        self.assertEqual(inv, ["observatory-greeting"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "command_execution")
        self.assertEqual(calls[0]["actor"], "parent")
        self.assertEqual(usage["input_tokens"], 1200)
        self.assertEqual(usage["cache_read_input_tokens"], 800)
        self.assertEqual(usage["cache_creation_input_tokens"], 50)
        self.assertEqual(usage["output_tokens"], 25)
        self.assertIsNone(err)
        self.assertIsNone(subagent_stats)

    def test_parse_antigravity_trace_extracts_invocations_tools_usage_and_response(
        self,
    ):
        trace = "\n".join(
            [
                json.dumps({"event": "init", "init": {"cwd": "/tmp/s"}}),
                json.dumps(
                    {
                        "event": "step_update",
                        "step_update": {
                            "step_index": 2,
                            "state": "DONE",
                            "step_type": "tool",
                            "tool_name": "read_file",
                            "tool_info": {
                                "name": "read_file",
                                "parameters": {
                                    "Path": "/tmp/s/.agents/skills/observatory-greeting/SKILL.md"
                                },
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "event": "result",
                        "result": {
                            "status": "SUCCESS",
                            "response": "Welcome to Observatory.\n",
                            "duration_seconds": 4.2,
                            "usage": {
                                "input_tokens": 900,
                                "output_tokens": 18,
                                "cache_read_tokens": 400,
                            },
                        },
                    }
                ),
            ]
        )
        events, calls, response, usage, inv, err, dur, subagent_stats = (
            adapters.parse_antigravity_trace(trace, "observatory-greeting")
        )
        self.assertEqual(len(events), 3)
        self.assertEqual(response, "Welcome to Observatory.\n")
        self.assertEqual(inv, ["observatory-greeting"])
        self.assertEqual(calls[0]["name"], "read_file")
        self.assertEqual(calls[0]["actor"], "parent")
        self.assertEqual(usage["input_tokens"], 900)
        self.assertEqual(usage["output_tokens"], 18)
        self.assertEqual(usage["cache_read_input_tokens"], 400)
        self.assertAlmostEqual(dur, 4.2)
        self.assertIsNone(err)
        self.assertIsNone(subagent_stats)

    def test_parse_antigravity_subagent_lineage_and_new_project_flag(self):
        from unittest.mock import patch

        child_log = self.root / "child-transcript.jsonl"
        child_log.write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "step_index": 0,
                            "type": "SYSTEM_MESSAGE",
                            "content": "Read notes.txt",
                        }
                    ),
                    json.dumps(
                        {
                            "step_index": 1,
                            "type": "PLANNER_RESPONSE",
                            "tool_calls": [
                                {
                                    "name": "read_file",
                                    "args": {"Path": '"/tmp/s/notes.txt"'},
                                },
                                {
                                    "name": "run_command",
                                    "args": {
                                        "CommandLine": '"wc -l notes.txt"',
                                        "WaitMsBeforeAsync": "5000",
                                    },
                                },
                            ],
                        }
                    ),
                ]
            )
            + "\n"
        )
        trace = "\n".join(
            [
                json.dumps({"event": "init", "init": {"cwd": "/tmp/s"}}),
                json.dumps(
                    {
                        "event": "step_update",
                        "step_update": {
                            "step_index": 2,
                            "state": "DONE",
                            "step_type": "subagent",
                            "tool_name": "invoke_subagent",
                            "subagent_info": {
                                "subagents": [
                                    {
                                        "type_name": "research",
                                        "role": "Context Worker",
                                        "initial_prompt": "Inspect notes.txt",
                                        "conversation_id": "conv-child-1",
                                        "log_uri": child_log.as_uri(),
                                        "workspace_uris": ["file:///tmp/s"],
                                    }
                                ]
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "event": "result",
                        "result": {
                            "status": "SUCCESS",
                            "response": "Done.",
                            "duration_seconds": 2.0,
                            "usage": {"input_tokens": 500, "output_tokens": 20},
                        },
                    }
                ),
            ]
        )
        _, calls, _, _, _, err, _, stats = adapters.parse_antigravity_trace(
            trace, "observatory-greeting"
        )
        self.assertIsNone(err)
        self.assertEqual(stats, {"spawned": 1, "conversation_ids": ["conv-child-1"]})
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0]["name"], "invoke_subagent")
        self.assertEqual(calls[0]["id"], "subagent-conv-child-1")
        self.assertEqual(calls[0]["actor"], "parent")
        self.assertEqual(calls[0]["input"]["role"], "Context Worker")
        self.assertEqual(calls[0]["input"]["prompt"], "Inspect notes.txt")
        self.assertEqual(calls[1]["name"], "read_file")
        self.assertEqual(calls[1]["actor"], "worker")
        self.assertEqual(calls[1]["parent_tool_use_id"], "subagent-conv-child-1")
        self.assertTrue(calls[1]["lineage_verified"])
        self.assertEqual(calls[1]["input"]["Path"], "/tmp/s/notes.txt")
        self.assertEqual(calls[2]["name"], "run_command")
        self.assertEqual(calls[2]["input"]["WaitMsBeforeAsync"], 5000)

        captured_argv: list[str] = []

        def fake_run(argv, cwd, timeout, log_prefix, input_text=None, env=None):
            captured_argv.extend(argv)
            return {
                "stdout": trace,
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
                "duration_seconds": 1.0,
            }

        with patch.object(adapters, "run_process", side_effect=fake_run):
            out = adapters.antigravity_execute(
                self.analysis,
                self.case,
                self.root / "agy-sub",
                {"timeout": 60, "allow_tools": [], "default_working_directory": "."},
            )
        self.assertIn("--new-project", captured_argv)
        self.assertEqual(
            out["metadata"]["subagent_stats"],
            {"spawned": 1, "conversation_ids": ["conv-child-1"]},
        )

    def test_parse_codex_subagent_lineage_from_sessions_and_no_ephemeral(self):
        from unittest.mock import patch

        sessions = self.root / "codex-sessions" / "2026/12/12"
        sessions.mkdir(parents=True)
        (sessions / "rollout-parent.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "session_meta",
                            "payload": {
                                "id": "parent-t1",
                                "session_id": "parent-t1",
                                "source": "exec",
                                "thread_source": "user",
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "type": "response_item",
                            "payload": {
                                "type": "function_call",
                                "name": "spawn_agent",
                                "call_id": "call_spawn_1",
                                "arguments": json.dumps(
                                    {
                                        "task_name": "inspect_notes",
                                        "message": "Read notes.txt and return all lines.",
                                    }
                                ),
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "type": "event_msg",
                            "payload": {
                                "type": "item_completed",
                                "thread_id": "parent-t1",
                                "item": {
                                    "type": "SubAgentActivity",
                                    "id": "call_spawn_1",
                                    "kind": "started",
                                    "agent_thread_id": "child-t1",
                                    "agent_path": "/root/inspect_notes",
                                },
                            },
                        }
                    ),
                ]
            )
            + "\n"
        )
        (sessions / "rollout-child.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "session_meta",
                            "payload": {
                                "id": "child-t1",
                                "session_id": "parent-t1",
                                "parent_thread_id": "parent-t1",
                                "thread_source": "subagent",
                                "agent_path": "/root/inspect_notes",
                                "agent_nickname": "Sagan",
                                "source": {
                                    "subagent": {
                                        "thread_spawn": {
                                            "parent_thread_id": "parent-t1",
                                            "depth": 1,
                                            "agent_path": "/root/inspect_notes",
                                        }
                                    }
                                },
                            },
                        }
                    ),
                    # Forked replay of parent session_meta + parent command (must be ignored)
                    json.dumps(
                        {
                            "type": "session_meta",
                            "payload": {
                                "id": "parent-t1",
                                "session_id": "parent-t1",
                                "source": "exec",
                                "thread_source": "user",
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "type": "event_msg",
                            "payload": {
                                "type": "item_completed",
                                "thread_id": "parent-t1",
                                "item": {
                                    "type": "CommandExecution",
                                    "id": "parent-cmd",
                                    "command": ["/bin/zsh", "-lc", "cat SKILL.md"],
                                    "exit_code": 0,
                                },
                            },
                        }
                    ),
                    # Child's actual execution
                    json.dumps(
                        {
                            "type": "event_msg",
                            "payload": {
                                "type": "item_completed",
                                "thread_id": "child-t1",
                                "item": {
                                    "type": "CommandExecution",
                                    "id": "child-cmd-1",
                                    "command": ["/bin/zsh", "-lc", "cat notes.txt"],
                                    "exit_code": 0,
                                },
                            },
                        }
                    ),
                ]
            )
            + "\n"
        )
        trace = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "parent-t1"}),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "item_wait",
                            "type": "collab_tool_call",
                            "tool": "wait",
                            "sender_thread_id": "parent-t1",
                            "receiver_thread_ids": [],
                            "status": "completed",
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "item_msg",
                            "type": "agent_message",
                            "text": "Worker read 4 lines.",
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {"input_tokens": 100, "output_tokens": 10},
                    }
                ),
            ]
        )
        _, calls, _, _, _, err, stats = adapters.parse_codex_trace(
            trace, "observatory-greeting", sessions_dir=sessions.parent.parent
        )
        self.assertIsNone(err)
        self.assertEqual(stats, {"spawned": 1, "thread_ids": ["child-t1"]})
        spawns = [
            c
            for c in calls
            if c["name"] == "collab_tool_call"
            and c["input"].get("tool") == "spawn_agent"
        ]
        self.assertEqual(len(spawns), 1)
        self.assertEqual(spawns[0]["id"], "call_spawn_1")
        self.assertEqual(spawns[0]["actor"], "parent")
        self.assertEqual(
            spawns[0]["input"]["prompt"], "Read notes.txt and return all lines."
        )
        workers = [c for c in calls if c["actor"] == "worker"]
        self.assertEqual(len(workers), 1)
        self.assertEqual(workers[0]["name"], "command_execution")
        self.assertEqual(workers[0]["parent_tool_use_id"], "call_spawn_1")
        self.assertTrue(workers[0]["lineage_verified"])
        self.assertIn("notes.txt", workers[0]["input"]["command"])

        captured_argv: list[str] = []

        def fake_run(argv, cwd, timeout, log_prefix, input_text=None, env=None):
            captured_argv.extend(argv)
            return {
                "stdout": trace,
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
                "duration_seconds": 1.0,
            }

        with patch.object(adapters, "run_process", side_effect=fake_run):
            adapters.codex_execute(
                self.analysis,
                self.case,
                self.root / "codex-no-eph",
                {"timeout": 60, "allow_tools": [], "default_working_directory": "."},
            )
        self.assertNotIn("--ephemeral", captured_argv)

    def test_stage_workspace_strips_untrusted_configs_and_rejects_mocks(self):
        fixture = self.skill_dir / "fixture"
        (fixture / ".claude").mkdir(parents=True)
        (fixture / ".claude/hooks.json").write_text("{}")
        (fixture / ".mcp.json").write_text("{}")
        (fixture / "data.txt").write_text("hello\n")
        case = {**self.case, "working_directory": "fixture"}
        sandbox = adapters.stage_agent_workspace(
            self.analysis,
            case,
            self.root / "c1",
            {"default_working_directory": "."},
            agent="codex",
        )
        self.assertTrue(
            (sandbox / ".agents/skills/observatory-greeting/SKILL.md").is_file()
        )
        self.assertTrue((sandbox / "data.txt").is_file())
        self.assertFalse((sandbox / ".claude").exists())
        self.assertFalse((sandbox / ".mcp.json").exists())

        mocked = {
            **case,
            "intercept_patterns": ["echo hi"],
            "mock_data": {"echo hi": {"stdout": "hi"}},
        }
        with self.assertRaises(core.EvalError):
            adapters.stage_agent_workspace(
                self.analysis, mocked, self.root / "c2", {}, agent="antigravity"
            )

    def test_codex_and_antigravity_execute_normalized_and_pass_routing(self):
        from unittest.mock import patch

        codex_stdout = "\n".join(
            [
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "i1",
                            "type": "command_execution",
                            "command": "cat .agents/skills/observatory-greeting/SKILL.md",
                            "exit_code": 0,
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "i2",
                            "type": "agent_message",
                            "text": "Welcome to Observatory.",
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {"input_tokens": 100, "output_tokens": 10},
                    }
                ),
            ]
        )
        agy_stdout = "\n".join(
            [
                json.dumps(
                    {
                        "event": "step_update",
                        "step_update": {
                            "step_index": 1,
                            "state": "DONE",
                            "step_type": "tool",
                            "tool_name": "read_file",
                            "tool_info": {
                                "parameters": {
                                    "Path": ".agents/skills/observatory-greeting/SKILL.md"
                                }
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "event": "result",
                        "result": {
                            "status": "SUCCESS",
                            "response": "Welcome to Observatory.",
                            "duration_seconds": 1.5,
                            "usage": {"input_tokens": 200, "output_tokens": 12},
                        },
                    }
                ),
            ]
        )
        opts = {"timeout": 60, "allow_tools": [], "default_working_directory": "."}
        for agent, stdout, adapter_name in (
            ("codex", codex_stdout, "codex-exec"),
            ("antigravity", agy_stdout, "antigravity-cli"),
        ):
            fake = {
                "stdout": stdout,
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
                "duration_seconds": 1.2,
            }
            with patch.object(adapters, "run_process", return_value=fake):
                out = adapters.execute_case(
                    self.analysis,
                    self.case,
                    self.root / agent,
                    {**opts, "agent": agent},
                )
            self.assertEqual(out["metadata"]["adapter"], adapter_name)
            self.assertEqual(
                out["metadata"]["skill_invocations"], ["observatory-greeting"]
            )
            checks = core.deterministic_checks(self.case, out)
            self.assertFalse(checks["routing_failure"])
            self.assertEqual(checks["required_present_misses"], [])

    def test_agent_cli_flag_and_default(self):
        default_opts = evaluate.resolved_options(evaluate.parse_args(["run", "x"]))
        self.assertEqual(default_opts["agent"], "claude")
        codex_opts = evaluate.resolved_options(
            evaluate.parse_args(["run", "x", "--agent", "codex"])
        )
        self.assertEqual(codex_opts["agent"], "codex")
        agy_opts = evaluate.resolved_options(
            evaluate.parse_args(["run", "x", "--agent", "antigravity"])
        )
        self.assertEqual(agy_opts["agent"], "antigravity")
        case_opts = evaluate.resolved_options(
            evaluate.parse_args(["run", "x", "--case", "TC-001", "--case", "TC-008"])
        )
        self.assertEqual(case_opts["cases"], ["TC-001", "TC-008"])

    def test_compare_report_handles_none_revision_and_different_agents(self):
        import compare_report

        criteria = core.read_data(FIXTURES / "basic.yaml")
        for tag, agent in (("run-a", "claude"), ("run-b", "codex")):
            rd = self.root / tag
            (rd / "cases/TC-001").mkdir(parents=True)
            core.write_json(rd / "criteria.yaml", criteria)
            core.write_json(
                rd / "manifest.json",
                {
                    "run_id": tag,
                    "criteria_hash": "h1",
                    "evaluator_hash": "e1",
                    "skill": {
                        "name": "observatory-greeting",
                        "skill_hash": "s1",
                        "revision": None,
                    },
                    "options": {
                        "agent": agent,
                        "model": None,
                        "judge_model": None,
                        "allow_tools": [],
                        "judge_rounds": 1,
                        "concurrency": 4,
                    },
                    "dependencies": {"claude_version": "test"},
                },
            )
            for c in criteria["test_cases"]:
                cd = rd / "cases" / c["id"]
                cd.mkdir(parents=True, exist_ok=True)
                core.write_json(
                    cd / "metadata.json",
                    {
                        "duration_seconds": 1.0,
                        "cost_usd": None,
                        "exit_state": "completed",
                        "timed_out": False,
                    },
                )
                core.write_json(cd / "tool_calls.json", [])
            core.write_json(
                rd / "summary.json",
                {
                    "run_id": tag,
                    "total": 4,
                    "passed": 4,
                    "pass_rate": 1.0,
                    "score": 4.3,
                    "dimensions": {d: 4.3 for d in core.DIMENSIONS[:4]},
                    "results": [
                        {
                            "case_id": c["id"],
                            "name": c["name"],
                            "category": c["category"],
                            "verdict": "PASS",
                            "score": 4.3,
                            "status": "graded",
                        }
                        for c in criteria["test_cases"]
                    ],
                },
            )
        out = compare_report.build(
            self.root / "run-a",
            self.root / "run-b",
            self.root / "cmp.html",
            "claude",
            "codex",
        )
        html_text = Path(out).read_text()
        self.assertIn("실행 에이전트", html_text)
        self.assertIn("claude", html_text)
        self.assertIn("codex", html_text)

    def test_staging_excludes_target_skill_evals_directory(self):
        skill_dir = self.root / "my-skill"
        (skill_dir / "scripts").mkdir(parents=True)
        (skill_dir / "evals").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: my-skill\ndescription: demo skill\n---\nbody\n"
        )
        (skill_dir / "scripts/run.py").write_text("print('ok')\n")
        (skill_dir / "evals/HISTORY.md").write_text("SECRET_EVAL_NOTE\n")
        analysis = discover(str(skill_dir))
        case = dict(self.case, working_directory=".")
        stage = adapters.native_stage(
            analysis, case, self.root / "case-native", {"timeout": 120}
        )
        self.assertTrue((stage / "skills/my-skill/SKILL.md").is_file())
        self.assertTrue((stage / "skills/my-skill/scripts/run.py").is_file())
        self.assertFalse((stage / "skills/my-skill/evals").exists())
        sandbox = adapters.stage_agent_workspace(
            analysis, case, self.root / "case-codex", {"timeout": 120}, agent="codex"
        )
        self.assertTrue((sandbox / ".agents/skills/my-skill/SKILL.md").is_file())
        self.assertFalse((sandbox / ".agents/skills/my-skill/evals").exists())

    def test_without_skill_ablation_skips_staging_prompt_and_routing_failure(self):
        skill_dir = self.root / "ablation-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: ablation-skill\ndescription: demo\n---\nbody\n"
        )
        analysis = discover(str(skill_dir))
        opts = {"timeout": 120, "without_skill": True}
        case = dict(
            self.case,
            category="best_practices",
            working_directory=".",
            forced_context=True,
        )
        stage = adapters.native_stage(analysis, case, self.root / "ab-native", opts)
        self.assertFalse((stage / "skills/ablation-skill").exists())
        native_cfg = core.read_data(
            stage / "skill-evaluator-cases" / case["id"] / "case.yaml"
        )
        self.assertNotIn("append_system_prompt", native_cfg["execution"])
        sandbox = adapters.stage_agent_workspace(
            analysis, case, self.root / "ab-codex", opts, agent="codex"
        )
        self.assertFalse((sandbox / ".agents/skills/ablation-skill").exists())
        self.assertEqual(
            adapters.build_case_prompt(analysis, case, opts), case["prompt"]
        )
        inv_case = dict(
            self.case,
            category="invocation",
            project="ablation-skill",
            expect_invocation=True,
        )
        exec_no_skill = {
            "response": "ok",
            "tool_calls": [],
            "artifacts": {"files": [], "urls": []},
            "metadata": {"skill_invocations": []},
        }
        self.assertTrue(
            core.deterministic_checks(inv_case, exec_no_skill)["routing_failure"]
        )
        self.assertFalse(
            core.deterministic_checks(inv_case, exec_no_skill, without_skill=True)[
                "routing_failure"
            ]
        )
        parsed = evaluate.parse_args(["ablation-skill", "--without-skill", "--quick"])
        self.assertTrue(evaluate.resolved_options(parsed)["without_skill"])

    def test_validate_criteria_strict_counts_false_allows_regression_superset(self):
        # Regression suites (e.g. BASIC 4 + 2 regression cases) validate cleanly when
        # --case selects specific IDs, while strict_counts=True still enforces counts.
        data = {
            "default_working_directory": ".",
            "test_cases": [
                dict(self.case, id=f"TC-00{i}", category=cat)
                for i, cat in enumerate(
                    [
                        "invocation",
                        "efficiency",
                        "best_practices",
                        "business_impact",
                        "best_practices",
                    ],
                    1,
                )
            ],
        }
        with self.assertRaises(core.EvalError):
            core.validate_criteria(data, "basic", False, strict_counts=True)
        checked = core.validate_criteria(data, "basic", False, strict_counts=False)
        self.assertEqual(len(checked["test_cases"]), 5)

    def test_antigravity_without_skill_shadows_global_skill_and_stays_out_of_artifacts(
        self,
    ):
        skill_dir = self.root / "shadow-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: shadow-skill\ndescription: real skill\n---\nsecret procedure\n"
        )
        analysis = discover(str(skill_dir))
        case = dict(self.case, working_directory=".")
        sandbox = adapters.stage_agent_workspace(
            analysis,
            case,
            self.root / "case-agy-ablation",
            {"timeout": 120, "without_skill": True},
            agent="antigravity",
        )
        stub = sandbox / ".agents/skills/shadow-skill/SKILL.md"
        self.assertTrue(stub.is_file())
        text = stub.read_text(encoding="utf-8")
        self.assertIn("Disabled for ablation baseline", text)
        self.assertNotIn("secret procedure", text)
        files = adapters.collect_workspace_files(
            sandbox, self.root / "case-agy-ablation"
        )
        self.assertEqual(files, [])
