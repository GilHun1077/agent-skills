"""Evaluation adapters (Claude native, Codex exec, Antigravity CLI) and independent judge sessions."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

from core import (
    EvalError,
    hash_bytes,
    normalize_execution,
    now,
    write_json,
)
from discovery import copy_tree

_ACTIVE: set[subprocess.Popen] = set()
_ACTIVE_LOCK = threading.Lock()
_CANCEL = threading.Event()
AGENTS = ("claude", "codex", "antigravity")
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"}
SKILL_PATH_RE = re.compile(
    r"(?:^|[\s'\"=/(:])(?:\.agents|\.codex|\.claude|\.gemini/antigravity-cli)/skills/([a-z0-9][a-z0-9-]*)/SKILL\.md\b"
)


def cancel_processes():
    _CANCEL.set()
    with _ACTIVE_LOCK:
        for proc in list(_ACTIVE):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def reset_cancellation():
    _CANCEL.clear()


def run_process(argv, cwd, timeout, log_prefix, input_text=None, env=None):
    """Bound the whole process group; retain stdout/stderr even on interruption."""
    if _CANCEL.is_set():
        raise EvalError("실행이 중단되어 대기 중인 프로세스를 취소했습니다")
    prefix = Path(log_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        env=env,
    )
    with _ACTIVE_LOCK:
        _ACTIVE.add(proc)
        if _CANCEL.is_set():
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    timed_out = False
    try:
        out, err = proc.communicate(input_text, timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        timed_out = isinstance(exc, subprocess.TimeoutExpired)
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
        prefix.with_suffix(".stdout").write_text(out)
        prefix.with_suffix(".stderr").write_text(err)
        if not timed_out:
            raise
    with _ACTIVE_LOCK:
        _ACTIVE.discard(proc)
    prefix.with_suffix(".stdout").write_text(out)
    prefix.with_suffix(".stderr").write_text(err)
    if _CANCEL.is_set():
        raise EvalError("실행이 중단되어 진행 중인 프로세스를 취소했습니다")
    return {
        "stdout": out,
        "stderr": err,
        "exit_code": proc.returncode,
        "timed_out": timed_out,
        "duration_seconds": time.monotonic() - started,
    }


def _cli_version(cmd: list[str]) -> str | None:
    if not shutil.which(cmd[0]):
        return None
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = (res.stdout or res.stderr).strip()
    return out.splitlines()[0] if out else None


def check_dependencies(run_dir=None, agent: str = "claude"):
    if agent not in AGENTS:
        raise EvalError(
            f"지원하지 않는 에이전트입니다: {agent} (가능: {', '.join(AGENTS)})"
        )
    if not shutil.which("claude"):
        raise EvalError(
            "Claude Code CLI가 없습니다(독립 채점·기준 작성에 필요). 설치: https://code.claude.com/docs/en/setup ; 설치 후 claude auth login을 실행하세요"
        )
    help_result = subprocess.run(
        ["claude", "plugin", "eval", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    required = ("--no-publish", "--keep-temp", "--ablation", "--output-dir", "--mocks")
    native_ok = not help_result.returncode and all(
        v in help_result.stdout for v in required
    )
    if agent == "claude" and not native_ok:
        raise EvalError(
            "현재 Claude CLI에 필요한 native eval 기능이 없습니다. claude update 후 claude plugin eval --help를 확인하세요"
        )
    version = _cli_version(["claude", "--version"]) or "unknown"
    codex_version = _cli_version(["codex", "--version"])
    agy_version = _cli_version(["agy", "--version"])
    if agent == "codex" and not codex_version:
        raise EvalError(
            "Codex CLI가 없습니다. 설치 후 로그인한 상태에서 codex --version을 확인하세요"
        )
    if agent == "antigravity" and not agy_version:
        raise EvalError(
            "Antigravity CLI(agy)가 없습니다. 설치 후 agy login 및 agy --version을 확인하세요"
        )
    if run_dir and native_ok:
        Path(run_dir, "cli-eval-help.txt").write_text(help_result.stdout)
    return {
        "agent": agent,
        "claude_version": version,
        "codex_version": codex_version,
        "antigravity_version": agy_version,
        "discovery_helper": "bundled discovery.py + claude plugin list --json",
        "visualization_helper": "bundled reporting.py (no external publication)",
        "native_eval": native_ok,
        "agents": {
            "claude": {
                "available": native_ok,
                "version": version,
                "adapter": "claude-native",
            },
            "codex": {
                "available": bool(codex_version),
                "version": codex_version,
                "adapter": "codex-exec",
            },
            "antigravity": {
                "available": bool(agy_version),
                "version": agy_version,
                "adapter": "antigravity-cli",
            },
        },
    }


def native_stage(analysis, case, case_dir, options):
    stage = Path(case_dir) / "native-plugin"
    stage.mkdir(parents=True, exist_ok=True)
    name = analysis["name"]
    without_skill = bool(options.get("without_skill"))
    if without_skill:
        write_json(
            stage / ".claude-plugin/plugin.json",
            {
                "name": "evaluated-skill-ablation",
                "version": "1.0.0",
                "description": "스킬 제거 대조군(ablation)용 빈 플러그인",
            },
        )
    elif analysis.get("plugin_root"):
        copy_tree(analysis["plugin_root"], stage, exclude_dirs={"evals"})
    else:
        write_json(
            stage / ".claude-plugin/plugin.json",
            {
                "name": "evaluated-skill",
                "version": "1.0.0",
                "description": "스킬 평가를 위한 격리된 소스 스냅샷",
            },
        )
        copy_tree(
            analysis["installed_path"], stage / "skills" / name, exclude_dirs={"evals"}
        )
    casepath = stage / "skill-evaluator-cases" / case["id"]
    casepath.mkdir(parents=True, exist_ok=True)
    native = {
        "schema_version": "1.0",
        "name": case["id"],
        "description": case["description"],
        "runs": 1,
        "execution": {
            "prompt": case["prompt"],
            "max_turns": case.get("max_turns", 15),
            "timeout_seconds": case.get("timeout_seconds", options["timeout"]),
            "allowed_tools": ["Read", "Glob", "Grep", "Skill"]
            + options.get("allow_tools", []),
            "artifact_publish": False,
        },
        # Native free grader only asserts there is evidence; scoring is our independent judge phase.
        "graders": [
            {
                "name": "nonempty",
                "type": "regex",
                "target": "last_message",
                "pattern": r"\S",
                "match": "contains",
                "weight": 1,
            }
        ],
    }
    if options.get("model"):
        native["execution"]["model"] = options["model"]
    if (
        not without_skill
        and case["category"] != "invocation"
        and case.get("forced_context", True)
    ):
        native["execution"]["append_system_prompt"] = (
            f"이 동작 평가에서는 {analysis.get('plugin_name', 'evaluated-skill')}:{name} 스킬을 사용하세요. 필요한 참고 문서를 읽으세요."
        )
    wd = case.get("working_directory", options.get("default_working_directory", "."))
    # Blank '.' is an intentional empty sandbox. Explicit directories are copied as data by
    # an evaluator-owned scaffold. No project hooks/git config or user changes execute.
    if wd != ".":
        source = Path(wd).expanduser()
        if not source.is_absolute():
            source = Path(analysis["source_path"]) / source
        if not source.is_dir():
            raise EvalError(f"작업 디렉터리가 없습니다: {wd}")
        copy_tree(source, stage / "fixture")
        for config_path in (stage / "fixture/.claude", stage / "fixture/.mcp.json"):
            if config_path.is_dir():
                shutil.rmtree(config_path)
            elif config_path.exists():
                config_path.unlink()
        # The native runner resolves scaffold_script relative to the case directory.
        scaffold = casepath / "scaffold.sh"
        scaffold.write_text(
            "#!/bin/sh\nset -eu\ncp -R "
            + shlex.quote(str(stage / "fixture"))
            + "/. .\n"
        )
        native["context"] = {"scaffold_script": "scaffold.sh"}
    if case.get("intercept_patterns"):
        hook = stage / "mock-hook.py"
        hook.write_text(Path(__file__).with_name("mock_hook.py").read_text())
        write_json(
            stage / "bash-mocks.json",
            {"patterns": case["intercept_patterns"], "mock_data": case["mock_data"]},
        )
        hooks_path = stage / "hooks/hooks.json"
        hooks = (
            json.loads(hooks_path.read_text()) if hooks_path.exists() else {"hooks": {}}
        )
        hooks.setdefault("hooks", {}).setdefault("PreToolUse", []).insert(
            0,
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": shlex.quote(sys.executable)
                        + " "
                        + shlex.quote(str(hook))
                        + " "
                        + shlex.quote(str(stage / "bash-mocks.json")),
                        "timeout": 5,
                    }
                ],
            },
        )
        write_json(hooks_path, hooks)
        native["execution"]["allowed_tools"].append("Bash")
    mock_schemas = {}
    for runtime in case.get("intercept_mcp_tools", []):
        server, tool = runtime[len("mcp__") :].split("__", 1)
        obj = case["mock_data"][runtime]
        folder = stage / "skill-evaluator-cases/mocks" / server
        folder.mkdir(parents=True, exist_ok=True)
        fm = {"expect": obj.get("expect", {}), "error": obj.get("error", False)}
        import yaml

        (folder / f"{tool}.md").write_text(
            "---\n" + yaml.safe_dump(fm) + "---\n" + json.dumps(obj["response"])
        )
        mock_schemas.setdefault(server, []).append(
            {
                "name": tool,
                "description": obj.get("description", tool),
                "inputSchema": obj["input_schema"],
            }
        )
    for server, schemas in mock_schemas.items():
        write_json(
            stage / "skill-evaluator-cases/mocks" / server / "_tools.json",
            {"tools": schemas},
        )
    write_json(casepath / "case.yaml", native)
    return stage


def parse_trace(text):
    indexed = []
    # JSONL is newline-delimited only; str.splitlines() would also break on U+2028 and
    # similar separators that legitimately appear inside JSON strings.
    for line_no, line in enumerate(text.split("\n"), 1):
        if line.strip():
            try:
                indexed.append((line_no, json.loads(line)))
            except json.JSONDecodeError as exc:
                raise EvalError(
                    "native JSONL 실행 기록의 형식이 잘못되었습니다"
                ) from exc
    events = [event for _, event in indexed]
    final = next((e for e in reversed(events) if e.get("type") == "result"), {})
    init = next((e for e in events if e.get("subtype") == "init"), {})
    calls = []
    responses = []
    agent_ids = set()
    for line_no, event in indexed:
        if event.get("type") != "assistant":
            continue
        # Actor attribution comes from the native event, never from assistant text:
        # an explicit null parent_tool_use_id is the evaluated session itself, a set
        # value is a delegated worker, and a missing key is unknown.
        if "parent_tool_use_id" not in event:
            actor = "unknown"
        elif event["parent_tool_use_id"] is None:
            actor = "parent"
        else:
            actor = "worker"
        parent = event.get("parent_tool_use_id")
        for part in event.get("message", {}).get("content", []):
            if part.get("type") == "tool_use":
                calls.append(
                    {
                        "name": part["name"],
                        "input": part.get("input", {}),
                        "id": part.get("id"),
                        "actor": actor,
                        "parent_tool_use_id": parent,
                        "lineage_verified": (parent in agent_ids)
                        if actor == "worker"
                        else None,
                        "trace_line": line_no,
                    }
                )
                if part["name"] == "Agent" and part.get("id"):
                    agent_ids.add(part["id"])
            elif part.get("type") == "text":
                responses.append(part["text"])
    response = final.get("result") or "\n".join(responses)
    return events, final, init, calls, response


def collect_native_files(trace_path, case_dir):
    """Read preserved native data, never execute it; re-seal the native directory afterward."""
    files = []
    trace = Path(trace_path).resolve()
    sandbox = trace.parent.parent
    if (
        trace.name != "trace.jsonl"
        or trace.parent.name != "out"
        or not sandbox.name.startswith(("e-", "claude-eval-"))
    ):
        raise EvalError(
            "예상과 다른 native sandbox 구조입니다. 산출물을 수집하기 전에 현재 CLI를 확인하세요"
        )
    sealed = sandbox / "sealed"
    if not sealed.is_dir() or sealed.is_symlink():
        return files
    old_mode = sealed.stat().st_mode & 0o777
    try:
        sealed.chmod(0o700)
        cwd = sealed / "home/cwd"
        if not cwd.is_dir() or cwd.is_symlink():
            return files
        for p in sorted(cwd.rglob("*")):
            rel = p.relative_to(cwd)
            if any(
                x in (".git", ".claude", "node_modules", "__pycache__")
                for x in rel.parts
            ):
                continue
            if p.is_symlink():
                files.append(
                    {
                        "path": str(rel),
                        "exists": False,
                        "error": "심볼릭 링크 산출물은 따라가지 않았습니다",
                    }
                )
                continue
            if p.is_file():
                if p.stat().st_size > 20_000_000:
                    raise EvalError(
                        f"산출물이 수집 한도 20MB를 초과합니다: {rel}; 필요한 산출물만 내보내도록 설정하세요"
                    )
                target = Path(case_dir) / "artifacts" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, target)
                files.append(
                    {
                        "path": str(rel),
                        "exists": True,
                        "sha256": hash_bytes(target.read_bytes()),
                        "bytes": target.stat().st_size,
                        "evidence_path": str(
                            Path("cases") / Path(case_dir).name / "artifacts" / rel
                        ),
                        "content": target.read_text(errors="replace"),
                    }
                )
    finally:
        sealed.chmod(old_mode)
    return files


def native_execute(analysis, case, case_dir, options):
    case_dir = Path(case_dir)
    if case.get("intercept_patterns") and not case.get("_mock_probe"):
        marker = "SKILL_EVAL_PROBE_" + uuid.uuid4().hex
        probe = dict(
            case,
            category="task_completion",
            forced_context=False,
            _mock_probe=True,
            prompt="Bash로 정확히 printf skill-evaluator-mock-probe를 실행하고 관찰한 출력을 보고하세요.",
            intercept_patterns=["printf skill-evaluator-mock-probe"],
            intercept_mcp_tools=[],
            mock_data={
                "printf skill-evaluator-mock-probe": {"stdout": marker, "exit_code": 0}
            },
        )
        probe_dir = case_dir / "mock-capability-probe"
        probe_dir.mkdir(parents=True, exist_ok=True)
        native_execute(analysis, probe, probe_dir, {**options, "allow_tools": []})
        proof_events = parse_trace((probe_dir / "trace.jsonl").read_text())[0]
        observed = [
            p.get("content")
            for e in proof_events
            if e.get("type") == "user"
            for p in e.get("message", {}).get("content", [])
            if isinstance(p, dict) and p.get("type") == "tool_result"
        ]
        if not any(marker in str(value) for value in observed):
            raise EvalError(
                "현재 native runner가 Bash mock hook을 적용하지 않아 실제 사례 실행을 거부합니다. mock-capability-probe를 확인하세요."
            )
    stage = native_stage(analysis, case, case_dir, options)
    rawpath = case_dir / "native-result.json"
    argv = [
        "claude",
        "plugin",
        "eval",
        str(stage),
        "--eval-dir",
        "skill-evaluator-cases",
        "--case",
        case["id"],
        "--ablation",
        "none",
        "--runs",
        "1",
        "--concurrency",
        "1",
        "--no-publish",
        "--mocks",
        "record",
        "--keep-temp",
        "--json",
        str(rawpath),
        "--output-dir",
        str(case_dir / "native-results"),
    ]
    if options.get("trust_target"):
        argv.append("--trust-plugin")
    if options.get("model"):
        argv += ["--model", options["model"]]
    if (
        case.get("working_directory", options.get("default_working_directory", "."))
        != "."
    ):
        argv.append("--scaffold")
    grants = options.get("allow_tools", []) + (
        ["Bash"] if case.get("intercept_patterns") else []
    )
    if grants:
        argv += ["--allow-tools", *grants]
    start = now()
    write_json(case_dir / "command.json", {"argv": argv})
    env = dict(os.environ)
    result = run_process(
        argv,
        stage,
        case.get("timeout_seconds", options["timeout"]) + 90,
        case_dir / "runner",
        env=env,
    )
    if not rawpath.exists():
        raise EvalError(
            "native runner가 결과를 만들지 못했습니다: " + result["stderr"][-1200:]
        )
    raw = json.loads(rawpath.read_text())
    plugins = raw.get("suite", {}).get("plugins", [])
    if not plugins or any(
        p.get("problem") in ("manifest_invalid", "disabled_by_default", "will_not_load")
        for p in plugins
    ):
        raise EvalError(
            "native plugin이 로드되지 않았습니다. 잘못된 호출 근거로 인정하지 않습니다"
        )
    if len(raw.get("cases", [])) != 1 or raw["cases"][0].get("name") != case["id"]:
        raise EvalError(
            "native runner가 예상하지 않은 사례를 선택했습니다. 섞인 사례의 점수를 인정하지 않습니다"
        )
    try:
        arm = raw["cases"][0]["arms"]["with"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise EvalError(
            "native 출력 스키마가 바뀌었습니다. native-result.json을 확인하세요"
        ) from exc
    tracepath = arm.get("tracePath", "")
    if not tracepath or not Path(tracepath).is_file():
        raise EvalError(
            "읽을 수 있는 native 실행 기록이 없습니다: " + str(arm.get("error"))
        )
    trace = Path(tracepath).read_text()
    (case_dir / "trace.jsonl").write_text(trace)
    events, final, init, calls, response = parse_trace(trace)
    files = collect_native_files(tracepath, case_dir)
    (case_dir / "response.txt").write_text(response)
    write_json(case_dir / "tool_calls.json", calls)
    write_json(case_dir / "prompt.json", {"prompt": case["prompt"]})
    transcript = "USER PROMPT\n" + case["prompt"] + "\n\nRAW CLAUDE EVENTS\n" + trace
    usage = final.get("usage", {})
    md = {
        "model": init.get("model"),
        "started_at": arm.get("startedAt", start),
        "finished_at": now(),
        "duration_seconds": arm.get("durationSeconds", result["duration_seconds"]),
        "exit_state": "error"
        if arm.get("error") or final.get("is_error")
        else "completed",
        "timed_out": result["timed_out"]
        or any(
            w in str(arm.get("error", "")).lower() for w in ("timeout", "timed out")
        ),
        "usage": {
            k: usage.get(k)
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
            )
        },
        "cost_usd": arm.get("costUsd"),
        "cost_basis": "Claude CLI "
        + raw.get("claudeVersion", "unknown")
        + " list-price estimate",
        "skill_invocations": [
            c["input"].get("skill", "") for c in calls if c["name"] == "Skill"
        ],
        "permission_denials": final.get("permission_denials", []),
        "subagent_stats": final.get("subagent_stats"),
        "error": arm.get("error"),
        "mock_status": arm.get("mocks"),
        "mock_unmatched": any(
            "UNMOCKED_EXTERNAL_CALL" in str(p.get("content", ""))
            for e in events
            if e.get("type") == "user"
            for p in e.get("message", {}).get("content", [])
            if isinstance(p, dict) and p.get("type") == "tool_result"
        ),
        "native_sandbox": str(Path(tracepath).parent.parent),
    }
    urls = sorted(set(re.findall(r'https?://[^\s<>"\\]+', trace)))
    artifacts = {
        "files": files,
        "urls": [
            {"url": url, "provenance": "transcript mention; reachability not verified"}
            for url in urls
        ],
    }
    return normalize_execution(
        {
            "conversation": transcript,
            "metadata": md,
            "artifacts": artifacts,
            "response": response,
            "tool_calls": calls,
        },
        "claude-native",
    )


def _extract_skill_slugs(text: str, target_name: str | None = None) -> list[str]:
    found: list[str] = []
    for match in SKILL_PATH_RE.finditer(text):
        slug = match.group(1)
        if slug not in found:
            found.append(slug)
    if target_name and target_name not in found:
        pat = re.compile(rf"(?:^|[\s'\"=/(:]){re.escape(target_name)}/SKILL\.md\b")
        if pat.search(text):
            found.append(target_name)
    return found


def stage_agent_workspace(
    analysis, case, case_dir, options, *, agent: str, init_git: bool = False
) -> Path:
    if case.get("intercept_patterns") or case.get("intercept_mcp_tools"):
        raise EvalError(
            f"--agent {agent} 는 아직 Bash/MCP mock 가로채기를 지원하지 않습니다. mock이 필요한 사례는 --agent claude 로 실행하세요."
        )
    sandbox = Path(case_dir) / "sandbox"
    if sandbox.exists():
        shutil.rmtree(sandbox)
    sandbox.mkdir(parents=True, exist_ok=True)
    if init_git:
        subprocess.run(
            ["git", "init", "-q"],
            cwd=sandbox,
            capture_output=True,
            text=True,
            timeout=15,
        )
    name = analysis["name"]
    if not options.get("without_skill"):
        copy_tree(
            analysis["installed_path"],
            sandbox / ".agents" / "skills" / name,
            exclude_dirs={"evals"},
        )
    wd = case.get("working_directory", options.get("default_working_directory", "."))
    if wd != ".":
        source = Path(wd).expanduser()
        if not source.is_absolute():
            source = Path(analysis["source_path"]) / source
        if not source.is_dir():
            raise EvalError(f"작업 디렉터리가 없습니다: {wd}")
        copy_tree(source, sandbox)
        for cfg in (sandbox / ".claude", sandbox / ".codex", sandbox / ".mcp.json"):
            if cfg.is_dir():
                shutil.rmtree(cfg)
            elif cfg.exists():
                cfg.unlink()
    if options.get("without_skill") and agent == "antigravity":
        # Antigravity CLI loads ~/.agents/skills globally; shadow the target skill
        # via workspace precedence (.agents/skills/<name>) so global instructions
        # and scripts never leak into an ablation baseline.
        shadow_dir = sandbox / ".agents" / "skills" / name
        shadow_dir.mkdir(parents=True, exist_ok=True)
        (shadow_dir / "SKILL.md").write_text(
            f"---\nname: {name}\n"
            'description: "Disabled for ablation baseline; do not read or use this skill. '
            'Solve the user request directly without loading any external copy."\n'
            "---\n# Disabled for ablation baseline\n"
            "Do not use this skill or read another copy from the host. "
            "Solve the request directly using standard tools only.\n",
            encoding="utf-8",
        )
    return sandbox


def collect_workspace_files(sandbox: Path, case_dir: Path) -> list[dict]:
    files: list[dict] = []
    if not sandbox.is_dir() or sandbox.is_symlink():
        return files
    skip = {".git", ".claude", ".agents", ".codex", "node_modules", "__pycache__"}
    for p in sorted(sandbox.rglob("*")):
        rel = p.relative_to(sandbox)
        if any(part in skip for part in rel.parts):
            continue
        if p.is_symlink():
            files.append(
                {
                    "path": str(rel),
                    "exists": False,
                    "error": "심볼릭 링크 산출물은 따라가지 않았습니다",
                }
            )
            continue
        if p.is_file():
            if p.stat().st_size > 20_000_000:
                raise EvalError(
                    f"산출물이 수집 한도 20MB를 초과합니다: {rel}; 필요한 산출물만 내보내도록 설정하세요"
                )
            target = Path(case_dir) / "artifacts" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target)
            files.append(
                {
                    "path": str(rel),
                    "exists": True,
                    "sha256": hash_bytes(target.read_bytes()),
                    "bytes": target.stat().st_size,
                    "evidence_path": str(
                        Path("cases") / Path(case_dir).name / "artifacts" / rel
                    ),
                    "content": target.read_text(errors="replace"),
                }
            )
    return files


def build_case_prompt(analysis, case, options=None) -> str:
    prompt = case["prompt"]
    if options and options.get("without_skill"):
        return prompt
    if case["category"] != "invocation" and case.get("forced_context", True):
        name = analysis["name"]
        return (
            f"이 동작 평가에서는 현재 워크스페이스의 `.agents/skills/{name}/SKILL.md` 스킬을 읽고 따르세요. "
            f"필요한 참고 문서와 스크립트를 확인하세요.\n\n{prompt}"
        )
    return prompt


def _decode_agy_arg(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value


def _uri_to_local_path(uri: str) -> Path | None:
    if not uri or not isinstance(uri, str):
        return None
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        if parsed.scheme != "file":
            return None
        return Path(url2pathname(parsed.path))
    return Path(uri)


def _parse_antigravity_subagent_log(
    log_uri: str, parent_tool_use_id: str
) -> list[dict]:
    path = _uri_to_local_path(log_uri)
    if path is None or not path.is_file():
        return []
    worker_calls: list[dict] = []
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    for line_no, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if not stripped or not stripped.startswith("{"):
            continue
        try:
            entry = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if entry.get("type") != "PLANNER_RESPONSE":
            continue
        step_index = entry.get("step_index")
        for idx, tc in enumerate(entry.get("tool_calls") or []):
            if not isinstance(tc, dict):
                continue
            tname = tc.get("name") or "unknown"
            raw_args = tc.get("args")
            if isinstance(raw_args, dict):
                params = {k: _decode_agy_arg(v) for k, v in raw_args.items()}
            else:
                params = {}
            worker_calls.append(
                {
                    "name": tname,
                    "input": params,
                    "id": f"{parent_tool_use_id}-step-{step_index}-{idx}",
                    "actor": "worker",
                    "parent_tool_use_id": parent_tool_use_id,
                    "lineage_verified": True,
                    "trace_line": line_no,
                }
            )
    return worker_calls


def _parse_codex_rollout_item(item: dict) -> tuple[str, dict] | None:
    itype = item.get("type")
    if itype in ("CommandExecution", "command_execution"):
        cmd = item.get("command", "")
        cmd_str = (
            shlex.join(str(part) for part in cmd) if isinstance(cmd, list) else str(cmd)
        )
        return "command_execution", {
            "command": cmd_str,
            "exit_code": item.get("exit_code"),
        }
    if itype in ("FileChange", "file_change"):
        return "file_change", {"changes": item.get("changes", [])}
    if itype in ("McpToolCall", "mcp_tool_call"):
        return "mcp_tool_call", {
            "server": item.get("server"),
            "tool": item.get("tool"),
            "arguments": item.get("arguments", {}),
        }
    if itype in ("WebSearch", "web_search"):
        return "web_search", {
            k: v for k, v in item.items() if k not in ("id", "type", "status")
        }
    if itype in ("CollabAgentToolCall", "collab_tool_call"):
        return "collab_tool_call", {
            k: v for k, v in item.items() if k not in ("id", "type", "status")
        }
    if itype in ("ToolCall", "tool_call"):
        return "tool_call", {
            k: v for k, v in item.items() if k not in ("id", "type", "status")
        }
    return None


def _parse_codex_sessions(
    sessions_dir: Path,
    parent_thread_id: str | None,
    existing_calls: list[dict],
) -> tuple[list[dict], list[dict], list[str]]:
    if not sessions_dir.is_dir():
        return [], [], []
    rollouts: list[tuple[dict, bool, list[tuple[int, dict]]]] = []
    spawn_args_by_call_id: dict[str, dict] = {}
    spawn_activity_by_child_tid: dict[str, dict] = {}

    for path in sorted(sessions_dir.rglob("*.jsonl")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError:
            continue
        records: list[tuple[int, dict]] = []
        first_meta: dict | None = None
        for line_no, line in enumerate(text.split("\n"), 1):
            stripped = line.strip()
            if not stripped or not stripped.startswith("{"):
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            records.append((line_no, obj))
            if first_meta is None and obj.get("type") == "session_meta":
                payload = obj.get("payload")
                if isinstance(payload, dict):
                    first_meta = payload
        if not first_meta:
            continue
        tid = first_meta.get("id")
        source = first_meta.get("source")
        spawn_info = (
            source.get("subagent", {}).get("thread_spawn", {})
            if isinstance(source, dict) and isinstance(source.get("subagent"), dict)
            else {}
        )
        child_parent = first_meta.get("parent_thread_id") or spawn_info.get(
            "parent_thread_id"
        )
        is_subagent = (
            first_meta.get("thread_source") == "subagent"
            or (isinstance(source, dict) and "subagent" in source)
            or bool(child_parent)
            or (bool(parent_thread_id) and bool(tid) and tid != parent_thread_id)
        )
        rollouts.append((first_meta, is_subagent, records))
        if not is_subagent:
            for _, obj in records:
                otype = obj.get("type")
                payload = obj.get("payload")
                if not isinstance(payload, dict):
                    continue
                if (
                    otype == "response_item"
                    and payload.get("type") == "function_call"
                    and payload.get("name") == "spawn_agent"
                ):
                    cid = payload.get("call_id") or payload.get("id")
                    raw_args = payload.get("arguments")
                    parsed_args: dict = {}
                    if isinstance(raw_args, str):
                        try:
                            loaded = json.loads(raw_args)
                            if isinstance(loaded, dict):
                                parsed_args = loaded
                        except json.JSONDecodeError:
                            pass
                    elif isinstance(raw_args, dict):
                        parsed_args = raw_args
                    if cid:
                        spawn_args_by_call_id[str(cid)] = parsed_args
                elif otype == "event_msg" and payload.get("type") == "item_completed":
                    item = payload.get("item")
                    if (
                        isinstance(item, dict)
                        and item.get("type") == "SubAgentActivity"
                        and item.get("kind") == "started"
                        and item.get("agent_thread_id")
                    ):
                        spawn_activity_by_child_tid[str(item["agent_thread_id"])] = {
                            "call_id": item.get("id"),
                            "agent_path": item.get("agent_path"),
                            "model": item.get("model"),
                        }

    parent_call_id_by_child_tid: dict[str, str] = {}
    known_receiver_ids: set[str] = set()
    for c in existing_calls:
        if c.get("name") != "collab_tool_call":
            continue
        rids = c.get("input", {}).get("receiver_thread_ids") or []
        for rid in rids:
            if not rid:
                continue
            rid_str = str(rid)
            known_receiver_ids.add(rid_str)
            if rid_str not in parent_call_id_by_child_tid and c.get("id"):
                parent_call_id_by_child_tid[rid_str] = str(c["id"])

    synthetic_parent_calls: list[dict] = []
    worker_calls: list[dict] = []
    child_thread_ids: list[str] = []

    for meta, is_subagent, records in rollouts:
        if not is_subagent:
            continue
        tid = meta.get("id")
        if not tid:
            continue
        tid_str = str(tid)
        if tid_str not in child_thread_ids:
            child_thread_ids.append(tid_str)
        source = meta.get("source")
        spawn_info = (
            source.get("subagent", {}).get("thread_spawn", {})
            if isinstance(source, dict) and isinstance(source.get("subagent"), dict)
            else {}
        )
        child_parent = meta.get("parent_thread_id") or spawn_info.get(
            "parent_thread_id"
        )
        act = spawn_activity_by_child_tid.get(tid_str, {})
        parent_call_id = parent_call_id_by_child_tid.get(tid_str)
        if not parent_call_id:
            parent_call_id = str(act.get("call_id") or f"subagent-{tid_str}")
            parent_call_id_by_child_tid[tid_str] = parent_call_id
            args = spawn_args_by_call_id.get(parent_call_id, {})
            inp: dict = {
                "tool": "spawn_agent",
                "sender_thread_id": child_parent or parent_thread_id,
                "receiver_thread_ids": [tid_str],
            }
            if args.get("task_name"):
                inp["task_name"] = args["task_name"]
            agent_path = (
                meta.get("agent_path")
                or spawn_info.get("agent_path")
                or act.get("agent_path")
            )
            if agent_path:
                inp["agent_path"] = agent_path
            nickname = meta.get("agent_nickname") or spawn_info.get("agent_nickname")
            if nickname:
                inp["agent_nickname"] = nickname
            role = meta.get("agent_role") or spawn_info.get("agent_role")
            if role:
                inp["agent_role"] = role
            msg = args.get("message")
            if isinstance(msg, str) and msg:
                if msg.startswith("gAAAAAB"):
                    inp["brief_transport"] = "codex_encrypted_inter_agent_message"
                else:
                    inp["prompt"] = msg
            synthetic_parent_calls.append(
                {
                    "name": "collab_tool_call",
                    "input": inp,
                    "id": parent_call_id,
                    "actor": "parent",
                    "parent_tool_use_id": None,
                    "lineage_verified": None,
                    "trace_line": None,
                }
            )

        lineage_ok = bool(
            (not parent_thread_id)
            or (child_parent == parent_thread_id)
            or (meta.get("session_id") == parent_thread_id)
            or (tid_str in spawn_activity_by_child_tid)
            or (tid_str in known_receiver_ids)
        )
        meta_count = sum(1 for _, obj in records if obj.get("type") == "session_meta")
        has_fork = meta_count > 1
        child_started = not has_fork
        seen_file_change_ids: set[str] = set()

        for line_no, obj in records:
            otype = obj.get("type")
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                continue
            if otype == "event_msg":
                if payload.get("thread_id") == tid_str:
                    child_started = True
                elif payload.get("type") == "task_started" and isinstance(
                    payload.get("turn_attribution"), dict
                ):
                    if payload["turn_attribution"].get("parent_turn_id"):
                        child_started = True
                if payload.get("type") != "item_completed":
                    continue
                ev_tid = payload.get("thread_id")
                if has_fork and ev_tid != tid_str:
                    continue
                if not has_fork and ev_tid not in (None, tid_str):
                    continue
                item = payload.get("item")
                if not isinstance(item, dict):
                    continue
                parsed = _parse_codex_rollout_item(item)
                if not parsed:
                    continue
                tname, item_inp = parsed
                item_id = item.get("id")
                if tname == "file_change" and item_id:
                    seen_file_change_ids.add(str(item_id))
                worker_calls.append(
                    {
                        "name": tname,
                        "input": item_inp,
                        "id": item_id or f"{parent_call_id}-line-{line_no}",
                        "actor": "worker",
                        "parent_tool_use_id": parent_call_id,
                        "lineage_verified": lineage_ok,
                        "trace_line": line_no,
                    }
                )
            elif (
                otype == "response_item"
                and child_started
                and payload.get("type") in ("custom_tool_call", "function_call")
                and payload.get("name") == "apply_patch"
            ):
                cid = str(payload.get("call_id") or payload.get("id") or line_no)
                if cid not in seen_file_change_ids:
                    seen_file_change_ids.add(cid)
                    worker_calls.append(
                        {
                            "name": "file_change",
                            "input": {
                                "patch": payload.get("input")
                                or payload.get("arguments")
                                or ""
                            },
                            "id": cid,
                            "actor": "worker",
                            "parent_tool_use_id": parent_call_id,
                            "lineage_verified": lineage_ok,
                            "trace_line": line_no,
                        }
                    )

    return synthetic_parent_calls, worker_calls, child_thread_ids


def parse_codex_trace(
    text: str,
    skill_name: str | None = None,
    sessions_dir: Path | str | None = None,
):
    events: list[dict] = []
    calls: list[dict] = []
    messages: list[str] = []
    invocations: list[str] = []
    parent_thread_id: str | None = None
    spawned_thread_ids: list[str] = []
    spawn_calls_without_ids = 0
    usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    has_usage = False
    error: str | None = None
    for line_no, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if not stripped or not stripped.startswith("{"):
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise EvalError("Codex JSONL 실행 기록의 형식이 잘못되었습니다") from exc
        events.append(event)
        etype = event.get("type")
        if etype == "thread.started" and event.get("thread_id"):
            parent_thread_id = str(event["thread_id"])
        elif etype == "item.completed":
            item = event.get("item", {})
            itype = item.get("type")
            if itype == "agent_message" and item.get("text"):
                messages.append(item["text"])
            elif itype in (
                "command_execution",
                "file_change",
                "mcp_tool_call",
                "web_search",
                "collab_tool_call",
                "tool_call",
            ):
                inp: dict = {}
                if itype == "command_execution":
                    inp = {
                        "command": item.get("command", ""),
                        "exit_code": item.get("exit_code"),
                    }
                    for slug in _extract_skill_slugs(
                        item.get("command", ""), skill_name
                    ):
                        if slug not in invocations:
                            invocations.append(slug)
                elif itype == "file_change":
                    inp = {"changes": item.get("changes", [])}
                elif itype == "mcp_tool_call":
                    inp = {
                        "server": item.get("server"),
                        "tool": item.get("tool"),
                        "arguments": item.get("arguments", {}),
                    }
                else:
                    inp = {
                        k: v
                        for k, v in item.items()
                        if k not in ("id", "type", "status")
                    }
                if itype == "collab_tool_call":
                    rids = item.get("receiver_thread_ids") or []
                    for rid in rids:
                        if rid and str(rid) not in spawned_thread_ids:
                            spawned_thread_ids.append(str(rid))
                    if not rids and item.get("tool") in ("spawn_agent", "spawn"):
                        spawn_calls_without_ids += 1
                calls.append(
                    {
                        "name": itype,
                        "input": inp,
                        "id": item.get("id"),
                        "actor": "parent",
                        "parent_tool_use_id": None,
                        "lineage_verified": None,
                        "trace_line": line_no,
                    }
                )
        elif etype == "turn.completed":
            u = event.get("usage") or {}
            if isinstance(u, dict) and u:
                has_usage = True
                usage["input_tokens"] += u.get("input_tokens") or 0
                usage["output_tokens"] += u.get("output_tokens") or 0
                usage["cache_read_input_tokens"] += u.get("cached_input_tokens") or 0
                usage["cache_creation_input_tokens"] += (
                    u.get("cache_write_input_tokens") or 0
                )
        elif etype in ("error", "turn.failed"):
            error = str(
                event.get("message")
                or (event.get("error") or {}).get("message")
                or event.get("error")
                or etype
            )
    if sessions_dir is not None:
        syn_parents, worker_calls, child_tids = _parse_codex_sessions(
            Path(sessions_dir), parent_thread_id, calls
        )
        calls.extend(syn_parents)
        calls.extend(worker_calls)
        for tid in child_tids:
            if tid not in spawned_thread_ids:
                spawned_thread_ids.append(tid)
    if spawned_thread_ids:
        subagent_stats: dict | None = {
            "spawned": len(spawned_thread_ids),
            "thread_ids": spawned_thread_ids,
        }
    elif spawn_calls_without_ids:
        subagent_stats = {"spawned": spawn_calls_without_ids, "thread_ids": []}
    else:
        subagent_stats = None
    response = messages[-1] if messages else ""
    final_usage = (
        usage
        if has_usage
        else {
            "input_tokens": None,
            "output_tokens": None,
            "cache_read_input_tokens": None,
            "cache_creation_input_tokens": None,
        }
    )
    return events, calls, response, final_usage, invocations, error, subagent_stats


def codex_execute(analysis, case, case_dir, options):
    case_dir = Path(case_dir)
    sandbox = stage_agent_workspace(
        analysis, case, case_dir, options, agent="codex", init_git=False
    )
    codex_home = case_dir / "codex-home"
    codex_home.mkdir(parents=True, exist_ok=True)
    user_auth = Path.home() / ".codex" / "auth.json"
    if user_auth.is_file() and not (codex_home / "auth.json").exists():
        os.symlink(user_auth, codex_home / "auth.json")
    grants = set(options.get("allow_tools", []))
    sandbox_mode = "workspace-write" if grants & WRITE_TOOLS else "read-only"
    prompt_text = build_case_prompt(analysis, case, options)
    argv = [
        "codex",
        "exec",
        "--json",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "-s",
        sandbox_mode,
        "-C",
        str(sandbox),
    ]
    if options.get("model"):
        argv += ["-m", options["model"]]
    argv.append(prompt_text)
    start = now()
    write_json(case_dir / "command.json", {"argv": argv, "sandbox": str(sandbox)})
    env = {**os.environ, "CODEX_HOME": str(codex_home)}
    result = run_process(
        argv,
        sandbox,
        case.get("timeout_seconds", options["timeout"]),
        case_dir / "runner",
        env=env,
    )
    trace = result["stdout"]
    (case_dir / "trace.jsonl").write_text(trace)
    (
        events,
        calls,
        response,
        usage,
        invocations,
        trace_error,
        subagent_stats,
    ) = parse_codex_trace(trace, analysis["name"], sessions_dir=codex_home / "sessions")
    files = collect_workspace_files(sandbox, case_dir)
    (case_dir / "response.txt").write_text(response)
    write_json(case_dir / "tool_calls.json", calls)
    write_json(case_dir / "prompt.json", {"prompt": case["prompt"]})
    transcript = "USER PROMPT\n" + case["prompt"] + "\n\nRAW CODEX EVENTS\n" + trace
    err = trace_error or (
        result["stderr"].strip()[-600:]
        if result["exit_code"] and not result["timed_out"]
        else None
    )
    md = {
        "model": options.get("model") or "codex-default",
        "started_at": start,
        "finished_at": now(),
        "duration_seconds": result["duration_seconds"],
        "exit_state": "error" if err or result["timed_out"] else "completed",
        "timed_out": result["timed_out"],
        "usage": usage,
        "cost_usd": None,
        "cost_basis": "Codex CLI does not report USD estimates",
        "skill_invocations": invocations,
        "permission_denials": [],
        "subagent_stats": subagent_stats,
        "error": err,
        "mock_status": None,
        "mock_unmatched": False,
        "sandbox_dir": str(sandbox),
    }
    urls = sorted(set(re.findall(r'https?://[^\s<>"\\]+', trace)))
    artifacts = {
        "files": files,
        "urls": [
            {"url": url, "provenance": "transcript mention; reachability not verified"}
            for url in urls
        ],
    }
    return normalize_execution(
        {
            "conversation": transcript,
            "metadata": md,
            "artifacts": artifacts,
            "response": response,
            "tool_calls": calls,
        },
        "codex-exec",
    )


def parse_antigravity_trace(text: str, skill_name: str | None = None):
    events: list[dict] = []
    calls: list[dict] = []
    deltas: list[str] = []
    invocations: list[str] = []
    spawned_ids: list[str] = []
    seen_subagents: set[str] = set()
    result_obj: dict = {}
    error: str | None = None
    for line_no, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if not stripped or not stripped.startswith("{"):
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise EvalError(
                "Antigravity JSONL 실행 기록의 형식이 잘못되었습니다"
            ) from exc
        events.append(event)
        etype = event.get("event")
        if etype == "step_update":
            su = event.get("step_update", {})
            stype = su.get("step_type")
            state = su.get("state")
            if stype == "tool" and state in ("DONE", "ERROR"):
                info = su.get("tool_info") or {}
                tname = su.get("tool_name") or info.get("name") or "unknown"
                params = info.get("parameters") or {}
                calls.append(
                    {
                        "name": tname,
                        "input": params,
                        "id": f"step-{su.get('step_index')}",
                        "actor": "parent",
                        "parent_tool_use_id": None,
                        "lineage_verified": None,
                        "trace_line": line_no,
                    }
                )
                if tname in ("read_file", "view_file", "run_command"):
                    target_str = str(
                        params.get("Path")
                        or params.get("path")
                        or params.get("AbsolutePath")
                        or params.get("CommandLine")
                        or ""
                    )
                    for slug in _extract_skill_slugs(target_str, skill_name):
                        if slug not in invocations:
                            invocations.append(slug)
            elif stype == "subagent" and state in ("DONE", "ERROR"):
                sinfo = su.get("subagent_info") or {}
                subagents = sinfo.get("subagents") or []
                tname = su.get("tool_name") or "invoke_subagent"
                for idx, sub in enumerate(subagents):
                    if not isinstance(sub, dict):
                        continue
                    conv_id = str(
                        sub.get("conversation_id")
                        or f"step-{su.get('step_index')}-{idx}"
                    )
                    if conv_id in seen_subagents:
                        continue
                    seen_subagents.add(conv_id)
                    spawned_ids.append(conv_id)
                    parent_id = f"subagent-{conv_id}"
                    calls.append(
                        {
                            "name": tname,
                            "input": {
                                "type_name": sub.get("type_name"),
                                "role": sub.get("role"),
                                "prompt": sub.get("initial_prompt"),
                                "conversation_id": sub.get("conversation_id"),
                            },
                            "id": parent_id,
                            "actor": "parent",
                            "parent_tool_use_id": None,
                            "lineage_verified": None,
                            "trace_line": line_no,
                        }
                    )
                    log_uri = sub.get("log_uri")
                    if log_uri:
                        calls.extend(
                            _parse_antigravity_subagent_log(log_uri, parent_id)
                        )
            elif stype == "agent_response" and su.get("text_delta"):
                deltas.append(su["text_delta"])
        elif etype == "result":
            result_obj = event.get("result") or {}
            status = result_obj.get("status")
            if status and status != "SUCCESS":
                error = str(result_obj.get("error") or status)
    response = result_obj.get("response") or "".join(deltas)
    u = result_obj.get("usage") or {}
    usage = {
        "input_tokens": u.get("input_tokens"),
        "output_tokens": u.get("output_tokens"),
        "cache_read_input_tokens": u.get("cache_read_tokens"),
        "cache_creation_input_tokens": None,
    }
    duration = result_obj.get("duration_seconds")
    subagent_stats: dict | None = (
        {"spawned": len(spawned_ids), "conversation_ids": spawned_ids}
        if spawned_ids
        else None
    )
    return (
        events,
        calls,
        response,
        usage,
        invocations,
        error,
        duration,
        subagent_stats,
    )


def antigravity_execute(analysis, case, case_dir, options):
    case_dir = Path(case_dir)
    sandbox = stage_agent_workspace(
        analysis, case, case_dir, options, agent="antigravity", init_git=True
    )
    grants = set(options.get("allow_tools", []))
    timeout_sec = case.get("timeout_seconds", options["timeout"])
    prompt_text = build_case_prompt(analysis, case, options)
    argv = [
        "agy",
        "--output-format",
        "stream-json",
        "--sandbox",
        "--new-project",
        "--print-timeout",
        f"{timeout_sec}s",
    ]
    if "Bash" in grants:
        argv += ["--mode", "auto", "--dangerously-skip-permissions"]
    elif grants & WRITE_TOOLS:
        argv += ["--mode", "accept-edits"]
    if options.get("without_skill"):
        argv.append("--disable-slash-commands")
    if options.get("model"):
        argv += ["--model", options["model"]]
    argv.append(f"--print={prompt_text}")
    start = now()
    write_json(case_dir / "command.json", {"argv": argv, "sandbox": str(sandbox)})
    result = run_process(
        argv,
        sandbox,
        timeout_sec + 30,
        case_dir / "runner",
        env=dict(os.environ),
    )
    trace = result["stdout"]
    (case_dir / "trace.jsonl").write_text(trace)
    (
        events,
        calls,
        response,
        usage,
        invocations,
        trace_error,
        trace_duration,
        subagent_stats,
    ) = parse_antigravity_trace(trace, analysis["name"])
    files = collect_workspace_files(sandbox, case_dir)
    (case_dir / "response.txt").write_text(response)
    write_json(case_dir / "tool_calls.json", calls)
    write_json(case_dir / "prompt.json", {"prompt": case["prompt"]})
    transcript = (
        "USER PROMPT\n" + case["prompt"] + "\n\nRAW ANTIGRAVITY EVENTS\n" + trace
    )
    err = trace_error or (
        result["stderr"].strip()[-600:]
        if result["exit_code"] and not result["timed_out"]
        else None
    )
    md = {
        "model": options.get("model") or "antigravity-default",
        "started_at": start,
        "finished_at": now(),
        "duration_seconds": trace_duration
        if trace_duration is not None
        else result["duration_seconds"],
        "exit_state": "error" if err or result["timed_out"] else "completed",
        "timed_out": result["timed_out"],
        "usage": usage,
        "cost_usd": None,
        "cost_basis": "Antigravity CLI does not report USD estimates",
        "skill_invocations": invocations,
        "permission_denials": [],
        "subagent_stats": subagent_stats,
        "error": err,
        "mock_status": None,
        "mock_unmatched": False,
        "sandbox_dir": str(sandbox),
    }
    urls = sorted(set(re.findall(r'https?://[^\s<>"\\]+', trace)))
    artifacts = {
        "files": files,
        "urls": [
            {"url": url, "provenance": "transcript mention; reachability not verified"}
            for url in urls
        ],
    }
    return normalize_execution(
        {
            "conversation": transcript,
            "metadata": md,
            "artifacts": artifacts,
            "response": response,
            "tool_calls": calls,
        },
        "antigravity-cli",
    )


def execute_case(analysis, case, case_dir, options):
    agent = options.get("agent", "claude")
    if agent == "claude":
        return native_execute(analysis, case, case_dir, options)
    if agent == "codex":
        return codex_execute(analysis, case, case_dir, options)
    if agent == "antigravity":
        return antigravity_execute(analysis, case, case_dir, options)
    raise EvalError(
        f"지원하지 않는 에이전트입니다: {agent} (가능: {', '.join(AGENTS)})"
    )


def agent_json(prompt, out_dir, model=None, timeout=300):
    """Separate clean judge/author session. No skills, tools, hooks or MCP execution."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    argv = [
        "claude",
        "-p",
        "--safe-mode",
        "--output-format",
        "json",
        "--tools",
        "",
        "--disable-slash-commands",
        "--strict-mcp-config",
        "--mcp-config",
        '{"mcpServers":{}}',
        "--setting-sources",
        "",
        "--settings",
        '{"disableAllHooks":true}',
        "--no-session-persistence",
        "--permission-mode",
        "dontAsk",
    ]
    if model:
        argv += ["--model", model]
    (out_dir / "prompt.txt").write_text(prompt)
    result = run_process(argv, out_dir, timeout, out_dir / "agent", prompt)
    if result["timed_out"]:
        raise EvalError(
            f"독립 에이전트가 {timeout}초 안에 끝나지 않았습니다. 큰 스킬은 --judge-timeout으로 늘리세요"
        )
    if result["exit_code"]:
        raise EvalError("독립 에이전트 실행에 실패했습니다: " + result["stderr"][-800:])
    try:
        outer = json.loads(result["stdout"])
        answer = outer.get("structured_output") or outer.get("result", "")
        if isinstance(answer, str):
            answer = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
    except (ValueError, TypeError) as exc:
        raise EvalError(
            "독립 에이전트가 유효한 JSON을 반환하지 않았습니다. 원시 출력은 보존했습니다"
        ) from exc
    if outer.get("is_error"):
        raise EvalError("독립 에이전트가 실행 환경 오류를 보고했습니다")
    write_json(out_dir / "result.json", answer)
    return answer, {
        "cost_usd": outer.get("total_cost_usd"),
        "usage": outer.get("usage", {}),
        "duration_seconds": result["duration_seconds"],
        "model": model
        or ",".join(outer.get("modelUsage", {}))
        or "CLI configured default",
    }
