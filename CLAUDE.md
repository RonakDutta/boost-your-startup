# CLAUDE.md

Guide for Claude (and other coding agents) working on this repo. Read it fully before changing anything; `AGENTS.md` points here. Keep it current: **every time you finish a piece of work, update the Status section, commit and push.**

---

## 1. The project in one minute

**Agentic Co-Pilot**: a B.Tech minor project (GGSIPU USAR) where cooperating AI agents help with two jobs:

| Pillar (UI name) | API intent | What it does |
|---|---|---|
| **Startup Assistance** | `idea_validation` | Checks an idea against the web, **real research papers**, and a devil's advocate; scores it with a fixed rubric; writes a PRD, diagrams and a roadmap. The **Prototype Builder** (Prototype tab) then codes a tiny FastAPI + HTML app from the PRD, tests it, runs it and monitors it. |
| **Codebase Evaluation** | `codebase_analysis` | Reads a Python repo (local path or GitHub URL), finds the code behind a bug or question, shows what a change would break, and has a critic verify every answer against the real files. Read-only. |
| **Failure Simulator** | `failure_analysis` (only via `force_intent`) | Finds failure points in a Python repo with 11 fixed checks (each a CWE type), shows which entry points each failure reaches (call graph) with a short scenario, links each kind of failure to **live research papers**, and suggests fixes that a code critic checks. Read-only. |

The user's goal: **impress teachers in a viva**. The teachers care mostly about research, so **from Nov 2026 the direction is "less tech, more research"**: keep features modest, and make every feature show its research basis (papers found live, CWE, the literature table on the landing page). That only works if everything shown is real and checkable, so honesty is a hard rule (section 2).

---

## 2. Rules from the user (do not break these)

**Honesty**
- Never add hard-coded "results", fake citations, invented papers or invented fixes. Benchmarks compute what they print; report bad numbers as they are.
- Anything not written by the AI is labelled (`generation_source: "fallback"`, trace `status="warning"`). Scores are computed in code, and the UI says so.
- **Never show the word "fallback" to a user** (user, Nov 2026): not in the UI, trace text, reports, generated prototype files or README prose. Say "built-in version", "built-in (no AI)" or "built-in starter app". The internal keys and values (`generation_source: "fallback"`, `fallback_reason`, `used_fallback`) stay as the data contract; `plainText()` in `ui.jsx` also rewrites the word as a safety net.

**The research-paper check is the headline feature.** Keep it prominent in every UI: closest paper with links (page / PDF / DOI), every matched paper with links, novelty index, similarity map, "where the paper is stronger" vs "what your idea adds", Related Work + BibTeX.

**UI style (the user rejects "AI-looking" design)**
- No pill shapes, no status dots, no pulsing or animated effects, no gradients, no uppercase letter-spaced labels, no fancy or serif display fonts, no arrows in buttons, no glow/shadows. Flat, square-ish corners (4-6px). Fonts: the computer's own system font (Segoe UI / San Francisco / Roboto) and system mono (Consolas / Menlo) for code only. The user rejected Inter and the bundled web fonts as "Claude-style"; do not add web fonts back.
- **Less text.** The teacher did not read long pages last time. Numbers and short labels first; details behind "Show more" / "How is this computed?".
- **Language:** easy to read but not childish. Keep a few real terms (AST, embeddings, call graph, novelty index) with a short explanation; no heavy jargon or buzzwords; no em dashes in user-facing text.
- **Do not show that the app uses an external API.** No "Groq", "free tier", "free tokens", "API key" or rate-limit wording in the new UI. Use neutral wording ("AI engine", "AI model", "busy"). Engine state is only shown as a corner toast when something is wrong, never as a header line. Model ids are shown without the provider prefix (`modelName()` in `ui.jsx`); backend step text goes through `plainText()`.

