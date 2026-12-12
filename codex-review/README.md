# codex-review

코드·계획·문서 리뷰를 **다른 회사 모델(Codex · Claude Code · Antigravity CLI)** 에게 맡기는 3-에이전트 양방향 교차 리뷰 스킬입니다. 리뷰어 CLI 호출 모양·샌드박스·로그 권한(0600)·종료 코드 판정을 하나로 고정하고, 돌아온 지적을 **직접 확인한 뒤에만** 반영하게 합니다.

## 언제

- 한 모델이 만든 변경·계획·문서를 **다른 제공사 모델**의 눈으로 검증하고 싶을 때
  - Claude Code / Antigravity 세션 → `--reviewer codex`
  - Codex 세션 → `--reviewer claude` 또는 `--reviewer antigravity`
- 리뷰 CLI 옵션을 손으로 짜다가 샌드박스·웹 검색·백그라운드 표준 입력·JSON 파싱이 매번 달라질 때

## 설치

```bash
npx skills add jha0313/skills_repo --skill codex-review
```

필요한 것: macOS 또는 Linux, Python 3.11+, 로그인된 리뷰어 CLI 1개 이상([Codex CLI](https://github.com/openai/codex) · [Claude Code](https://docs.anthropic.com/en/docs/claude-code) · Antigravity CLI). Windows는 지원하지 않습니다.

## 리뷰어 비교

| `--reviewer` | 실행 파일 환경 변수 | 기본 실행 파일 | `read-only` / `workspace-write` 매핑 | 프롬프트 전달 | 웹 검색 제어 (`--web` 없음 / 있음) | 확인 버전 (2026-12-12) |
|---|---|---|---|---|---|---|
| `codex` (기본) | `CODEX_BIN` | `codex` | `-s read-only` / `-s workspace-write` | `stdin` (`-`) | `web_search="disabled"` / `"live"` (`web_search_inherited=false`) | `codex-cli 0.169.0` |
| `claude` | `CLAUDE_BIN` | `claude` | `--permission-mode plan` (+쓰기 도구 차단) / `acceptEdits` | `stdin` (`-p`) | `--disallowedTools`에 `WebFetch,WebSearch` 포함 / 제외 (`web_search_inherited=false`) | `2.1.337 (Claude Code)` |
| `antigravity` | `AGY_BIN` | `agy` | `--sandbox --mode plan` / `--mode accept-edits` | CLI 인자 `--print=<프롬프트>` (100KB 제한) | CLI 차단 옵션 없음 — 호스트 기본값 상속 (`web_search="host-default"`, `web_search_inherited=true`) | `agy 1.5.29` |

## 예시

> **나:** 이 브랜치 다른 모델한테 교차 리뷰 맡겨 줘.
>
> **에이전트:** `acme-web`에 비밀 파일이 없는 것을 확인했습니다. 현재 세션과 다른 제공사(`--reviewer codex`)로 `--dry-run`을 확인한 뒤 실행합니다.
>
> 지적 4개 중 2개 확인, 1개 틀림, 1개 확인 못 함.
>
> | # | 심각도 | 지적 | 판정 | 근거 | 조치 |
> |---|---|---|---|---|---|
> | 1 | 높음 | 만료된 토큰을 받아들임 | 확인됨 | 테스트로 재현, `auth.py:41` | 고침 |
> | 2 | 중간 | 목록 쿼리 N+1 | 확인됨 | 쿼리 로그 51건 | 고침 |
> | 3 | 중간 | `None` 처리 누락 | 틀림 | `auth.py:12`에서 이미 막음 | 안 함: 일어나지 않음 |
> | 4 | 낮음 | 동시 로그인 경합 | 확인 못 함 | 재현 환경 없음 | 사용자가 정할 일 |
>
> 1라운드(`codex`) 확인 지적 수정 후 2라운드에서 새 고위험 지적이 없어 멈췄습니다.

## 설정 (환경 변수, 모두 선택)

| 이름 | 기본 | 하는 일 |
|---|---|---|
| `CODEX_REVIEW_REVIEWER` | `codex` | `--reviewer` 기본값(`codex` · `claude` · `antigravity`) |
| `CODEX_BIN` | `codex` | `--reviewer codex` 실행 파일 |
| `CLAUDE_BIN` | `claude` | `--reviewer claude` 실행 파일 |
| `AGY_BIN` | `agy` | `--reviewer antigravity` 실행 파일 |
| `CODEX_REVIEW_MODEL` | 없음 | `--model` 기본값. 없으면 각 리뷰어 CLI 설정을 따름 |
| `CODEX_REVIEW_BLOCK` | 빈 목록 | 작업 폴더로 주지 않을 폴더(`~/a:~/b`). 그 안과, 그것을 품은 상위 폴더를 거절 |
| `CODEX_REVIEW_LOG` | 안 남김 | 실행 기록 파일(JSONL). 시각·작업 폴더·리뷰어·종료 코드·초·크기·모델·effort·샌드박스만 기록(프롬프트 미기록) |

스크립트 종료 코드: `0` 성공 · `1` 결과가 비었거나 JSON 오류/`is_error`/`status!=SUCCESS`/ping 실패 · `2` 잘못된 입력(경로 충돌·심볼릭 링크·`antigravity` 100KB 초과 포함) · `124` 제한 시간 · `127` 리뷰어 CLI 없음 · 그 밖은 리뷰어 CLI 종료 코드.

## 못 하는 것과 위험

- **읽기를 막지 못합니다.** 읽기 전용 샌드박스·플랜 모드는 쓰기 방지용이며 작업 폴더 밖 파일 읽기는 막지 못합니다. `CODEX_REVIEW_BLOCK`은 `--cd`·`--add-dir` 인자만 검사하는 실수 방지 장치입니다. 정말 보이면 안 되는 자료는 다른 계정이나 컨테이너로 분리하세요.
- **사용자의 CLI 설정을 그대로 씁니다.** 각 CLI의 MCP 서버, 훅, 프로젝트 지침 파일도 함께 읽힙니다. (`claude`는 `--no-session-persistence`, `antigravity`는 `--new-project`를 사용하지만, `codex`는 세션 기록을 `$CODEX_HOME`에 남깁니다.)
- **로그에 내용이 남습니다.** `<결과>.log`에는 stdout/stderr(프롬프트·JSON 응답 포함)가 기록됩니다. 결과·로그·`.prev`는 처음부터 `0600`(소유자 전용)으로 생성하며 심볼릭 링크면 멈춥니다. git에 올리지 마세요.
- **웹 검색 동작 차이:**
  - `codex`: `web_search="disabled"`/`"live"`를 명시해 사용자 설정을 물려받지 않습니다(`codex-cli 0.167.2`·`0.169.0` 확인). 값이 바뀌면 `scripts/codex_review.py`의 `WEB_KEY`를 수정하세요.
  - `claude`: `--web`이 없으면 `--disallowedTools`에 `WebFetch,WebSearch`를 추가해 웹 도구를 막습니다.
  - `antigravity`: `agy` CLI에 웹 검색 비활성화 플래그가 없어 호스트 기본 설정을 그대로 따릅니다(`--dry-run`에 `web_search="host-default"`, `web_search_inherited=true`로 정직하게 표시). 또한 프롬프트를 CLI 인자(`--print=<프롬프트>`)로 넘기므로 UTF-8 기준 100,000바이트를 넘으면 종료 코드 2로 중단하며, 큰 프롬프트에는 `codex`나 `claude`를 사용해야 합니다.
  - MCP 도구나 셸 명령의 네트워크는 `--web` 설정으로 차단되지 않습니다.
- 리뷰어 지적이 맞는지 보장하지 않습니다. 그래서 원문·재현 검증 단계가 필수입니다.

## 테스트

```bash
python3 -I tests/run_tests.py   # 가짜 codex·claude·agy 사용, 네트워크·유료 호출 없음
```
