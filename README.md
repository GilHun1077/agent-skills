# agent-skills — Claude · Codex · Antigravity 공용 에이전트 스킬

> AI에게 일을 맡기면 세 가지가 남는다. **이해하기, 확인하기, 다음에 볼 것 고르기.** 이 저장소는 그 세 가지를 줄이는 개인 커스텀 스킬을 관리하고, 실전 프로젝트 적용과 지속적 평가(Eval)로 계속 개선한다.

[English](README.en.md) · [지속적 평가 워크플로우](docs/EVAL_WORKFLOW.md) · [변경 기록](CHANGELOG.md) · [기여](CONTRIBUTING.md) · MIT · Upstream: [jha0313/skills_repo](https://github.com/jha0313/skills_repo)

## 설치 및 3-에이전트 동기화

이 저장소를 유일한 원본(Single Source of Truth)으로 두고, Claude Code · Codex · Antigravity 세 에이전트 경로에 심볼릭 링크로 동기화한다.

```bash
# 1. 무엇이 연결될지 미리 확인 (기본 dry-run, 파일 변경 없음)
python3 scripts/sync_skills.py

# 2. 세 에이전트 전역 경로(~/.agents/skills, ~/.claude/skills, ~/.codex/skills)에 심볼릭 링크 적용
python3 scripts/sync_skills.py --apply

# 기존 복사본 폴더를 백업 없이 심볼릭 링크로 교체하려면(--backup 권장)
python3 scripts/sync_skills.py --apply --replace --backup

# 특정 에이전트나 스킬만 선택 동기화
python3 scripts/sync_skills.py --agents antigravity,claude,codex --skills ai-readiness-cartography,pr-review-lite --apply
```

또는 [skills.sh](https://skills.sh) / Claude Code 플러그인으로도 설치할 수 있다:

```bash
npx skills add GilHun1077/agent-skills        # 골라서 설치
```

Claude Code 플러그인: `/plugin marketplace add GilHun1077/agent-skills` → `/plugin install agent-skills@agent-skills`

| 에이전트 | 전역 스킬 경로 | 프로젝트(워크스페이스) 경로 |
|---|---|---|
| **Antigravity (`agy`)** | `~/.agents/skills/<name>` (및 `~/.gemini/antigravity-cli/skills`) | `.agents/skills/<name>` |
| **Claude Code (`claude`)** | `~/.claude/skills/<name>` | `.claude/skills/<name>` |
| **Codex (`codex`)** | `~/.codex/skills/<name>` (및 `.agents/skills`) | `.agents/skills/<name>` |

## 스킬 목록 (활성 13개)

### 이해한다 — "에이전트가 잘했다는데 무슨 말인지 모르겠다"

| 스킬 | 3-에이전트 지원 | 한 줄 |
|---|---|---|
| [into](into/README.md) | Claude · Codex · Antigravity | PR·저장소·논문·커뮤니티 글 등 자료마다 쉽게 읽히는 **뼈대**(간단히·자세히·아주 자세히). 퀴즈·쇼츠·롱폼 대본 변환 지원 |

### 맡긴다 — "세션이 열 개인데 뭘 먼저 봐야 하지"

| 스킬 | 3-에이전트 지원 | 한 줄 |
|---|---|---|
| [chief-of-staff](chief-of-staff/README.md) | Claude · Codex · Antigravity | 여러 프로젝트를 비서실장 세션 하나에 맡기고, 오늘 볼 것 3개만 받는다 |
| [workflow-orchestrator](workflow-orchestrator/README.md) | Claude · Codex · Antigravity | 한 작업을 조사·계획·구현·검증·리뷰로 나눠 끝까지 위임한다 |

### 검증한다 — "통과했다는데 정말?"

| 스킬 | 3-에이전트 지원 | 한 줄 |
|---|---|---|
| [codex-review](codex-review/README.md) | Claude · Codex · Antigravity (양방향 교차) | 다른 회사 모델에게 리뷰를 맡기고, 돌아온 지적을 확인한 뒤에만 반영한다 |
| [pr-review-lite](pr-review-lite/README.md) | Claude · Codex · Antigravity | 저장소 리뷰 규칙 `REVIEW.md`를 만들고, 로컬 브랜치 리뷰(🟢🟠🔴 표) 또는 GitHub Actions PR 리뷰를 설치한다 |
| [skill-evaluator](skill-evaluator/README.md) | Claude · Codex · Antigravity (`--agent`) | 스킬을 격리된 세션에서 돌려 사례마다 근거와 함께 채점하고 에이전트 간·전후 비교한다 |
| [eval-writer](eval-writer/README.md) | Claude · Codex · Antigravity(기준 작성) | 스킬의 평가 기준(`eval_criteria.yaml`)을 먼저 쓴다 |
| [skills-lint](skills-lint/README.md) | Claude · Codex · Antigravity | 설치된 스킬과 저장소의 규격 위반·겹침·깨진 링크·에이전트 경로를 점검한다 |
| [verify-gate](verify-gate/README.md) | Claude · Codex · Antigravity | 완료 보고 전 사전 점검·자동 테스트·화면 증거 해시 무결성(`verify_evidence.py`)·프로세스 정리를 강제하는 검증 관문 |

### 매일 정리한다 — "또 이거"

| 스킬 | 3-에이전트 지원 | 한 줄 |
|---|---|---|
| [time-convert](time-convert/README.md) | Claude · Codex · Antigravity | 시간대·요일·남은 시간을 스크립트로 계산한다 |
| [disk-cleanup-analyzer](disk-cleanup-analyzer/README.md) | macOS (Claude·Codex·Antigravity 세션 보호) | 맥 용량을 나눠 보여 주되 AI 세션 작업 폴더는 지키게 한다 |
| [improve-token-efficiency](improve-token-efficiency/README.md) | Claude · Codex · Antigravity (`--source`) | 세션 기록으로 프로젝트별 토큰·비용을 본다 |

### 저장소를 준비한다 — "에이전트가 자꾸 헤맨다"

| 스킬 | 3-에이전트 지원 | 한 줄 |
|---|---|---|
| [ai-readiness-cartography](ai-readiness-cartography/README.md) | Claude · Codex · Antigravity | 에이전트가 일하기 좋은 저장소인지 100점으로 재고 지도를 그린다 |

## 만드는 원칙 & 지속적 평가(Eval)

1. **정해진 동작은 코드로, 판단만 에이전트에게.** 세기·검사·배치는 스크립트, 무엇이 중요한지는 에이전트.
2. **관문이 있다.** 근거가 없으면 다음 단계로 가지 않는다.
3. **지우고 보내는 일은 매번 묻는다.** 기본은 꺼짐.
4. **짧게.** `SKILL.md`는 100줄 안쪽. 지워도 행동이 바뀌지 않는 문장은 지운다.
5. **만들고 끝내지 않는다.** 실전 프로젝트에서 찾은 실패 사례는 `<스킬>/evals/eval_criteria.yaml`에 회귀 테스트로 추가하고, 수정 전후를 `skill-evaluator`로 비교해 `<스킬>/evals/HISTORY.md`에 누적한다. 자세한 절차는 [지속적 평가 워크플로우](docs/EVAL_WORKFLOW.md)를 본다.

## 함께 쓰는 남의 스킬

직접 만들지 않았고 여기 복사해 두지도 않았다. 각 저장소의 안내를 따른다.

| 무엇 | 어디에 |
|---|---|
| 발표·대시보드 HTML | [visualize](https://github.com/careerhackeralex/visualize) (MIT) |
| HTML을 MP4로 | [hyperframes](https://github.com/heygen-com/hyperframes) (Apache-2.0) |
| 캐묻기·다시 쓰기 같은 일반 개발 스킬 | [mattpocock/skills](https://github.com/mattpocock/skills) (MIT) |

참고 자료: [claude-md-management 플러그인 설명](claude-md-management-plugin-explained.html)

## 요구 환경

- 스킬은 폴더 전체가 있어야 한다(`SKILL.md`만 복사하지 않는다).
- `skill-evaluator`·`eval-writer`는 Python 3.11+, `uv`, 인증된 Claude Code가 필요하다. `pr-review-lite`는 Python 3.11+와 Git, 실제 PR을 읽을 때는 로그인된 `gh`가 필요하다. `codex-review`는 타 제공사 리뷰어 CLI(Codex · Claude Code · Antigravity 중 1개 이상 로그인), `chief-of-staff`는 Git(PR까지 맡기면 로그인된 `gh`), `workflow-orchestrator`는 subagent를 띄울 수 있는 에이전트가 필요하다. `disk-cleanup-analyzer`는 macOS 전용이다. 나머지는 Python 3.9+면 된다(`time-convert`는 시스템 시간대 자료도 쓴다. `into`는 글뿐이라 필요한 것이 없다).
- 동기화 해제: `python3 scripts/sync_skills.py --unlink --apply` (또는 `npx skills remove <이름>`)