**Process**
- Push finished work to the session branch quickly, and record it in this file (Status + Backlog).
- Never commit `.env` (it holds the user's real key; it is gitignored).

---

## 3. Commands

```bash
pip install -r requirements.txt
python app.py                                   # http://127.0.0.1:8000  (new UI at /, old UI at /legacy)
GROQ_API_KEY= pytest -q                         # 148 pass, 3 live smoke tests skip without a key
python evaluation/compare_baseline.py           # naive vs AST chunking (computed)
python evaluation/retrieval_benchmark.py        # BM25 / vector / hybrid Top-1, Top-3, MRR
python evaluation/free_tier_budget.py           # token plan vs the model limits (no quota used)

cd web/react-app && npm install && npm run build   # rebuild the UI into dist/ (committed, served by FastAPI)
cd web/react-app && npm run dev                    # dev server on :5173, proxies /api to :8000
```

- Run tests with `GROQ_API_KEY=` (empty): `python-dotenv` does not override a variable that is already set, so the real key in `.env` stays out of tests. `tests/conftest.py` also disables the disk cache, usage ledger, run limiter and live paper search (`PRIOR_ART_ENABLED=0`, `PAPER_CACHE=0`), and uses a temp sessions DB. Keep tests hermetic: no network, no key.
- `UI=legacy python app.py` serves the old single-file dashboard at `/` instead of the new UI.
- After any change under `web/react-app/src`, run `npm run build` and commit `dist/` too (the user runs `python app.py` without Node).

---

## 4. How it works

### Startup Assistance pipeline (`OrchestratorAgent._execute_idea_pipeline`)
```
Idea brief ─┬─ Market search (web) ── Devil's advocate ── Judge ──┐
            │        └──────── Roadmap (worker thread) ───────────┼── Scorecard (code) ── PRD + diagrams ── Report (14 sections)
            └─ Research papers (worker thread: arXiv · Semantic Scholar · OpenAlex) ──┘
```
7 LLM calls per run, about 15.9k tokens reserved (fits the pooled per-minute budget of 3 models). The scorecard is deterministic and takes prior-art novelty into Defensibility.

### Codebase Evaluation pipeline (`_execute_codebase_pipeline`)
```
(clone if GitHub URL) → AST index (cached) → hybrid retrieval (BM25 + MiniLM, RRF)
  → call-graph facts for the top symbol (blast radius + flow trace, no AI)
  → question mode (bug / impact / explain, regex) → Diagnosis (1 LLM call, line-numbered code)
  → Critic (no AI: file, symbol, lines, retrieved, quote-vs-disk, fix compiles) → at most one revision
```

### Prototype Builder (`agents/prototype_agent.py` + `agents/prototype_blueprints.py` + `tools/prototype_sandbox.py`)
**Normal path (Phase 8):** the AI makes ONE small JSON "app design" call (`DESIGN_PROMPT`, ~2.6k max tokens): kind (`monitor` readings per group with spike/threshold flags, `review` text/code scored against checks, `tracker` statuses, `booking` slots with no double booking, `shop` online store, `split` shared costs with balances and settle-up, `listing` directory with 1-5 star ratings), fields (shop up to 8), 3-12 sample records and the rule. `blueprints.normalize()` cleans it (field names, limits, conflicting checks, double-booked seeds) and `blueprints.render()` generates features.py, index.html and test_features.py (7-9 tests that pass by construction). No Code Fixer call is needed. AI down → `default_design()` picks a kind from keywords in the idea (the 8 demo ideas in `IDEA_EXAMPLES`: water meter and energy → monitor, AI code reviewer → review, rubber products store → shop, tractor booking → booking, hostel complaints → tracker, bill splitter → split, home tutor finder → listing; `test_every_demo_idea_in_the_ui_gets_its_own_app_kind` reads the list from `App.jsx`), labelled as built-in.
- **Main view per kind (Phase 15):** a full-width card above the records table (`_EXTRA_TITLE`, JS `extra()`): monitor = alerts strip + readings-over-time chart per group (status-coloured bars, average line, hover readout, legend; the water/energy samples are a week of readings with one spike and one high reading today); review = results grid (submission x check) + code viewer marking lines that break a check; tracker = board with a lane per status and Move buttons; booking = day planner (resources x slots, a free slot fills the form). Tables show 12 rows, then Show all.
- **Shop (Phase 14):** its own storefront page (`_shop_page`, layout `store`): category tabs, filters for every other choice field, search, sort, product cards with drawn SVG pictures (shape picked from product words: ring, wheel, hose, glove, belt, mat, sheet, shirt, book, device, bottle, bag, box), a cart priced on the server (`POST /api/quote`: bulk discount per product, then GST/tax, then delivery with a free-over threshold), checkout with name + 6-digit pincode (`POST /api/orders`, stock goes down, minimum order and overselling refused), recent orders, a seller form, and 2 sample orders placed by the real code. Rule: name/category/price/stock fields, optional `unit_field` and `moq_field`, currency, tax_percent, bulk tiers (each needs more units and a bigger discount), delivery_fee, free_delivery_over, low_stock_at. Records route is always `/api/products`. Without the AI, `_default_shop()` has sample catalogues for rubber products (material, Shore A hardness, unit, minimum order), clothing, food and spices, phone accessories, books and stationery, and a general store. Works for any store when the AI is on. AI answers `"kind": "custom"` → the old full-code path below. **The UI never says "template"**: files show "Generated for this idea" (`written_by: generated`), main.py shows "Base server file" (user's choice, Nov 2026).

Full-code path (only for "custom"):
```
PRD (session) → Spec Planner (top 3 requirements, code) → Code Writer (1 AI call: features.py, static/index.html, test_features.py)
  → Safety Check (AST import allowlist, no eval/exec/open/dunders, no outside scripts) → Compiler → Page Check (page /api paths vs routes) → Test Runner (pytest subprocess)
  → Code Fixer (0-1 AI call with the real error output) → App Runner (uvicorn on 127.0.0.1) → Endpoint Checker (every GET from /openapi.json)
```
- `main.py` (server + request log for the monitor) and `static/base.css` are fixed templates (`agents/prototype_templates.py`); the AI only writes the three idea-specific files.
- Unsafe or non-compiling code after one fix → labelled built-in "MVP planner" prototype (`generation_source: "fallback"`). Failing tests after the fix are shown as they are (the app still runs).
- Sandbox: `~/.agentic-copilot/prototypes/<id>/` (`PROTOTYPE_DIR`; outside the project because `python app.py` auto-reloads on .py changes in the project, which used to kill every prototype right after it started), minimal env (no API key, no proxy), CSP on the page, one prototype running at a time, auto-stop after `PROTOTYPE_TTL_SECONDS` (20 min), stopped on server shutdown (FastAPI lifespan; `atexit` does not run on SIGTERM).
- Monitor = the prototype's own `requests.log`; requests from the builder's checks carry `X-Prototype-Check` and are counted apart from people.
- Budget: `prototype` 4800 max tokens (reasoning tokens count too), `prototype_fix` 4000; both fit one model's 8k/minute. Calls use `min_answer_tokens` (never shrunk below 4000/3000: a shrunk code answer is cut off; it waits up to 65 s for a window instead), `use_cache=False` (Build again = new code) and `timeout=90`. Cut-off answers (`finish_reason == "length"`) are never cached anywhere.
- A file missing or cut off in the answer goes to the Code Fixer (asked for just that file), not straight to the fallback. `runtime_check()` fails the build with a clear pip message if fastapi/uvicorn/pytest/httpx cannot be imported in the sandbox env (site-packages dirs are passed via PYTHONPATH so `pip install --user` setups work).

### Failure Simulator (`agents/failure_agent.py` + `tools/failure_checks.py` + `tools/failure_solutions.py`)
Idea (user, Dec 2026): find where the product can fail, then use research papers to find the solution.
```
(clone if GitHub URL) → AST index → Failure Scanner (11 AST checks, CWE each, test files skipped, secrets masked)
  → Failure Spread (ChangeImpactAgent callers + entry points; scenario text from a per-type template, no AI)
  → Solution Research (top 5 failure kinds; each kind has 2-3 known code-level solutions in `failure_solutions.SOLUTIONS`;
    one query per solution on arXiv/S2/OpenAlex; a paper backs a solution only if it names the technique (`words`),
    and for general techniques also the failure (`need_failure`); MiniLM/TF-IDF similarity paper x solution)
  → Solution Ranking (code, no AI): score /100 = research support 50 (papers backing it, full at 3)
    + paper match 30 (best similarity, relative to the best option) + work needed 20 (small 20, medium 10, large 0);
    tie = less work. Papers numbered R1.. with the chosen option's first. Key sentence per paper picked for its solution.
  → Fix Writer (1 AI call, `failure_fix` 3k tokens, most serious point per kind, max 5): code for the chosen
    solution + `settings[]{name, value, why}` (values the fix uses) + `why_it_works` citing [R..]
  → Fix Critic (fix parses, the same check no longer fires, each setting value appears in the code, [R] citations must
    be papers of the chosen solution, abstract support ratio)
```
- This answers the teacher's viva question "on what parameters is the solution chosen?": the three score parameters, then the four code checks. Weights are a design choice; the UI says so ("How a solution is chosen").
- Readiness `if_fixed` and per-kind `readiness_gain` = the same readiness formula with those kinds removed ("if the chosen solutions are applied at every place").
- Options are code fixes only (no "run a scanner" process advice): the Fix Writer must be able to write the chosen option as code.
- Readiness = 100 - 8 per high, 4 per medium, 1 per low, each kind counted at most twice (computed in code). The demo repo `sample_startup_repo/` (CampusEats, made up) has 12 planted failure points of 9 kinds and scores 31.
- No AI: the chosen solution in words, its starting `settings` from the catalogue (labelled "common starting value") and a sentence from the top paper's abstract, labelled fallback. `failure_simulator.research_enabled` overrides `PRIOR_ART_ENABLED` (tests).
- Started from the Prototype tab too ("Check for failure points", `copilot:failure` event). Route `#/app/failure`.

### API (FastAPI, `app.py`)
| Endpoint | Purpose |
|---|---|
| `POST /api/run/stream` | **Used by the new UI.** Runs a pipeline and streams SSE events: `start`, `trace` (each agent step as it is recorded), `llm` (each model call: model, tokens, latency, cached), `heartbeat`, then `result` (full state) or `error`. |
| `POST /api/run/cancel` | `{run_id}` (from the `start` event): stops a streaming run before its next agent step. Closing the stream does the same. |
| `POST /api/prototype/build/stream` | `{session_id}` of a finished idea run: builds the prototype, same SSE events; `result.final_output` = the build. |
| `GET /api/prototype/{id}` · `/status` · `POST /start` · `/stop` · `GET /download` | Saved build + live monitor; start/stop the app; source as zip. |
| `POST /api/query` | Same run, single JSON response (legacy UI, scripts). |
| `POST /api/followup` | Follow-up questions on a session (`@idea`, `@market`, `@roadmap`, `@critic`, `@planner`, `@navigate`, `@diagnose`). |
| `POST /api/inspect-repo` | Index a local folder or clone a GitHub URL; returns file/function counts. |
| `GET /api/health` | Engine status, model chain, call metrics, rate-limit state. |
| `GET /api/sample-repo-path`, `/api/graph`, `/api/graph/run`, `/api/agents`, `/api/session/{id}`, `/api/kb/lookup` | Helpers. |

### `final_output` data contract (what the UI reads)
- **Idea:** `project_title`, `problem_statement`, `core_value_prop`, `target_personas`, `mvp_features`, `competitors[]`, `tech_stack{layer: {choice, rationale, tradeoffs}}`, `citations[] (is_live)`, `scorecard{total_score, verdict, verdict_summary, categories[], evidence_confidence, ...}`, `kill_report{fatal_flaws[], bear_case_summary, ...}`, `reconciliation{verdict, must_have_mitigations, key_tradeoffs}`, `prd{product_vision, user_stories, functional_requirements, *_diagram_mermaid}`, `phases[]`, `risks[]`, **`prior_art`** (below), `provenance{section: llm|fallback|deterministic}`, `sections_13` (14 entries when prior art ran), `full_report_markdown`.
- **`prior_art`:** `papers[]{ref_id, title, authors, year, venue, abstract, url, pdf_url, doi, source, also_found_in, citation_count, similarity}`, `novelty_index`, `novelty_band`, `closest_similarity`, `evidence_confidence`, `similarity_backend`, `search_backend`, `queries`, `comparisons[]{ref, what_it_does, overlap, paper_is_stronger_at, idea_adds, overlap_level, abstract_support}`, `research_gap`, `positioning`, `related_work`, `ieee_references[]`, `bibtex`, `similarity_map[]{label, x, y, is_idea, similarity}`, `verification{comparisons_kept, invalid_refs_dropped, citations_removed, avg_abstract_support}`, `notes[]`, `generation_source`.
- **Prototype build:** `id`, `title`, `path`, `generation_source`, `fallback_reason`, `repaired`, `build_mode (design|full)`, `app_kind`, `spec{requirements[]}`, `files[]{path, lines, written_by: generated|ai|fallback|template, content}`, `checks{safety_ok, compile_ok, tests{ok, passed, failed, errors, total, output, duration_ms}, server{ok, url, port, ms, error}, endpoints[]{method, path, status|null, ms}}`. Monitor status: `state (running|crashed|stopped)`, `url`, `uptime_s`, `auto_stop_in_s`, `requests_visitors`, `requests_checks`, `server_errors`, `client_errors`, `avg_ms`, `recent[]`, `recent_errors[]`, `server_log[]`.
- **Failure:** `type: failure_analysis`, `summary`, `readiness{score, band, formula, penalties[]}`, `counts{high, medium, low, total, files_scanned}`, `failure_types[]{type, title, cwe, cwe_name, cwe_url, severity, why, fix, count}`, `findings[]{id, type, title, severity, cwe, file_path, line, symbol, code_line, context_start, context_code, callers[], entrypoints[], scenario}`, `readiness.if_fixed`, `solutions[]{type, title, cwe, severity, count, queries, searched, relevant, dropped, chosen, choice_reason, readiness_gain, options[]{key, name, how, work, query, refs, paper_count, match, match_vs_best, score, parts{support, match, work}, chosen}, papers[]{ref, title, authors, year, venue, url, pdf_url, doi, source, similarity, abstract, key_sentence, ieee, backs[]}, fix}`, `solution_formula`, `fixes[]{id, type, solution, what_can_go_wrong, fixed_code, fix_hint, why_it_works, cited_refs, settings[]{name, value, why, source, in_code}, generated_by, checks{compiles, failure_gone, settings_in_code, citations_valid, abstract_support}}`, `verification`, `notes`, `generation_source`, `provenance`.
- **Code:** `summary`, `question_mode`, `candidates[]{rank, file_path, symbol_name, line_start, line_end, confidence, why_problematic, wrong_code, recommended_pattern, explanation_of_change, generated_by, verification{file_exists, symbol_exists, lines_in_bounds, in_retrieved_evidence, quote_matches_disk, fix_compiles}}`, `critic{grounding_score, is_valid, total_checked, total_verified, code_quote_matches, fixes_compiling, fixes_checked, flags}`, `impact{target_symbol, risk_level, blast_radius_score, direct_callers[], indirect_callers[], affected_tests, affected_entrypoints, mermaid_diagram, recommendations}`, `flow{hops[]}`, `retrieved_locations[]`, `indexed_summary`, `retrieval_backend`, `local_repo_path`.

---

## 5. Code map

**Backend**
- `app.py`: endpoints above; serves `web/react-app/dist` at `/` (assets at `/assets`), legacy at `/legacy`; per-client `RUNS_PER_MINUTE`; `ALLOWED_REPO_ROOTS`.
- `core/config.py`: every setting (env vars). Default models in `DEFAULT_*_MODEL`; limits `FREE_TIER_RPM/RPD/TPM/TPD`; prior-art keys `SEMANTIC_SCHOLAR_API_KEY`, `OPENALEX_API_KEY`, `OPENALEX_EMAIL`, `PRIOR_ART_ENABLED`, `PAPER_CACHE`.
- `core/llm.py`: model client. Model-chain rotation, header-aware budgets, local `_UsageLedger`, reasoning kwargs per family, `<think>` stripping, memory + SQLite cache, `force_offline()` (**thread-local**: it does not reach worker threads), `AGENT_MAX_TOKENS`, `recent_calls` (feeds the SSE `llm` events).
- `agents/workflow_state.py`: `AgentWorkflowState.add_trace()` (thread-safe) calls `listener` (set via `orchestrator.process(on_trace=...)`) for live streaming; `cancel_event` + `RunCancelled` implement Stop (checked in `_run_step`).
- `agents/orchestrator.py`: `process()` = `new_state → classify → execute_track → finalize` (also the LangGraph nodes in `agents/graph.py`). `_run_step` re-runs a crashed step offline. `classify_code_question()`, `_structural_analysis()`, `_collect_prior_art()`, `_compile_13_sections()`.
- `agents/prior_art_agent.py` + `tools/paper_search.py`: queries from the idea (no LLM) → parallel search (arXiv relaxed AND → pair-OR variants; S2; OpenAlex) → title dedupe → 7-day cache `.cache/papers.sqlite` → MiniLM rerank (TF-IDF fallback) → novelty `100 x (1 - (0.6 x closest + 0.4 x mean top-3))` → PCA map → ONE LLM comparison over the top 5 abstracts → deterministic citation critic → IEEE refs + BibTeX. Never invents papers.
- `agents/feasibility_scorecard.py`: 7-category rubric, live citations only, evidence confidence, verdict reconciled with the Judge, prior-art penalty (-2 very close / -1 closely related, skipped when paper evidence is Low).
- `agents/diagnosis_agent.py`, `agents/critic_agent.py`, `agents/change_impact_agent.py`, `agents/flow_trace_agent.py`, `agents/code_nav_agent.py`: code track.
- `agents/idea_agent.py`, `market_agent.py`, `kill_agent.py` (+ reconciler), `prd_agent.py`, `roadmap_agent.py`: idea track. Every result has `generation_source` + `fallback_reason`.
- `agents/conversation_session.py`: follow-up engine, `SessionManager` (LRU + TTL + SQLite).
- `agents/prototype_agent.py` (builder + prompts), `agents/prototype_templates.py` (main.py, base.css, fallback app), `tools/prototype_sandbox.py` (safety check, compile, pytest, process manager, monitor, zip).
- `agents/failure_agent.py` (Failure Simulator pipeline), `tools/failure_checks.py` (checks, CWE catalogue, readiness, fix check), `tools/failure_solutions.py` (2-3 known solutions per failure kind with search query, word patterns, work, starting settings; score formula), `sample_startup_repo/` (demo repo with planted failure points; do not "fix" it).
- `indexer/`: `ast_parser.py`, `bm25_search.py`, `vector_search.py` (MiniLM once per process), `hybrid_retriever.py`, `index_cache.py`, `github_ingest.py`.
- `tools/search_tool.py`: Tavily → `ddgs` → DDG Instant Answer → labelled offline references.

**New UI (`web/react-app/src`, React 18 + Vite, no Tailwind, system fonts, no web fonts)**
- `Landing.jsx`: start page at `/` (project sheet, two tools, the real pipeline graphs, chatbot comparison table). "Open the app" goes to `#/app` (or `#/app/code`); clicking the name in the app header goes back. Keep its facts true when the pipeline changes.
- `App.jsx`: header (project name, three plain text tabs with an accent underline, theme toggle; no logo mark, no engine line: user, Nov 2026). `EngineToast` shows a small dismissable note in the corner only when the server is offline, the AI engine is off, or it is busy (closed state kept per browser session). `StartupPage`, `CodePage`, "Why not just ask a chatbot?" cards. Both pages stay mounted so a run survives switching. `useRun.js`: SSE run state (`useRun(url)`, also used for prototype builds).
- `api.js`: `streamRun()` (fetch + SSE parser), `getJSON`, `postJSON`.
- `pipelines.js`: graph definitions matched to trace `agent_name`s; `nodeStates()` derives done / working / fallback from real events and the dependency graph.
- `components/charts.jsx`: flat charts with a hover readout, theme colours only (works in dark mode): `HBars` (incl. stacked `parts` + `legend`), `SplitBar`, `Columns`, `yearColumns()`, `Timeline`, `FlowGraph` (columns of nodes + edges, hover highlights a path). Used by the Failure Simulator (points split, kinds, files, spread graph, research results, years, fix checks), Research papers tab (similarity per paper, papers per year, overlap split) and Plan tab (roadmap timeline). Follow the dataviz rules: thin bars (14px), 4px rounded ends, 2px gaps in stacks, legend for 2+ series, text never in the data colour, no rings/gauges, details in "Table view".
- `components/`: `PipelineGraph` (SVG agent graph), `RunPanel` (live graph + step log + AI calls), `TraceView` ("How it ran" tab), `FollowUp`, `ui.jsx` (Tag, Source, Bar, Score, More, Markdown via marked + DOMPurify, Mermaid lazy-loaded with `securityLevel: 'strict'`, `modelName`, `plainText`).
- `startup/StartupResult.jsx` (tabs: Overview, Research papers, Scorecard, Market, Risks, Plan, Prototype, How it ran), `startup/Prototype.jsx` (live build graph, stats, live preview iframe, monitor polled every 2 s, checks, code viewer, zip, "Review with Codebase Evaluation" via a `copilot:review` window event), `startup/Papers.jsx` (spotlight, novelty, similarity map, paper list, comparisons, gap/positioning, Related Work, BibTeX).
- `failure/FailureResult.jsx` (tabs: Overview with readiness and CWE table, Failure points with "If it fails" and callers, Solutions: "How a solution is chosen" box, score chart of every option, per kind an options table (papers, match, work, score), the chosen solution with settings, checks and before/after code, and its papers; How it ran). `FailurePage` lives in `App.jsx`.
- `code/CodeResult.jsx` (tabs: Overview, Findings with verification checks and before/after code, Impact, How it ran).
- `styles.css`: design tokens (light default, dark via `data-theme`), flat components. Palette: grey background, blue accent (changed from beige/orange so it reads less like an AI product).
- Legacy UI: `web/templates/index.html` (kept at `/legacy`, not developed further).

---

## 6. Conventions

1. **Provenance:** new agent output gets `generation_source` and appears in `final_output["provenance"]`. Fallback trace steps use `status="warning"`.
2. **Budget:** a new LLM call needs an `AGENT_MAX_TOKENS` entry sized to its schema; `python evaluation/free_tier_budget.py` must still fit an idea run in the pooled per-minute budget (now ~15.9k of 24k). Prefer deterministic code over another LLM call. Do not route to `llama-3.1-8b-instant`.
3. **Trace steps:** the new UI matches nodes by `agent_name` (see `pipelines.js`); if you rename an agent or add a step, update `pipelines.js`. The legacy UI only shows steps with `details.thinking/findings`.
4. **Plain language:** prompts get `PLAIN_LANGUAGE_RULES`; no em dashes in user-facing text.
5. Agent-running endpoints are sync `def` (thread pool); the SSE endpoint runs the pipeline on its own thread.
6. Security: AI/web text is rendered as text, Markdown goes through DOMPurify, Mermaid runs in strict mode, links go through `SafeLink` (http/https only).

---

## 7. Status

### Phase 1: backend fixes (done, merged in PR #1)
Grounded prompts, deterministic critic with quote-vs-disk and compile checks, honest fallbacks, free-tier budgeting (ledger, per-agent max tokens, caches, model rotation), real search chain, scorecard counting live citations only, LangGraph running the real pipeline, computed evaluation scripts, 31 regression tests.

### Phase 3a: research papers + code-track fixes (done, branch `claude/happy-lamport-1iaat8`)
- Prior-art engine (sections 4-5), report section 14, scorecard novelty penalty, 11 tests (`tests/test_prior_art.py`).
- Code track was not broken in the backend (verified live on the sample repo and a GitHub clone). Fixed what looked broken: a demo prompt about code not in `sample_repo`, "blast radius" / "where is" questions forced into a bug answer (now question modes + call-graph facts), overflowing code panels.

### Phase 2: brand-new UI (done, same branch)
- New React app replaces the old Vite port (nothing kept from the old look); built `dist/` is committed and served at `/`.
- Real live progress over SSE (`/api/run/stream`): agent graph lights up from actual trace events; step log and per-call model/tokens/latency; no simulated delays.
- Startup: verdict screen (score, verdict, novelty, biggest risk, must-do, closest paper, score bars, provenance), Research papers tab (spotlight, links, PDF/DOI, novelty, similarity map, comparisons, gap/positioning, Related Work, BibTeX), Scorecard, Market, Risks, Plan (phases, Mermaid diagrams, requirements), How it ran.
- Code: verdict screen (grounding score, question mode, checks passed, top location, blast radius, repo size, critic bars), Findings (verification checks + before/after code with real line numbers), Impact (callers, flow, impact graph), How it ran.
- Follow-up chat on both. Light/dark theme. Works at 390px width (graph scrolls inside its box).
- DOMPurify + Mermaid strict mode (closes the old XSS gap). No CDN dependency in the new UI.
- Tab switching: see Phase 13 (the page now goes to the top of the new tab's content, not the top of the page).
- Tests: `tests/test_run_stream.py`; total 104 pass.

### Phase 3b: fixes from the "must fix" list (done, merged in PR #4)
- Roadmap records its own trace step from its worker thread with its real duration (`_roadmap_worker`), so the live graph shows it done while the debate runs. The join is a new `Report Compiler` step (mapped in `pipelines.js` and `graph.py`). `add_trace` now holds a lock (worker threads record steps).
- Stop really stops: `/api/run/cancel` + cancel on stream close; the pipeline raises `RunCancelled` before the next agent step and the UI says "Run stopped. No further agent steps will run."
- Provider name removed from `/docs` text, `/v1/models` and the two legacy UI messages.
- Dark mode checked with screenshots (overview, research papers, scorecard, plan): readable, tags and bars have enough contrast.
- Tests: 104 pass (roadmap step order, unique step ids, cancel mid-run, cancel 404).

### Phase 4: Prototype Builder + UI pass (done, merged in PR #4)
- Answer to the open question in old section 9: built, small (FastAPI + one HTML page, 3-5 endpoints, 3-6 tests). See section 4.
- UI: Prototype tab; calmer grey/blue palette, solid header with a plain "AC" mark, "Why not just ask a chatbot?" cards on both landing pages (answers the viva question), footer names the project; nodes that never ran show "not run".
- Verified in Chromium: offline fallback path (6/6 tests, 4/4 endpoints, preview, monitor, typing in the preview), the AI path with a stubbed model (3/3 tests, "Code written by AI", "Fix once: not needed"), review hand-off, light, dark and 390px.
- **Not yet verified with a real AI model** (no key in the cloud sandbox). First thing to check on the user's laptop: build a prototype for the three demo ideas and look at the generated page.
- Tests: 112 pass (`tests/test_prototype.py`: safety gate, spec, parsing, AI path, one repair with the real error, unsafe code falls back, API stream/monitor/stop/zip).

### Phase 5: Prototype Builder made to really run (branch `claude/wonderful-bell-xg4i7k`)
- **Root cause of "builds but does not run":** prototypes were written to `.prototypes/` inside the project; `python app.py` runs uvicorn with auto-reload, so writing `main.py` restarted the server, and the shutdown stopped the prototype (log: `StatReload detected changes in '.prototypes/<id>/main.py'`). Moved to `~/.agentic-copilot/prototypes`.
- AI path: full answer budget or wait (no shrunk, cut-off code), no caching of code answers, tolerant file parser, missing/cut file goes to the fixer, new deterministic Page Check, page skeleton in the prompt, realistic sample data.
- Sandbox env passes site-packages and Windows user folders (no secrets); runtime pre-check.
- `tests/conftest.py` now forces `LLM_DISK_CACHE=0`/`PAPER_CACHE=0` (a shell exporting them made 3-10 LLM tests fail on stale cache).
- Live check (real key, cloud): grocery-split idea → AI wrote 209 lines, 5/5 tests, 3/3 endpoints, app running with preview, 1 AI call, 3.5k tokens, 6.8 s build.

### Phase 6: landing page + plain fonts (same branch)
- New landing page (`Landing.jsx`): flat, no pills/gradients/dots; a bordered "project sheet" table, two tools side by side, the real idle pipeline graphs, a dark comparison band ("Can't a chatbot do this?"). Checked at 1280px, 390px and dark mode (no sideways scroll).
- Inter / JetBrains Mono / Instrument Serif removed (packages and imports); system font stack everywhere, including Mermaid. Favicon is the plain blue "AC" mark.

### Phase 7: Groq client tuning + must-fix items (same branch)
- `Groq(max_retries=0)`: the SDK's 2 hidden retries waited on a rate-limited model instead of rotating, and tripled timeouts.
- Per-call timeout = max(configured, 8 s + 1 s per 200 answer tokens): the user's `REQUEST_TIMEOUT_SECONDS=10` cut off normal 11-12 s answers (measured 11.5 s on gpt-oss-120b) and parked the model. `SLOW_MODEL_COOLDOWN_SECONDS` 180 → 60.
- `_ledger_wait(model, needed)` waits until enough bookings leave the minute window (it used to wait only for the oldest one, so big calls gave up after ~20 s).
- Prototype safety gap closed (FileResponse, StaticFiles, starlette, fastapi.staticfiles, getattr/setattr/delattr blocked in AI files).
- Unreadable prototype answer: one rewrite call with a format reminder (still max 2 AI calls), raw answer saved to `ai_answer.log`; parser accepts `~~~` and an outer ```` wrapper.
- Fallback idea title from the idea text ("Split Shared Grocery Bills", not "A Mobile App That"); Research papers tab says "Not checked" when the comparison fell back.
- Landing page uses the mid-term report: course ARP-455, student, guide, session, research gap (report 3.1), "Built on this research" with arXiv links (ids checked against arxiv.org).

### Phase 8: prototype app designs (branch `claude/pensive-darwin-8pzpug`)
- Prototype Builder now asks the AI for a short JSON app design instead of three code files (see section 4). One call of at most 2.2k tokens instead of 4.8k + 4k; the generated tests pass by construction.
- Without the AI, the three demo ideas still get a fitting app (water meter / energy: readings per flat with spike alerts; AI code reviewer: submissions scored on docstring, print, bare except, line length, length), labelled fallback. Checked in Chromium (screenshots of all three).
- Each prototype gets its own look: 7 colour themes x 3 layouts (dashboard, sidebar, banner) x 3 headers, all flat, via `data-theme/-layout/-header` on `<body>` and CSS variables in `base.css`. The AI picks it in the design (`look`); otherwise colour comes from words in the idea (water teal, energy amber, code indigo, farming green, health rose, complaints slate) and layout/header follow the colour, so the 3 demo ideas always look different. Downloading outside templates was considered and rejected: the page CSP blocks outside files, the demo must work offline, and licences.
- UI wording: "Code generated from your idea", "Generated for this idea", "Base server file"; no "template" on screen.
- Tests: 129 pass (`tests/test_prototype.py`: design path, AI-down keyword path, the 3 demo ideas + a tracker run their own generated tests, messy designs cleaned or rejected).
- **Not yet checked with a real key:** run the 3 demo ideas on the laptop and look at the AI's design (names, sample data).

### Phase 9: Failure Simulator + research focus (same branch)
- New third tool (see section 4). Header: Startup Assistance · Codebase Evaluation · Failure Simulator. Prototype stays a tab inside Startup Assistance (it needs the idea run); it has a "Check for failure points" button.
- Landing page: three tools, the Failure Simulator graph, two facts rows, a comparison row, and two verified sources in "Built on this research": Yuan et al., OSDI 2014 ("Simple Testing Can Prevent Most Critical Failures", USENIX link opened and checked) and MITRE CWE.
- Checked in Chromium on the demo repo without a key: 12 failure points, 15 live arXiv papers on 5 failure types, standard fixes labelled fallback; no sideways scroll at 390px.
- Tests: 135 pass (`tests/test_failure.py`: each check fires and its safe version does not, readiness cap, fix check, demo repo end to end with stubbed search, AI fixes checked by the critic, SSE endpoint).
- **Not yet checked with a real key:** the AI fixes (now the Fix Writer, Phase 16). Run the demo repo on the laptop.

### Phase 10: charts instead of text (same branch)
- User: "use more graphs, it is a lot of text". Added `components/charts.jsx` and replaced text blocks with charts (see section 5). Tables moved behind "Table view". Checked in Chromium, light and dark, no sideways scroll at 390px.
- Click-through ("click a chart item, land on it"): in the Failure Simulator, a kind bar, file bar or spread-graph box opens Failure points filtered to it (`focus {by: type|func|file|entry}` + "Show all" bar); research bars and "Research on this" scroll to and mark that kind's papers; "See the fix" marks the fix; "N found in your code" goes back. On the Research papers tab a paper's bar scrolls to it, marks it and opens its abstract. Marked items use the static `.picked` style (accent edge, no animation); `useScrollTo` scrolls without animation. All 9 paths checked in Chromium.
- Research results chart shows the relevance filter honestly: per failure kind, results shown / also named the failure / left out (`research[].relevant` added).

### Phase 11: header (same branch)
- Header redone: no "AC" logo mark (also removed from the landing nav; the favicon still uses it), the three tools as text tabs, engine status moved to a toast. Phones: tabs share the width on their own row; the repo field wraps (`.repo-row`). Checked light, dark and 390px.

### Phase 12: Boost Your Startup wording + "Why startups fail" data (same branch)
- Product name in the UI is now **Boost Your Startup** (descriptor: Agentic AI Co-Pilot). The project sheet keeps the report's official title. Landing copy follows the startup journey (idea, prototype, code, launch).
- `data/startup_failure_reasons.json`: CB Insights, "The top 9 reasons startups fail" (published 2026-03-05, data as of 2026-02-06, 385 of 431 VC-backed shutdowns since 2023 with known reasons; shares overlap). The 9 shares were read from the report's chart image (checked visually), 4 of them are also in its text. Each reason says honestly whether this project checks it (covered / partly / none; operations and leadership is "none", cash runway is only "partly").
- `tools/startup_failure_data.py`: `load()`, `check_text()`, `verify_live()` (fetches the report page, re-checks the 4 text figures and the sample size; cached 6 h). `GET /api/startup-failure-data?verify=1`. Live check on 2026-11-19: 4/4 match.
- UI: `components/WhyStartupsFail.jsx` (bar chart coloured by coverage, click a bar for how the project answers it, "Check against the source now"). Shown on the landing page (`#why-fail`), as a "Why startups fail" tab in Startup Assistance results (adds "Your idea against these reasons" from the scorecard, judge and papers), and as a one-paragraph note on the Failure Simulator page.
- If CB Insights publishes a new edition, update the JSON from the new report and keep the source fields true. Do not store the chart image (copyright); only the figures with the link.
- Tests: 138 pass (`tests/test_startup_failure_data.py`).

### Phase 13: UI scroll and highlight fixes (branch `claude/laughing-newton-2ne3ry`)
- Sub-tabs (`Tabs` in `ui.jsx`): when you switch tabs after scrolling down, the page jumps to the top of the new tab's content, right under the sticky tab bar (measured in a layout effect, no animation). If the bar is not stuck, nothing moves. The bar sticks under the real header height (`--topbar-h`, set by a ResizeObserver in `Header`; the header is taller on phones).
- Header tools: each tool remembers its own scroll position (`App.jsx`), so switching tools no longer leaves you mid-page on the other tool.
- Item picked from a chart (`.picked`): soft tint + thin accent border and a "Selected in the chart" label instead of the thick blue side bar. Chart clicks scroll the item's top under the sticky bars (`scroll-padding-top`, `useScrollTo(..., again)` re-scrolls when the same bar is clicked twice). Failure research key sentences use a plain quote box (`.quote`) instead of a blue side line.
- Research papers: hooks moved above early returns in `Papers.jsx` (React rule-of-hooks bug); fallback "Not assessed (LLM unavailable)" lines are hidden instead of shown; AI text goes through `plainText()` (also maps "LLM" to "AI").
- Backend: fallback PRD requirement titles were cut at 30 characters mid-word ("Core telemetry and ingestion p"); now shortened at a word boundary (max 60) in `prd_agent.py`.
- Landing page: students are Ronak Dutta and Vishal Dev (project sheet and footer).
- Checked in Chromium: light, dark, 390px; tab bar lands at the header line after a switch; tool switch restores scroll. Tests: 138 pass.

### Phase 14: e-commerce prototype + more app kinds (branch `claude/laughing-hypatia-d6rxdv`)
- New demo idea "Rubber products store" in Startup Assistance (`IDEA_EXAMPLES` in `App.jsx`).
- Prototype Builder: 3 new app kinds (`shop`, `split`, `listing`), see section 4. Shop has its own storefront page; split and listing use the generic page with their own side panels. Generated tests: shop 10-11 (exact quote numbers, stock goes down, overselling 409, minimum order 422, bad pincode 422), split 9 (balances sum to 0, settle-up clears them, payer must be a member), listing 9 (rating average, bad stars 422, unknown 404, category filter).
- New theme `orange` (rubber, crafts, spices). Fixed: `_ensure` could drop a field the rule already used when a design had 5 fields; "books" matched the booking keyword "book"; app names were cut mid-word at 40 characters; money in prototypes shows 2 decimals when not whole.
- Fallback idea title keeps who it is for ("E-commerce Website for Rubber Products Manufacturer" instead of "E-commerce Website for a Small"); the fallback value line is now the idea's own first sentence instead of a generic made-up line.
- "Fallback" wording removed from everything a user sees (see section 2); `retrieval_backend` value `tfidf-fallback` renamed `tfidf`.
- Checked in Chromium: rubber idea end to end in the app (idea run, prototype 11/11 tests, 4/4 endpoints, preview), checkout click-through (200 m hose: 10% bulk, GST 18%, free delivery, stock 1500 to 1300), 390px with no sideways scroll, no "fallback" text on any screen of the three tools. Tests: 144 pass.
- **Not yet checked with a real key:** the AI's shop design for the rubber idea (product names, prices, whether it fills unit/moq fields).

### Phase 15: demo ideas for every app kind + whole-project pass (same branch)
- 4 more demo ideas (Tractor booking, Hostel complaints, Bill splitter, Home tutor finder); all 8 run end to end in the app without AI: each picks its own app kind, every prototype passes all its tests (8-11) and starts.
- Older app kinds refined (see section 4: chart, results grid + code viewer, board, day planner); richer sample data (hostel complaints, tractor and lab bookings, 5 code submissions, a week of meter readings).
- Built-in idea brief (no AI) now lists MVP features for the idea's app kind (`KIND_FEATURES` / `mvp_features_for()` in `prototype_blueprints.py`) instead of the same IoT features for every idea; the requirements, roadmap and diagrams follow it.
- Fixed: a product idea that mentions code ("checks lab code with AST rules") was routed to Codebase Evaluation when sent without a repo (legacy UI, `/api/query`) and failed; now no repo + product description = idea (`_PRODUCT_IDEA` guard in `classify()`). Code track blast radius targeted the file name ("0 callers of py") when the top hit was a module-level chunk; now the first real function/class. Code page summary said "LLM" and cut the question mid-word; code result text now goes through `plainText()`. Landing: "Falls back" wording removed, prototype row lists the 7 app types.
- Checked in Chromium: every screen of the three tools in light, dark and 390px, no page errors, no sideways scroll.
- Known, not changed: without MiniLM (cloud) the TF-IDF paper similarity is tiny (about 0.02 for every paper) and ranks papers almost at random, and a module-level `main.py` chunk can rank first in code search. The demo laptop uses MiniLM; install `sentence-transformers` there.

### Phase 16: Failure Simulator finds solutions in research (branch `claude/jolly-edison-k2yf67`)
- User: the Failure Simulator felt odd (papers described the problem, fixes came separately). Now papers are searched for 2-3 known solutions per failure kind, a computed score picks one, and the AI writes only that solution as code (see section 4). Research + Fixes tabs merged into one Solutions tab; pipeline graph: Find solutions → Pick a solution → Write the fix → Check fixes.
- Live check in the cloud (OpenAlex answered, arXiv timed out, S2 429) on the demo repo: 35 papers behind 5 kinds, chosen: time limit, retry then report, environment variable, placeholders, data-only format (JSON); readiness 31 now, 87 if applied. Catalogue tuned after that run (dropped process-only options, tightened retry/allow-list/signature word patterns).
- UI checked in Chromium with a stubbed AI answer (2 AI fixes + 3 built-in): no page errors, no "fallback" text, no sideways scroll at 390px. Tests: `tests/test_failure.py` 7 pass (new `test_solution_score_parameters`); full suite not rerun (user asked to focus on this part).
- **Not yet checked with a real key:** the Fix Writer's code and settings for each chosen solution. Run the demo repo on the laptop.

### Measured numbers (real runs, keep updated)
- Live idea run (Oct 2026, cloud, real key): 7 calls, ~16k tokens, 13 s, no fallbacks; every answer `finish_reason=stop` and used about half its max_tokens. Devil's advocate, Judge and PRD went to gpt-oss-20b because gpt-oss-120b's 8k/minute was used by the parallel steps (by design).
- Code runs on `sample_repo`: 1 call, ~2.5k tokens, 3-13 s.
- Prototype, 3 builds back to back after an idea run: 3/3 AI-written; 2/3 all tests passed, 1 had 3/5 after its fix (shown as is); 8 s when budget is free, ~55 s when it waits for the token window.
- Retrieval benchmark, 18 questions, MiniLM available: BM25 MRR 0.640 (Top-1 50%, Top-3 72%); vector 0.672 (56%, 78%); hybrid RRF 0.647 (44%, **83% Top-3**). Hybrid is best at Top-3, not at Top-1/MRR; say so if asked.
- AST vs naive chunking: 91% of 500-char chunks cut through a function; 100% of AST chunks parse.
- Water-meter idea (live): 8 arXiv papers, novelty 39/100 "Closely related work exists", 5/5 comparisons kept, 85% abstract support; full idea run ~60-70s uncached.
- Code run on `sample_repo`: 1 LLM call, ~2-9s, critic 100%.

---

## 8. What is left and what needs improvement (start here next session)

**Direction (user, Nov 2026): less tech, more research.** Do not add heavy tooling (live fault injection, sandboxes, new infra). Prefer features that show research: papers, CWE, citations checked against abstracts. Gemini as a backup model provider was discussed and postponed by the user ("we will take on gemini later").

**Must fix / verify next (in this order)**
- **Live check of all four demo ideas** (one prototype checked live in Phase 5): run the four demo ideas, then build a prototype for each. Check the generated page looks right, tests pass, the Code Fixer works when needed, and the monitor counts clicks in the preview. Record pass rate, tokens and build time under "Measured numbers" (real numbers only).
- Market search sometimes fell back with the user's 10 s timeout. Likely fixed by the timeout floor (Phase 7); confirm on the laptop.
- Follow-up chat in the new UI was not tested against a live answer yet; check Markdown rendering, `@agent` routing and the error state.
- Mermaid "dark" theme not yet checked with a live (non-fallback) PRD.
- Code comments and module docstrings in `app.py` still name the provider (not user-facing).
- The mid-term report (section 10) lists ChromaDB, tree-sitter and Anthropic/OpenAI/Gemini; the code uses an in-memory BM25 + MiniLM index, Python `ast` and Groq-hosted models. The user should align the final report.

**Prototype Builder gaps (known, not fixed)**
- No Stop for a build: the prototype stream ignores `cancel_event` and the tab has no Stop button. A build is short (about 30-60 s), but wire `cancel_event` checks between its steps if the user asks.
- Old builds are never deleted: `.prototypes/<id>/` folders and their `requests.log` / `server.log` grow on disk. Add a cleanup (for example keep the last 10 builds) before a long demo day.
- Processes: they stop on Ctrl+C, SIGTERM (FastAPI lifespan) and after 20 minutes, but not if the server is killed hard (SIGKILL, Task Manager, closing the console window on Windows). Then a `python -m uvicorn main:app` child can stay alive until reboot.
- The endpoint checker only calls GET routes without path parameters; POST/PATCH routes are "covered by the tests" (shown as such, not as checked).
- Loading the preview counts as "requests from people" (that is honest: a person is viewing it), so the count is never 0 after a build with the preview open.
- Builds share the `RUNS_PER_MINUTE` limit with agent runs.
- Stop in Codebase Evaluation only takes effect before the diagnosis step (the code track has a single `_run_step`); the code run is short anyway.

**UI polish (keep the flat, plain style)**
- Similarity map: labels overlap when papers cluster (P5/P7). Nudge labels apart or list close points beside the map.
- Live graph text is small on phones (graph scrolls sideways at 390px); consider a vertical layout under 640px.
- Findings: highlight changed lines between "Code now" and "Suggested version" (simple line diff, no library needed).
- Overview pages are already short; keep cutting text where a number or a link can replace a sentence.
- Empty and error states are minimal (one line). Give each a clear next step (for example "Scan a repo first").
- Add a small "copy link to this paper" / "copy reference" action next to each paper.

**Backend / data**
- Pre-warm the paper cache for the three demo ideas before the viva (run each once on the demo laptop with internet), and add free Semantic Scholar / OpenAlex keys to `.env` so all three sources answer.
- `sections_13` holds 14 sections; rename only together with the legacy UI and tests.
- Retrieval: hybrid RRF is best at Top-3 but not Top-1 on the benchmark; try weighting BM25 vs vectors or a cross-encoder rerank, and report the numbers honestly.

## 9. Prototype Builder: next steps

- Live check with a real key (see Phase 4). If the model often fails the tests, tighten `SYSTEM_PROMPT` (shorter files, fewer endpoints) before adding retries; keep it to at most 2 AI calls.
- "Build again" within 10 minutes returns the cached code (same prompt). Add a "fresh build" option (cache bypass) if the user wants a different version.
- The safety gate is an allowlist plus a subprocess with a time limit, not a container. Say exactly that if asked; do not call it fully sandboxed.
- Ideas: show a line diff when the Code Fixer changed a file; let the user pick which requirements to build; run the Codebase Evaluation review automatically after a build (costs 1 more call).

## 10. Backlog (pick from here; keep everything computed and real)

From the user:
- Keep extending the research-paper check (it is the wow factor).
- **Do not run or add benchmark tests** unless asked (user, Oct 2026). They want novel, visible features that make it a good college project, not more measurements.
- **Keep it modest:** "it should look like college students made this, not too crazy". No flashy redesigns; small, clear, flat screens.
- They will be asked in the viva "ChatGPT or Claude can do this too, what is different?". Keep the "Why not just ask a chatbot?" cards (in `App.jsx`) true: if a feature changes, update the card text.

Suggestions already given to the user (ranked; **ask before building any of them**):
1. ~~Prototype Builder~~ (built, Phase 4).
2. **"Plain chatbot vs our pipeline" screen:** send the same idea to one bare prompt, extract the papers and competitors it names, check each live against arXiv / the web, mark invented ones "not found". A live demo, not a benchmark. Answers the viva question on screen.
3. **Prove the bug is real:** for a code finding, generate a failing test in a temp copy, apply the suggested fix, run again and show it passes. Can reuse `tools/prototype_sandbox.py` (subprocess, time limit, minimal env).
4. **Patent check next to papers:** closest patent from a free patent API (for example PatentsView) beside the closest paper.
5. **Is the field growing?** Papers per year for the matched topic plus the closest paper's citation count.
6. **Claim map:** each key assumption linked to the source that supports or contradicts it; unsupported ones flagged.
7. **Run receipt:** save input, sources, model, time and a hash of each run so a saved run can be reopened and shown to be real.

Ideas (Claude):
1. **Prior art+:** Semantic Scholar citation graph of the closest paper; "papers per year" chart (is the field growing?); let the Devil's advocate and Judge cite papers; pre-warm the paper cache for the 3 demo ideas; free S2/OpenAlex keys on the demo laptop.
2. **"Plain AI vs our pipeline" view:** same idea through one bare prompt, side by side with what the agents add (papers, citations, critic checks). Strong viva argument.
3. **PDF export** of the full report with IEEE references.
4. **Presentation mode** for the viva: a keyboard walkthrough of one saved real run, labelled "replay of a real run on <date>".
5. **Anchored scorecard:** the AI rates each category 0-4 against written anchors with quoted evidence (3 samples, median, spread shown); points computed in code; what-if sliders.
6. **Real benchmarks + trained model:** mutation bug benchmark (inject bugs, measure Top-1/Top-3/MRR per retriever and full agent); fine-tune MiniLM on CodeSearchNet Python (MRR before/after); SetFit intent router vs regex vs LLM; a Benchmarks page rendered from saved metrics JSON only.
7. **Code extras:** file risk heatmap (complexity x callers); repo health card for GitHub URLs; diff-style highlighting in Findings.
8. **Assumption evidence map:** each key assumption linked to the web result or paper that supports or contradicts it.

---

## 11. Gotchas

- The user's `.env` sets `REQUEST_TIMEOUT_SECONDS=10`. The market step has the largest prompt and occasionally fell back in testing; raise the timeout to 30 if "Too slow" appears in the log.
- Semantic Scholar and OpenAlex return 429 for unauthenticated requests from shared IPs (they did in the cloud sandbox); arXiv worked. Results are cached 7 days once a search succeeds; empty results are not cached.
- Novelty bands are fixed MiniLM cosine cut-offs (0.75 / 0.60 / 0.45; lower for TF-IDF). They are heuristic; say so if asked.
- `force_offline()` is thread-local. Code that runs on worker threads (prior art, roadmap, the SSE runner) is not covered by it; tests stub `llm_client.generate` instead.
- Cached runs finish in well under a second and show 0 tokens; that is correct (the cache is real), but run a fresh idea for a live demo.
- Mermaid adds ~2 MB of lazy chunks to `dist/`; they load only when a diagram is shown.
- Unused modules: `indexer/repo_map.py`, `indexer/chroma_store.py`, the ruff wrapper in `tools/lint_metrics.py`.
- `sections_13` keeps its name for compatibility even though it holds 14 sections when prior art ran.
- Prototype preview is an iframe to `http://127.0.0.1:<port>`; it works when the UI is opened on the same machine (the demo laptop). The generated page's CSP allows framing only from localhost / 127.0.0.1.
- `pytest` from the repo root never collects `.prototypes/` (dot folders are skipped); each prototype has its own `pytest.ini` so its tests never see the project's conftest.
- Prototype subprocesses get a minimal environment (`_sandbox_env`): no API key and no proxy variables. HTTP calls from the builder to the prototype use an opener with no proxy (`_LOCAL`), because a system proxy would otherwise catch `127.0.0.1` requests.
- Two "Code Writer" trace steps on a fallback build (the failed AI attempt, then "using the built-in prototype") are intended; the graph shows the last one.
- Cloud sessions: there is no `GROQ_API_KEY`, so every AI step falls back. Installing `sentence-transformers` is slow and big; without it retrieval and paper similarity use TF-IDF, so numbers differ from the user's laptop (MiniLM). Install with `grep -v -E "sentence-transformers|chromadb" requirements.txt` for quick test runs; `npm install` in `web/react-app` before `npm run build`.
- When testing the app in a cloud shell, do not use `pkill -f "python app.py"`: the pattern matches the shell running it and kills the command. Save the PID (`echo $! > file`) and `kill -INT` it.
