---
name: skill-evaluator
description: 설치된 에이전트 스킬(Claude Code · Codex · Antigravity)을 처음부터 끝까지 평가한다. 스킬 자체의 계약에서 테스트 사례를 생성하고, 격리 세션에서 실행하고, 기록된 근거를 독립 채점자가 채점해 사례별 PASS/FAIL을 인용 근거와 함께 보고한다. 스킬 품질, 호출 정확성, 회귀, 스킬 변경 전후 또는 에이전트 간 비교를 요청할 때 사용한다.
compatibility: "Python >=3.11, uv. 독립 채점·기준 작성 및 --agent claude에는 인증된 Claude Code 필요. --agent codex에는 Codex CLI, --agent antigravity에는 agy CLI 필요."
metadata:
  version: "1.3.0"
---

# 스킬 평가

지정한 스킬을 격리 환경에서 실행한 뒤, 별도 독립 채점 세션이 기록된 근거를 줄 단위로 인용해 채점한다. 실행 대상은 `--agent claude`(기본, `claude plugin eval`) · `--agent codex`(`codex exec --json`) · `--agent antigravity`(`agy --output-format stream-json --sandbox`) 중 선택할 수 있다.

- **남는 곳:** 사례, 실행 기록, 보고서는 이 컴퓨터(`~/skill-eval/<skill>/<run-id>/`)에 남는다.
- **나가는 것:** 스킬 파일 전체, fixture, 대상 세션이 읽은 내용, 채점할 근거가 **모델 제공사로 전달된다.** 비밀값이 든 스킬이나 fixture로 돌리지 않는다.
- **한계:** 독립 채점·기준 작성은 Claude CLI를 사용한다. Bash/MCP mock 가로채기(`intercept_patterns`, `intercept_mcp_tools`)는 현재 `--agent claude`에서만 지원된다.
- **비용:** 기준 작성·실행·채점 모두 실제 모델 사용량이다. 스킬과 모델에 따라 크게 다르다.

## 네 단계

1. **환경을 한 번 확인한다:** `uv run <this-skill>/scripts/evaluate.py doctor`. Claude·Codex·Antigravity CLI 버전과 사용 가능 여부를 보고한다.
2. **기준을 만들고 검토한다:** `uv run <this-skill>/scripts/evaluate.py TARGET`. TARGET은 스킬 이름 또는 `SKILL.md`가 있는 디렉터리다. 사례를 만들고 멈춘다. `--quick`만 붙이면 멈추지 않고 실행하므로 `prepare TARGET --quick`을 쓴다.
3. **실행한다:** 사용자가 사례를 승인하고 대상 코드를 신뢰하면 `uv run <this-skill>/scripts/evaluate.py TARGET --criteria <skill>/evals/eval_criteria.yaml --agent claude|codex|antigravity --yes`(크기 옵션 포함). 스킬 작업에 필요할 때만 `--allow-tool Write`(및 `Edit`, `Bash`, `Agent`)를 추가한다.
4. **결과를 읽는다:** 터미널에 사례별 PASS/FAIL과 한 줄 이유, 보고서 경로가 출력된다. `--open`은 `REPORT.html`을 연다.

## 크기 선택

- `--quick`: 표준 사례 4개, 채점 세션 1회. 스킬을 고쳐 가며 반복하거나 3-에이전트 스모크 비교에 쓴다.
- 기본: 5개 범주 사례 10개, 채점 세션 1회.
- `--rigorous`: 사례 10개를 독립 채점 세션 3개가 채점(중앙값). 변경 전후 비교에 쓴다.
- `--deep`: 사례 30개.

## 전후 · 에이전트 간 비교

같은 `eval_criteria.yaml`로 두 실행(전/후, `--agent` 간, 또는 스킬 제거 대조군 `--without-skill` vs 스킬 적용)을 돌린 뒤 `evaluate.py compare RUN_A RUN_B --output compare.html`을 실행한다. `--case TC-001`로 특정 사례만 선택 실행하고, `--resume RUN_DIR`은 중단된 실행을 이어 가며, `--regrade RUN_DIR`은 보존된 실행 결과를 현재 evaluator로 다시 채점한다. 스테이징 시 대상 스킬의 `evals/` 폴더는 자동 제외된다.

## 사용자에게 알릴 것

판정과 실패 이유를 먼저 말하고 보고서를 링크하며, 스킬의 약점과 환경 오류(`ERROR`)를 구분한다. 세부 스키마와 루브릭은 [references/](references/)를, 입력 절감 측정 규칙은 [token_efficiency.md](references/token_efficiency.md)를 따른다.
