# LockOffer

AI-powered career copilot with deterministic long-term memory, Diff-based resume studio, voice mock interviews, real interview audio debriefs, and 48-hour pre-interview sprint packs.

## Core Capabilities

- **Deterministic Long-Term Career Memory**: 5-layer evidence-grounded memory architecture with controlled topic taxonomy, verbatim quote verification, Bayesian mastery estimation, forgetting decay, and evidence gates.
- **Resume Studio & Smart One-Page PDF**: Unified JSON Schema editor with 6 handcrafted Chinese templates, inline AI Diff review (anti-hallucination), JD gap matching, and pixel-perfect Playwright PDF export.
- **Adaptive Mock Interviews & Audio Debriefs**: 5-quota deterministic interview blueprint, days-until-interview strategy, immersive voice room, initial-vs-retry answer comparison, and multi-dimensional ECharts review reports.
- **JD Inbox, Kanban Board & Schedule Conflict Detection**: Structured JD parsing, drag-and-drop application pipeline, conflict-aware interview calendar, and automated 48-hour sprint packs.
- **Library RAG & Memory-Aware Chat**: PostgreSQL + `pgvector` hybrid RRF retrieval with clickable source citations.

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

With the demo running locally and mock providers enabled, run
`python scripts/smoke_test.py --base-url http://localhost` from the repository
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

## Tech Stack

- **Frontend**: Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn/ui, Framer Motion, React Flow, ECharts
- **Backend**: Python 3.11+, FastAPI, SQLAlchemy 2.0 Async, Alembic, Pydantic v2, Playwright
- **Database**: PostgreSQL 16 + `pgvector`
- **Deployment**: Docker Compose + Nginx

## License

MIT
