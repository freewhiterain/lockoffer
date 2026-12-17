# LockOffer

AI-powered career copilot with deterministic long-term memory, Diff-based resume studio, voice mock interviews, real interview audio debriefs, and 48-hour pre-interview sprint packs.

## Core Capabilities

- **Deterministic Long-Term Career Memory**: 5-layer evidence-grounded memory architecture with controlled topic taxonomy, verbatim quote verification, Bayesian mastery estimation, forgetting decay, and evidence gates.
- **Resume Studio & Smart One-Page PDF**: Unified JSON Schema editor with 6 handcrafted Chinese templates, inline AI Diff review (anti-hallucination), JD gap matching, and pixel-perfect Playwright PDF export.
- **Adaptive Mock Interviews & Audio Debriefs**: 5-quota deterministic interview blueprint, days-until-interview strategy, immersive voice room, initial-vs-retry answer comparison, and multi-dimensional ECharts review reports.
- **JD Inbox, Kanban Board & Schedule Conflict Detection**: Structured JD parsing, drag-and-drop application pipeline, conflict-aware interview calendar, and automated 48-hour sprint packs.
- **Library RAG & Memory-Aware Chat**: PostgreSQL + `pgvector` hybrid RRF retrieval with clickable source citations.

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

## Tech Stack

- **Frontend**: Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn/ui, Framer Motion, React Flow, ECharts
- **Backend**: Python 3.11+, FastAPI, SQLAlchemy 2.0 Async, Alembic, Pydantic v2, Playwright
- **Database**: PostgreSQL 16 + `pgvector`
- **Deployment**: Docker Compose + Nginx

## License

MIT
