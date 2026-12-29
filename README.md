# LockOffer · AI 求职工作台

**把一次面试里没讲清楚的问题，变成下一次练习的起点。** LockOffer 将岗位要求、投递时的简历版本、面试日程和答题记录放在一起。你可以对着目标岗位练一轮，再看自己说过什么、漏了什么、哪道题值得重答。

[界面预览](#界面预览) · [准备一场面试](#准备一场面试) · [系统架构](#系统架构) · [长期记忆](#长期记忆) · [本地体验](#本地体验) · [源码导读](#源码导读) · [English guide](#core-capabilities)

## 界面预览

| 工作台 · 从下一场面试和今日练习开始 | 投递看板 · 追踪岗位、简历版本和面试时间 |
| --- | --- |
| ![演示工作台列出距离面试的时间、今日练习和不同考点的掌握状态](docs/screenshots/dashboard.png) | ![演示投递看板中的岗位卡片按筛选、笔试和一面等阶段排列](docs/screenshots/board.png) |
| **模拟面试 · 实时听写与文字作答** | **面试冲刺 · 按剩余时间分配任务** |
| ![技术一面中正在口述缓存重建方案，右侧显示六道题的进度](docs/screenshots/interview.png) | ![后端岗位的冲刺包列出回顾重点、反问、简历数字和逐题提纲](docs/screenshots/sprint.png) |

截图使用演示数据。实时听写和朗读需要额外配置，文字练习可以独立使用。

## 准备一场面试

假设你明天要参加后端一面。岗位要求有高并发经验，你的简历写着“优化了缓存”，但上一轮没有解释清楚并发请求如何处理。

1. **先找出值得追问的那句话。** 保存职位描述（JD），对照简历里的项目经历查看匹配依据和缺口。逐条审阅 AI 修改建议，确认哪些数字有出处，再选择模板导出 PDF。投递卡片可以关联当时使用的简历版本。
2. **围绕目标岗位练一轮。** 技术面试从岗位要求、简历项目、历史薄弱点、基础知识和行为问题中分配题目。离面试越近，练习越侧重目标岗位。可以用文字回答，也可以开启语音。
3. **回看原话，再答一次。** 在报告里对照问题、追问、自己的回答和改进建议。对同一道题重答，比较两次回答里补上了哪些细节。已有真实面试录音时，也可以上传有权使用的录音，转写后按问答复盘。
4. **留出最后几分钟。** 打开 48 小时冲刺包，复习重点题、核对简历中的数字、准备反问。距离面试只剩 20 分钟时，[时间分配器](api/app/services/interview_engine/sprint_time.py)安排 10 分钟回顾和 5 分钟反问，最后 5 分钟留给入场。

### 同一道题，第二次可以补什么

> **模拟题**　同一个热门缓存键失效时，如何避免大量请求同时回源？
>
> **初答**　“我会加一把互斥锁。”
>
> **追问示例**　“拿不到锁的请求怎么办？拿到锁后还需要检查缓存吗？”
>
> **二刷思路**　说明谁来重建、其他请求最多等待多久、何时返回旧值。再说清如何观察回源量和请求延迟，判断改动是否有效。

这是一个练习示例。实际追问随题目和回答变化。还可以在求职助手输入 `/找题 后端工程师`，从题库、可访问的资料和个人候选题中找题。[联网找题](#role-specific-interview-question-search)需要单独启用，搜索结果不会直接计入能力评估。

## 系统架构

[Nginx](nginx/default.conf) 将页面请求交给 Next.js，将 `/api/v1/` 请求交给 FastAPI。图中的虚线表示历史薄弱点如何影响[下一轮选题](api/app/services/interview_engine/blueprint.py)。

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/architecture/lockoffer-mobile-dark.png">
  <source media="(max-width: 600px)" srcset="docs/architecture/lockoffer-mobile-light.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/lockoffer-dark.png">
  <img src="docs/architecture/lockoffer-light.png" alt="LockOffer 系统架构。Nginx 分发页面和 API 请求，FastAPI 处理简历、投递与面试。长期记忆引擎核验作答证据，更新考点状态，为后续选题、复习、冲刺和求职助手提供依据。">
</picture>

### 分层架构详图

![LockOffer 分层架构。Next.js 与 FastAPI 支持简历、投递、面试和复盘，记忆引擎根据作答证据安排复习。下方列出文件存储、PostgreSQL、pgvector 及外部服务。](docs/architecture/lockoffer-layers.png)

## 长期记忆

**简历里提到过 Redis，和在面试中解释清楚 Redis，是两种证据。** LockOffer 会保留证据来源，并单独判断作答记录是否足以支持某个考点的能力结论。

| 从哪一步看 | 系统如何处理 | 代码 |
| --- | --- | --- |
| 原话从哪里来 | 保留来源，核对摘录能否在原文中找到，把同义说法归到统一考点。 | [原话核验](api/app/services/memory_engine/quotes.py) · [考点词表](api/app/services/memory_engine/taxonomy.py) |
| 一次作答说明什么 | 根据题目难度、得分、来源可靠性和时间间隔更新掌握度估计。旧证据的影响随时间衰减。 | [贝叶斯更新](api/app/services/memory_engine/inferencer.py) |
| 什么时候显示结论 | 检查最近 180 天的直接作答证据。证据权重不足时保持“待评估”。即使同一天反复答错，也不能单凭当天的记录判为“待补强”。 | [证据门槛与复习间隔](api/app/services/memory_engine/gate.py) |
| 哪些结果用于下次练习 | 临时估分不写入长期记忆。符合条件的练习进入后续复习安排，来源变化后可按保留的证据重算。 | [面试证据](api/app/services/interview_engine/mock_evidence.py) · [重算](api/app/services/memory_engine/recompute.py) |

想看一条规则如何被验证，可以从 [记忆推断测试](api/tests/test_memory_inference.py)、[面试题目分配测试](api/tests/test_interview_blueprint.py) 或 [冲刺时间测试](api/tests/test_sprint_time.py) 开始。

## 本地体验

准备 Git 和 Docker Compose v2。首次安装在新目录执行以下命令。已有部署请先阅读[升级说明](#running-and-upgrading-with-docker-compose)，保留现有凭据。

```sh
git clone https://github.com/freewhiterain/lockoffer.git
cd lockoffer
```

1. 将 [`.env.example`](.env.example) 复制为 `.env`。为 `SECRET_KEY`、`INTERNAL_RENDER_TOKEN` 和 `POSTGRES_PASSWORD` 分别生成一个独立的随机值，每个值含 64 个十六进制字符。可在本机执行三次 `python -c "import secrets; print(secrets.token_hex(32))"`。
2. 先用模拟服务熟悉操作。将 `.env` 中的对应项改成下面的值，限制浏览器入口仅供本机访问。

```dotenv
HTTP_PORT=127.0.0.1:8080
PUBLIC_ORIGIN=http://127.0.0.1:8080
LLM_PROVIDER=mock
SPEECH_PROVIDER=mock
DEMO_MODE=false
SEED_DEMO_DATA=false
```

保存配置后，在仓库根目录启动服务。

```sh
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

服务就绪后打开 [本机工作台](http://127.0.0.1:8080)，注册账号，添加一个职位，创建一份简历，再进入模拟面试。可以通过 [健康检查](http://127.0.0.1:8080/api/v1/health) 检查 API。结束体验时，在仓库根目录运行 `docker compose down`，保留数据卷。

- 要**查看演示数据**，请在独立、可丢弃的本机数据库上将 `DEMO_MODE` 和 `SEED_DEMO_DATA` 都设为 `true`。重启时可能重置共享演示账号的数据。
- **接入真实模型或语音**前，请确认哪些简历、回答和录音可以发送给服务商。模型、上传录音的转写和[实时语音](#optional-real-time-interview-audio)各有配置，启用后可能产生费用。

## 源码导读

| 想了解的功能 | 从这里读 |
| --- | --- |
| 六套中文模板、简历修改审阅与 PDF 导出 | [模板定义](web/src/components/resumes/templates.ts) · [修改校验](api/app/services/resume_ai/guards.py) · [简历导出](api/app/services/resume_export.py) |
| 岗位匹配、投递进度、日程与 Offer 对比 | [岗位匹配](api/app/services/resume_ai/jd_match.py) · [看板](api/app/services/application_board.py) · [工作台页面](web/src/app/(workspace)) |
| 面试选题、追问和二刷 | [面试蓝图](api/app/services/interview_engine/blueprint.py) · [追问策略](api/app/services/interview_engine/turn_policy.py) · [二刷对照](api/app/services/interview_engine/retry_evaluation.py) |
| 资料库检索与回答引用 | [分块](api/app/services/rag/chunker.py) · [关键词与向量排名融合](api/app/services/rag/retriever.py) · [引用定位](api/app/services/rag/citations.py) |
| 想检查评分是否稳定 | [离线样例](api/benchmarks/interview) · [评分评测](#interview-grading-benchmark) · [后端检查](#backend-checks) |

## Core Capabilities

LockOffer is a self-hosted workspace for job applications and interview practice. Link a role to the resume you sent, rehearse questions tied to that role, then compare a second answer with your first. The review queue uses scored evidence and time decay to decide what needs another look.

- **Applications and resumes.** Track deadlines, compare offers, review suggested edits against the job description and export one of six Chinese resume templates as a PDF.
- **Interview practice.** Combine role requirements, resume projects and previous answers in a mock interview. Review recordings, revisit a weak answer and use a 48-hour sprint pack before the next interview.
- **Memory and retrieval.** Inspect the source behind a topic assessment. Search your library using keyword and vector rankings with links back to the relevant passages.

[Docker setup](#running-and-upgrading-with-docker-compose) · [Grading benchmark](#interview-grading-benchmark) · [Voice setup](#optional-real-time-interview-audio) · [Question search](#role-specific-interview-question-search) · [Tech stack](#tech-stack)

## Running and upgrading with Docker Compose

Copy `.env.example` to `.env` on a fresh installation. Set independent random
hex values for `SECRET_KEY`, `INTERNAL_RENDER_TOKEN` and `POSTGRES_PASSWORD`.
Use 64 hex characters for each. Set `PUBLIC_ORIGIN` to the browser origin,
including the port if you change `HTTP_PORT`. Keep existing database credentials
when upgrading an installation.

Compose runs PostgreSQL 16 with pgvector. Before upgrading, back up the database
and uploaded files, then stop older API processes to prevent concurrent writes.
The API entrypoint runs `alembic upgrade head` before serving requests. This
includes moving saved offers and comparison weights out of user preferences.

```sh
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

Demo login and data seeding are off by default. Check both flags in existing
environments. For a private, disposable test database only, set `DEMO_MODE=true`
and `SEED_DEMO_DATA=true` before starting the stack. Seeding can reset shared
account data on restart. Set both flags to `false` on production systems.
Disabling demo mode also blocks the shared account's password login and existing
sessions while disabled.

For an isolated local demo, set `HTTP_PORT=127.0.0.1:8080` and
`PUBLIC_ORIGIN=http://127.0.0.1:8080`. With mock providers enabled, run
`python scripts/smoke_test.py --base-url http://127.0.0.1:8080` from the repository
root, adjusting the port as needed. It creates records and exports a PDF.
Repeating the test checks the cached job response.

## Backend checks

With Python 3.11+, uv and Docker running locally, run the following from the repository root.

```sh
uv run --project api --locked --extra dev python api/scripts/check_backend.py
```

This checks Ruff lint (including a maximum McCabe complexity of 10 per function)
and formatting, then runs pytest against a fresh PostgreSQL 16
container with pgvector. The script uses temporary storage, mock providers and a
random loopback port. It overrides both database URLs for the test process and
stops its own container on exit. Docker may pull the image on first use.
Append a path relative to `api/`, such as `tests/test_job_transactions.py`, to run
a focused suite. Append `--cov=app --cov-branch` to measure coverage. Migration tests
include a downgrade and require a disposable database.

## Interview grading benchmark

Run from `api/`. The first command validates the fixtures offline. Only
`--live` uses the configured model and can incur charges. Set
`LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_API_KEY` and
`LLM_MODEL_FAST` in the local environment before a live run.

```sh
uv run --locked python -m scripts.interview_bench
uv run --locked python -m scripts.interview_bench --live --mode text --suite calibration --out ../../output/base
uv run --locked python -m scripts.interview_bench --live --mode text --suite calibration --baseline ../../output/base/report.json --out ../../output/candidate
uv run --locked python -m scripts.interview_bench --live --mode voice --repeat 2 --out ../../output/voice
uv run --locked python -m scripts.interview_bench --live --mode voice --suite dialogue --out ../../output/dialogue
uv run --locked python -m scripts.interview_bench --live --mode text --suite holdout --out ../../output/holdout
uv run --locked python -m scripts.interview_bench --live --mode text --suite validation --out ../../output/validation
uv run --locked python -m scripts.interview_bench --live --mode voice --suite reserve --repeat 2 --out ../../output/reserve
uv run --locked python -m scripts.interview_bench --replay ../../output/voice/report.json --strict --out ../../output/review
uv run --locked python -m scripts.interview_bench.regression ../../output/reserve --strict
```

<details>
<summary>How to read the reports, compare runs and interpret exit codes</summary>

Choose a new output directory each time. Open `report.html` to inspect
flagged cases, actual follow-ups, candidate quotes, timings and usage.
The timing tables separate calls that generated a follow-up, returned a
final grade or failed. Each row shows P50, P95 and the mean number of
completion tokens with its sample count. A failed call can follow successful
clarifications. Missing usage is excluded from the mean. Incomplete timing
records are counted separately. These timings exclude capture and playback.
`report.json` contains the synthetic transcripts, model feedback and counters.
Store both locally. Replay and baseline loading recheck recorded responses
with the installed checks. Comparisons require identical fixture fingerprints,
input mode and repeat count. The model and code revision may change.
If a live run is interrupted, `partial.jsonl` retains the header and completed
cases. It cannot serve as a full baseline. Starting a fresh run incurs new
charges. Usage from interrupted cases may be missing.

To check a directory offline, run the last command with a path to saved
benchmark results. It recursively reads `report.json` and tagged recordings
such as `old-fieldwork.json` containing a suite fingerprint. It skips nested
links, junctions and unrelated logs. It rechecks the original counters,
including score ordering and repeat stability, without changing the files
or calling a model. It prints paths and case IDs for review. Report totals
may include multiple revisions of the same case. Each file is assessed
independently. Exit 2 signals invalid recordings, an unreadable directory
or no reports. Recorded model failures return 1, as do review flags in
strict mode. Otherwise the command returns 0.

- **Data**. The original [fixtures](api/benchmarks/interview) contain 18
  calibration cases and 12 transfer cases across four roles. For comparison
  with earlier recordings, the default `all` still runs these 30 cases.
  Run `dialogue` (10), `holdout` (8) and `validation` (8) separately for
  corrections, refusals and repairs after one or two follow-ups. Additional
  panels `fieldwork` (12), `confirmation` (10) and `reserve` (10) cover
  seven more occupations. These panels have already been evaluated.
  Use fresh cases to test transfer. Expected
  scores, reasons and targets stay local. Only the question, answer, optional
  rubric and prior exchanges go to the application grading function.
- **Scoring**. The grader selects a band on open questions. With a rubric it
  assigns full, half or no credit to each criterion in order. The application
  normalizes the weighted sum to a percentage. Invalid marks or omitted items
  invalidate the model result. The same conversion applies to each answer in
  a paired retry. A fully incorrect answer can tie a refusal at zero.
  The strict ordering check flags that tie for review.
- **Scope**. Text and voice exercise their respective grading configurations.
  Both use a dedicated pooled HTTP client. Latency covers individual grading
  calls. The benchmark uses no database, speech service or second AI judge.
  A case makes at most three calls including follow-ups. The scripted candidate
  gives a scripted reply only when the current question matches that
  step's target terms. Otherwise it declines, so a missed synonym can
  change the conversation and score. A replay can recognize a previously
  missed phrase but keeps the actual reply and flags the missing exchange.
  A rejected
  follow-up, malformed output or timeout cannot count as a final grade.
- **Interpretation**. The six answer levels and score intervals are provisional
  labels. Review ties, inversions, missing advice and unsupported quotes.
  Check the actual follow-up and final feedback. A narrow offline check flags
  some reversed gains, priorities and omitted conversions in the synthetic
  funnel question. Older reports may lack the model's review hint.
  Keyword matches and verbatim excerpts still need human interpretation.
  Invalid JSON, mismatched mark counts, invalid grades and malformed feedback
  have separate error labels. The diagnostic never stores the raw response.
  Equivalence checks allow five points of drift. With `--repeat 2` through
  `--repeat 5`, a spread over five points or a change in follow-up count
  flags the group. Missing usage stays unknown.
- **Exit status**. A completed run returns 0 unless a case errored or a new
  issue appeared against the baseline. Either gives 1, as does any review
  flag with `--strict`. Invalid inputs or configuration give 2. HTTP 401, 402,
  403 and 429 stop further calls and preserve completed results.

</details>

## Optional real-time interview audio

Live dictation and question playback are off by default. To enable them for
selected accounts, set `DASHSCOPE_API_KEY` on the API server, then set
`QWEN_REALTIME_USER_IDS` to a JSON array of user UUIDs and restart the API.
Use the account's `data.id` from authenticated `GET /api/v1/auth/me`.
Keep the shared demo account out of the list. For example, a local
`.env` entry with a placeholder account looks like this.

```dotenv
QWEN_REALTIME_USER_IDS='["00000000-0000-4000-8000-000000000001"]'
```

Open **设置 → 语音引擎** and select **实时听写**, **流式朗读**, or both.
Saving either option authorizes sending the corresponding content to
DashScope on the operator's account. Use HTTPS or localhost for microphone
access. The proxy must support WebSocket upgrades and stream HTTP responses
without buffering. The included Nginx and Docker configurations handle both.
When running the Next.js standalone output manually, also copy `web/public`
and `web/.next/static` into the standalone directory at `public` and
`.next/static`.
For a rolling update, deploy the API before the web client. Older API workers
reject `prepare_dictation` on playback requests and `prepare_read_aloud`
on session creation or dictation finish frames.

<details>
<summary>Audio streaming, connection reuse, latency and billing</summary>

- **Dictation** streams up to three minutes of mono audio to
  `qwen-audio-3.1-asr-flash-streaming`. Interim captions stay separate from
  the answer. Review the final draft before submitting, or opt in to automatic
  submission in the interview room. An interrupted recording requires review.
  After the user starts recording and grants permission, the browser holds
  up to 15 seconds of queued audio in memory while the service connects.
  Transmission waits for an authorized, ready stream. A slow connection can
  delay the final transcript. Cancelling discards the local queue.
- **Playback** uses `qwen-audio-3.1-tts-flash` for the current stored question
  or follow-up. Automatic reading is on by default in voice mode. Each manual
  replay starts a new task. Starting the microphone stops playback.
- **Automatic reading** can overlap a WebSocket handshake with navigation
  or grading. The voice client requests preparation of the first question
  when creating the interview. The API starts it after the session commits. With
  automatic submission and both streaming options enabled, the browser can
  request the handshake as dictation finishes. It is single-use and bound to
  the answer's session, question and follow-up index. Preparation requires
  the account allowlist, the streaming playback preference and an
  explicit request from the voice UI. The handshake sends no question text
  to the speech provider and starts no synthesis task. Playback rechecks
  access and the question version. Each worker holds up to eight connections, one
  per account, for up to six seconds after connection. With both speech
  options enabled, reading a question can also prepare a separate dictation
  connection for up to 15 seconds (eight per worker, one per account).
  The dictation handshake does not access the microphone or start recognition.
  For a typed reply, an authorized playback request may claim that unused
  connection, even while the handshake is in progress. It must match the
  user, session, turn and follow-up. A microphone that already claimed the
  connection keeps it. Started speech tasks are never transferred.
  Both pools check the session, question and follow-up before use. A worker
  without a matching connection can establish its own. Once requested,
  a pending handshake gets up to three more seconds before cancellation
  and a fresh connection. This fallback only applies before a speech task starts.
- **Continuous voice sessions** reuse speech settings while the room stays
  in voice mode. A matching answer result and final acknowledgement advance
  the question without two extra requests. Ambiguous progress triggers a
  read-only refresh. Starting a recording or submitting stops playback.
  Use manual replay to read the same question again.
- **Latency diagnostics** are available in the browser network panel.
  The answer response reports `Server-Timing: turn` for grading and persistence.
  Playback reports `audio_first` through the first PCM block, including
  `preconnect_wait` for an in-progress handshake. These durations start in
  the route handler and exclude browser buffering, device output and network
  transfer to the browser. After interruption or confirmed synthesis with
  complete PCM frames, the upstream socket gets 100 ms to close gracefully.
  The limit applies to cleanup only.
- **Voice grading** uses non-thinking mode and a worker-local connection pool
  for the built-in `deepseek-flash` model on the official DeepSeek endpoint.
  This path requests compact JSON and brief per-requirement notes while
  preserving the score schema and verbatim evidence checks. On the initial
  answer to an open question, the prompt directs the grader to close the
  turn if every conclusion is reversed and no step is correct. A rejected
  follow-up (including an explicit formula correction) leaves a provisional
  grade. Replaying an older recording flags such hints for review.
  Text mode, custom profiles and paired retry grading retain their model
  settings. Switching input modes takes effect on the next submission.
  Transport failures leave the draft available for manual resubmission.
- **Uploaded recordings** keep their own transcription settings. With
  `SPEECH_PROVIDER=mock`, the server key cannot pay for file transcription.
  Explicitly supplied personal keys still apply. Setting
  `SPEECH_PROVIDER=dashscope` enables server-funded file transcription
  independently of the live interview account list.

Each API worker allows one live task of each kind per account, 20 starts per
account per minute and 16 simultaneous tasks across accounts. These limits
apply per worker and do not cap total spending. At INFO level, the adapter
logs task IDs, timings, audio duration, status and available usage counts.
Missing usage is unknown. Use provider billing records for actual charges.

</details>

## Adaptive practice and report quality

Select **个人设置 → 求职阶段 → 根据练习表现自动调整** to adapt the difficulty
of verified weak topics. A single low grade is insufficient. The memory
engine applies its evidence thresholds first. A fixed career stage keeps
its level and changes the focus of review questions. Linked internship
and campus applications still use entry-level questions. If a recent
review question would repeat, the planner can request a new one from the
configured model or choose a local template.

Current prompts can refer to a shared, allowlisted subject mentioned in
the preceding three answers. Grading and retries use the original question.
The active blueprint omits grading criteria, reference text and source
excerpts. If a model response cannot be parsed or a proposed follow-up is
rejected, the report labels the resulting estimate. These estimates do not
contribute to memory, the mistake notebook or comparable score history.

## Chat history

`GET /api/v1/chat/threads/{thread_id}/messages` returns the latest messages in
chronological order. Set `limit` from 1 to 500 (default 500). To load older messages,
pass the response's `data.next_before_id` as `before_id` and prepend the returned
items. A null cursor means the beginning of the thread has been reached. Cursors
belong to one thread and exclude the boundary message.

## Role-specific interview question search

Run `alembic upgrade head` from `api/` when upgrading an existing local database.
The Compose API entrypoint runs migrations at startup. Set `QUESTION_SEARCH_URL`
to the base URL of a [SearXNG instance with JSON enabled](https://docs.searxng.org/dev/search_api.html).
Optionally set `QUESTION_SEARCH_DOCKER_URL` for an address reachable inside Compose.
Leave both empty for local-only operation.

- In chat, `/找题 芯片验证工程师` searches the question bank, accessible library documents and personal candidates.
- `/联网找题 芯片验证工程师` also allows one external lookup if local results fall short. Use a public job title only. The search service receives a normalized role keyword and an interview-question suffix. Chat history, answers and resumes are excluded.
- API clients can POST `{"role_title":"芯片验证工程师","allow_web":true,"limit":5}` to `/api/v1/interviews/question-bank/discover`. The chat messages API also accepts this object as `question_search` alongside `content`. Check `web_status` for coverage, cache use or search failures.
- For a web result, PUT `{"feedback":"useful"}` to `/api/v1/interviews/question-bank/candidates/{source_id}/feedback`. Use `irrelevant` or `incorrect` to hide it and `null` to undo feedback.
- In the same chat, send `/有用 2`, `/不相关 2`, `/有误 2` or `/撤销反馈 2` for web question 2. Consecutive ratings keep the displayed numbers. A new answer or empty lookup ends the previous list.
- Send `/抽题 游戏策划` to practice useful questions for one role or `/抽题` for all your roles. Unseen questions come first, followed by the least recently drawn. Drawing never calls the search service or creates an interview score.

Web questions are excerpts from search results. They carry source links and never count toward assessments or shared question-bank entries. Useful candidates rank first among web results for that account and role. Unrated candidates stop appearing after seven days. Stored feedback and past chat citations survive this display window.

## Personal practice and review

The following routes require a signed-in account. The API only reads that account's records.

| Request | Result |
| --- | --- |
| `GET /api/v1/interviews/question-bank/candidates` | Personal web inventory, including hidden ratings. Supports `feedback`, `shared_only`, `page` and `page_size`. |
| `GET /api/v1/interviews/mistakes` | Completed interviews with an answered initial score below 75. Filter by `topic_key`, `status`, `page` and `page_size`. |
| `GET /api/v1/memory/review-queue` | Topic mastery, next review, priority reasons and a ready-to-submit `practice` body for `POST /api/v1/interviews/sessions`. |
| `POST /api/v1/memory/recompute` | Rebuild current evidence and scheduling, including records created before this upgrade. |

The mistake notebook excludes skipped questions, flagged demos and audio scores based solely on answer length. A `pending` item links to a retry. A retry below 75 leads to `needs_practice` and suggests a focused session for known topics. A `passed` retry clears that attempt. Mastery is assessed separately.

Focused practice rotates through unseen questions first. Among the 36 most
recent prompts, answered or evaluated questions stay out of the focused pool.
An unanswered draft can be drawn again when unused options run out. A targeted
weakness review excludes all recent prompts, including drafts.

Scored answers from mock interviews and recorded interviews in the last 180 days drive scheduling. Each distinct UTC practice day can advance the interval once. The intervals are 1, 3, 7, 14 and 30 days, capped by evidence status. A score below 75 resets the interval. Upcoming interviews can bring a review forward. Removing a memory source recalculates its effects while retaining the original interview record.

## Contributing a web question

Ratings are private by default. To contribute, rate an item and then send `/贡献 2` using its displayed number. A contribution includes the public excerpt, source hostname and current vote. Use `/撤回贡献 2` to withdraw the vote across roles while keeping the private rating. Editing or clearing a shared rating also withdraws that vote. The shared demo account cannot contribute.

For the API, send `PUT /api/v1/interviews/question-bank/candidates/{source_id}/contribution`.
Copy the exact question text, full URL and current feedback from the item the
user reviewed. For example, a request to share a positive rating looks like this.

```json
{
  "enabled": true,
  "displayed": {
    "question_text": "How does a database index affect writes?",
    "url": "https://example.org/database-indexes",
    "feedback": "useful"
  }
}
```

If any of these fields changed, the API returns HTTP 409. Reload the item and
ask for confirmation again. To withdraw, send `{"enabled":false}` to the same
endpoint.

The private record retains account ownership for revocation and deduplication. Reviewers see an aggregate once three accounts contribute the same normalized question. Each account counts once across roles. The queue excludes account identifiers, search labels, URL paths, answers and personal files. The ranking score is `round(100 × (useful + 1) / (votes + incorrect + 2))`. This is a prioritization heuristic. Accuracy still requires human review.

### Operator review

<details>
<summary>Moderation commands, review criteria and a sample decision</summary>

Run these commands from `api/` against the intended database. In Compose, prefix each command with `docker compose exec api` from the project root and use a file path inside the container. There is no public moderation API.

```sh
python -m app.scripts.review_questions pending --limit 30 --offset 0
python -m app.scripts.review_questions topics --query redis
python -m app.scripts.review_questions decide --input decision.json
python -m app.scripts.review_questions history
```

Copy the fingerprint from the pending output. Verify the source independently, write a fresh question and supply a public role label. A publication requires at least two thirds useful votes. If any contributor marked an error, resolve it and include `"reports_checked":true`. The editor rechecks eligibility before saving.

```json
{
  "decision": "approve",
  "fingerprint": "<replace with 64 lowercase hex characters from pending>",
  "reason": "已核对恢复边界并补充可评分的故障场景",
  "role_title": "缓存中间件工程师",
  "question_text": "Redis 重启后要求尽可能减少数据丢失，你会怎样选择持久化策略并验证恢复结果？",
  "topic_key": "redis.persistence",
  "difficulty_level": 2,
  "reference_outline": "比较快照和追加日志的风险窗口，说明刷盘策略的影响，并设计重启恢复演练。",
  "rubric": [
    {"point": "策略选择", "detail": "比较快照周期和日志刷盘频率", "weight": 60},
    {"point": "恢复验证", "detail": "设计故障演练并比对恢复结果", "weight": 40}
  ]
}
```

- `approve` adds a scored question to the official bank. Choose a controlled topic, a difficulty of 1–3 and 2–8 distinct criteria totaling 100.
- `practice` publishes an ungraded role-specific exercise for local discovery. Omit `topic_key`, `difficulty_level`, `reference_outline` and `rubric` when using this option.
- `reject` closes the candidate. Supply only `decision`, `fingerprint` and `reason`.

Pending votes are computed live. After a decision, the aggregate snapshot and any independently written question remain even if someone withdraws a contribution. Reviewed practice questions never feed the scoring engine.

</details>

## Tech Stack

- **Frontend**: [Next.js 16](web/package.json) (App Router), React 19, TypeScript, Tailwind CSS 4, dnd-kit, React Markdown
- **Backend**: [Python 3.11+](api/pyproject.toml), FastAPI, SQLAlchemy 2.0 Async, Alembic, Pydantic v2, Playwright
- **Database**: PostgreSQL 16 + `pgvector`
- **Deployment**: [Docker Compose](docker-compose.yml) + [Nginx](nginx/default.conf)

## License

MIT
