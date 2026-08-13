# Stay Learning — LangGraph edition (v3)

## Context

An agentic course-authoring pipeline exists twice already, both on disk:

- **v1** [`../stay-learning`](../stay-learning) — VS Code Copilot customization files. The runtime *is* `.github/`: nine Markdown agent definitions plus a **1666-line deterministic Python validator** (`.github/skills/course-state/scripts/validate.py`). No application code, no provider, no tests. Needs a human in a chat panel.
- **v2** [`../stay-learning-mastra`](../stay-learning-mastra) — TypeScript/Mastra port. Same nine stages, but sequencing became a workflow graph, staleness became hash-derived, gates became a hashed ledger, and a bounded repair loop was added. Runs unattended, but the cost was three CLI processes with a run-id copied between them.

Both produce the same artefact: `courses/<slug>/` as YAML + Markdown that git can diff and the Astro viewer in `web/` renders without the pipeline present.

**v3 is Python + LangGraph.** Two things make it worth building rather than being a third transcription:

1. **LangGraph's checkpointer collapses v2's three processes into one graph.** v2's own source says the three-command split is a *consequence*, not a preference: "an approval given to `course new` is gone by the time `course write` starts." `interrupt()` + a checkpointer removes the premise. A thread becomes a course, `thread_id = slug`, and the run-id disappears. That also unlocks `course build` — the whole pipeline end to end in one process — which neither predecessor can do.
2. **Python is the native language of the deterministic layer.** v1's validator is already Python; v2 re-ported it to TypeScript and lost nothing but gained nothing either. Python re-opens the door to statistical validation (NLTK, scikit-learn) that neither prior version can express. That layer is *designed but not built* in this release — see `statistical-layer-design.md` below.

Plus real observability: v1 has an append-only markdown log, v2 has Mastra's own trace store. v3 gets self-hosted **Langfuse v4**, with validator defect counts pushed as deterministic scores — turning Langfuse into a regression dashboard for the authoring method itself.

## Decisions (locked with the user)

| | |
|---|---|
| **Scope** | Full pipeline: all 9 stages, both HITL gates, capped wave fan-out, glossary merge, bounded repair loop. |
| **Validator** | **Strict parity first.** Reproduce v1's `validate.py` defect-for-defect, same regexes, no NLTK. |
| **NLP layer** | Designed only — written to `statistical-layer-design.md`, not implemented. |
| **LLM access** | Both paths: `ChatAnthropic` + `ANTHROPIC_API_KEY` by default; `STAY_MODEL_URL` switches to an OpenAI-compatible client so v2's existing Node `claude -p` proxy works keyless. |
| **Langfuse** | Full self-hosted v4 compose stack, vendored + headless-bootstrapped. Docker context/group fix assumed handled separately. |

### Measured ground truth (established, not assumed)

```
$ .venv/bin/python .github/skills/course-state/scripts/validate.py courses/how-http-requests-travel
12 FAILED, 1505 passed        # --strict is byte-identical: the fixture has no transient state
```

Two findings that shape the parity work:

- **v2's `[31, 33, 37, 42]` test assertion** is the longest-sentence word counts of the four fixture lessons. It's a `sentences()` regex-parity test wearing a numeric disguise.
- **5 of the 12 failures are a genuine v1 bug.** Glossary sort uses Python's code-point `sorted()`, so `Content-Length`/`IP address`/`SNI`/`TTL` sort ahead of every lowercase term and correctly-ordered files fail — 1 `glo` + 4 `16` defects. v2 silently fixed it with `key=str.lower`, which is why v2's `EXPECTED` array has 7 entries, not 12.

**Decision (user): fix it, as v2 did.** So the parity target is **v2's 7 defects, not v1's 12** — `GLOSSARY_SORT_CASEFOLD = True` in `constants.py`. This is the *one* sanctioned divergence from v1, it is named in one place, and the parity test asserts it is the only one: Tier 1 compares against v1's defect multiset **minus exactly those five known keys**, so any *other* drift still fails the build. A regression that reintroduces code-point sorting fails too, because the five keys are enumerated rather than filtered by code.

## Project layout

Flat layout, package `stay`, CLI verb `course` — matching the flat `packages = [{include = ...}]` shape in the user's other Python projects. British spelling throughout (`artefact`, `serialise`). Every module opens with a docstring arguing *why the file exists*; that convention is load-bearing in both predecessors and is the only documentation that survives a rewrite.

```
stay-learning-langgraph/
  pyproject.toml               uv, ruff, pytest;  requires-python ">=3.12,<3.14"
  README.md
  statistical-layer-design.md  the future NLP layer, specified and unbuilt
  .env.example                 documents every variable; scripts/langfuse.sh generates .env
  langgraph.json               so `langgraph dev` can serve the graph

  stay/
    __main__.py                `python -m stay` -> cli.main()
    cli.py                     argparse; the only module that prints
    constants.py               *** shared by prompts AND validator — see below ***
    config/
      settings.py              roots, concurrency caps, round caps
      models.py                role -> chat model; the ONLY file naming a provider
    observability/
      tracing.py               Langfuse handler, run_context, degrades to no-ops
      scores.py                validator defects -> Langfuse scores
    graph/
      state.py                 CourseState + LessonJobState + the `extend` reducer
      build.py                 the whole StateGraph
      routing.py               every conditional-edge fn and the Send fan-out
      checkpoint.py            AsyncSqliteSaver lifecycle + the invoke config
      nodes/                   intake design gates planning wave finish repair
    agents/                    nine stage callables + structured.py (retry lives here)
    prompts/
      __init__.py              COMMON preamble, reference(), repair_instruction()
      reference/               10 files copied verbatim from v1's instructional-design skill
    schemas/                   Pydantic ports of v2's src/mastra/schemas/*.ts
    store/                     paths files manifest hashes gates course persist
    validate/
      rules.py                 near-verbatim port of v1 validate.py
      defect.py                Defect/Checker: v1 severity+transient, v2 owner routing
      __main__.py              v1's CLI surface and v1's exit codes
    data/
      bloom-verbs.yaml         copied from v1; read by prompts and validator both
      house-style.yaml         same

  infra/langfuse/docker-compose.yml    vendored, pinned, INIT_* wired
  scripts/langfuse.sh                  up | down | status | logs | reset
  courses/<slug>/                      the output, and the point
  web/                                 the Astro viewer, copied unchanged from v2
  tests/
    parity/reference/validate_v1.py    vendored v1 validator — the pinned contract
    parity/workspace/courses/…         the fixture, copied from v1
    parity/test_parity.py  test_partial_parity.py
    test_yaml_roundtrip.py  test_graph_topology.py  test_store_*.py
    unit/test_tracing_degrades.py
```

**Two deliberate absences.** No subgraphs — v2's `lessons-wave` sub-workflow existed only because Mastra's `.parallel` takes steps while `foreach` takes a workflow; `Send` has no such restriction, so the graph stays flat and the topology *is* the specification. No `BaseStore` — courses are files.

**Toolchain: `uv`.** Not currently installed (one-line install). It is the right choice specifically because of a real hazard here: this box's default `python3` is **3.14.5**, ahead of what `langgraph`/`langfuse` wheels reliably ship for. `uv python pin 3.13` solves that; poetry 1.8 (which is installed) cannot manage interpreters and predates PEP 621. **Verify before writing any code:**
```bash
uv run --python 3.13 python -c "import langgraph, langfuse; print(langgraph.__version__, langfuse.__version__)"
```

## Verified API facts to build against (Aug 2026)

Both prior ports are TypeScript-era; these are the Python specifics that will otherwise be guessed wrong.

- `langgraph` 1.2.x, `langchain-core` 1.5.x, `langchain-anthropic` 1.5.x. `langchain` 1.x is agents-only; legacy moved to `langchain-classic`.
- `from langgraph.types import Send, interrupt, Command, RetryPolicy` — `Send` moved out of `langgraph.constants`.
- **`max_concurrency` is a top-level `RunnableConfig` key.** Inside `configurable` it is silently ignored: unbounded wave, rate-limited endpoint, no error saying why.
- `add_node(..., retry_policy=…, defer=True, input_schema=…)`. `defer=True` is the fan-in barrier.
- `durability="sync"|"async"|"exit"` is an argument to `invoke`/`stream`, replacing `checkpoint_during`.
- **`interrupt()` replays its entire node on resume.** This dictates the gate design below.
- `llm.with_structured_output(Model, method="json_schema", include_raw=True)` → `{"raw","parsed","parsing_error"}`. `RetryPolicy` does **not** retry `ValidationError` by default, and shouldn't — that retry belongs next to the prompt.
- Langfuse: server is **v4** (`langfuse/langfuse:4`), SDK is **v4** (OTEL-based). `LANGFUSE_BASE_URL` is canonical (`LANGFUSE_HOST` deprecated). `CallbackHandler.__init__` takes only `public_key` and `trace_context` — `user_id`/`session_id`/`trace_name` now go through the module-level `propagate_attributes(...)` context manager.

## Design

### Graph: one graph, one thread per course, `thread_id = slug`

Twenty-six nodes, flat. Four CLI commands enter the same spine at different points via a `phase` field read only by the entry router.

```
START →(phase)→ intake ⇄ ask_brief → moderate → scaffold
              → audience → curriculum → outcomes → assessment
              → design_gate_summary → design_gate_ask → design_gate_record
              → plan_module ⟲ (self-loop, one module per superstep)
              → plan_gate_summary → plan_gate_ask → plan_gate_record
              → require_gates → collect_lessons
                  ⇉ Send[write_lesson × N] + Send[write_capstone]
              → gather (defer=True) → merge_glossary → land_manifest → validate
              → repair_seed → repair_round ⟲ → repair_report → END
```

| Command | Entry node |
|---|---|
| `course new --topic T [--yes]` | `intake` |
| `course plan <slug>` | `require_design` |
| `course write <slug>` | `require_gates` |
| `course repair <slug>` | `repair_seed` |
| `course build --topic T --yes` | `intake`, gates auto-answered — **the capability neither predecessor has** |
| `course resume <slug> --approved true` | `Command(resume=…)` on the pending interrupt |

**Gates are three nodes each, not one.** Because `interrupt()` replays its node, v2's single `designGate` step — which loaded the whole course, ran every validator, *and* suspended — would re-validate on every resume, and `record_gate` below the interrupt would run twice. So: `_summary` does everything expensive, `_ask` contains the `interrupt()` call and nothing else, `_record` writes the ledger. This split is the single most important structural difference from v2 and the #1 footgun in the whole port.

**`.state/gates.json` survives even though the checkpointer would remember the decision.** Three reasons the checkpoint cannot cover: the ledger records the *hash of every file the gate covered*, so a hand edit after approval retires the approval rather than inheriting it; the ledger is in git beside the course, readable without this pipeline installed; and deleting `.runs/` is a cache eviction, not a withdrawal of consent. The interrupt is the conversation, the ledger is the record.

**Module planning is a self-loop, not a `for` loop inside one node.** Costs one checkpoint per module, buys three things: a crash in module four keeps modules one to three, each module gets its own retry budget and its own Langfuse span, and the loop is visible in the compiled graph. Ported from `../stay-learning-mastra/src/mastra/workflows/plan-modules.ts`, which had to use a closure because Mastra's `foreach` has no serial-with-accumulator form.

**The repair loop's `dountil`** becomes: entry edge runs the body once, conditional edge back to the body is the `until`. Counters live in state (not a Python local) because the checkpointer must be able to answer "which round is this?" after a crash mid-round. Four stop conditions from `repair.ts`: nothing left, nothing actionable, **a round that didn't reduce the count**, or the 2-round cap. The third matters most — a model asked twice for the same correction usually returns the same text.

### State: only the slug travels

v2's rule was "steps thread only `{slug}` and reload from disk". It survives, and gains a second argument: LangGraph checkpoints the whole state on **every superstep**, and a thread here outlives the process. Putting a loaded course in state would write a megabyte of prose to SQLite forty times per run and — worse — make staleness *durable*, so resuming a three-day-old thread would replay a three-day-old curriculum. Disk is the only thing entitled to be the present tense.

Broken in exactly one place, knowingly: **`Send` needs a payload**, so lesson jobs travel. That is the point of v2's `buildLessonJobs` — the tree is read *once*, before any writer starts, so no concurrent node reads a directory another is writing into.

`TypedDict` state (scalars and small lists), Pydantic for the artefacts inside. Custom `extend` reducer instead of `operator.add`, because `thread_id = slug` means the thread outlives the run and plain `add` would make a second `course write` re-commit the first one's file list; `None` means reset.

### Store: byte-parity with the viewer

Direct ports of v2's `src/mastra/store/*.ts`: `paths`, `files`, `manifest`, `hashes` (derived staleness via a dependency graph + sha256-truncated-to-16), `gates` (hashed approvals), `course`, `persist`.

**YAML: PyYAML**, not ruamel — v1 already depends on it and nothing else, and reads must match `yaml.safe_load` exactly because the `unquoted_colon` check at `validate.py:188` reasons about what `safe_load` does to `- a thing: with a colon`. Writes need an `ArtefactDumper` subclass for three behaviours PyYAML gets wrong by default: indented block sequences, literal block style for multi-line strings, and `sort_keys=False`. `course.yaml` is **hand-serialised** (a line-for-line port of `manifest.ts:stringifyManifest`) to preserve the flow mappings `{ path: x.yaml, status: current }` the viewer's fixtures and every existing course use. `tests/test_yaml_roundtrip.py` asserting byte-identity against the v2 fixture is the contract.

### Validator: parity is the contract

**Port `validate.py` near-verbatim into a single `stay/validate/rules.py` first.** Keep v1's `Report`, `check(ok, code, message, transient=False)` returning bool, the WARN/FAIL model, `--strict` promotion, and the exit codes (0/1/2, where 2 = could not run). A 1666-line hand-port silently diverges if it is restructured at the same time; the modular split into v2's 14-file shape is a **later refactor performed under the protection of a green parity test**, not part of the initial port.

Two sanctioned deviations, both named in one place each:

1. **Additive:** `check()` gains an optional `owner=`/`artefact=` kwarg so the repair loop can route a defect to the stage that must fix it. Note a finding about v2 here — `defect.ts` declares "the repair loop routes on this", but `repair.ts:73` actually routes on **file path string matching** and never reads `owner`. Make the field load-bearing: route on `owner`.
2. **Behavioural:** `GLOSSARY_SORT_CASEFOLD = True`, adopting v2's `key=str.lower` fix for v1's code-point sort bug. Everything else — codes, regexes, messages, transient semantics, exit codes — is untouched.

**`stay/constants.py` is imported by both the prompts and the validator.** This shared-file property is the most-defended design decision in both predecessors (`house-style.yaml:11-13`: "an adjective like 'friendly' is re-interpreted every run; a worked passage is not"). Merges v1's constants block (`validate.py:32-126`) with v2's `schemas/common.ts`, and asserts against `data/house-style.yaml` at import time rather than hardcoding the same three limits in two places as v1 did.

**Parity test, four tiers:**
- **Tier 0** — the vendored reference baseline hasn't moved: 12 failures, 0 warnings, 1505 passes.
- **Tier 1** — defect **multiset** matches `v1_failures - KNOWN_V1_BUGS`, both severity modes, with a diff message naming missing vs extra. Compare on `f"[{code}] {message}"`, which is already exactly what `Report.failures` holds. `KNOWN_V1_BUGS` is the five enumerated glossary-sort keys and nothing else — so v3 lands on **7 failures**, and any drift beyond the sanctioned fix still fails.
- **Tier 2** — **pass count** matches. A rule that never runs also never fails; Tier 1 cannot see that, this can.
- **Tier 3** — defect *order*, `xfail(strict=False)`. Ordering is not part of the contract.
- **Tier 4** — mutated fixtures (delete one artefact each) to exercise the `transient=True`/WARN paths the complete fixture cannot reach.

Two things make this hermetic: **vendor** `validate.py` into `tests/parity/reference/` rather than shelling out to the v1 checkout (otherwise the test measures a moving target), and **`chdir` into the fixture workspace** — `BLOOM_VERB_DATA` at `validate.py:112` is a *cwd-relative* path and `load_bloom_verbs()` silently falls back when the file is absent, which would disable a whole check and quietly drop the pass count below 1505.

### Models: one file names a provider

`stay/config/models.py` resolves a **role** (`analysis`/`planning`/`writing`/`judging`) to a chat model, with `STAY_MODEL` / `STAY_MODEL_<ROLE>` / `STAY_MODEL_URL` overrides, ported from v2's `config/models.ts`. `STAY_MODEL_URL` unset → `ChatAnthropic`; set → an OpenAI-compatible client pointed at it, which is how v2's `tools/claude-proxy/server.ts` backs the pipeline with no provider key. Explicit `max_tokens` — chat-sized defaults truncate a lesson, and a truncated response fails schema validation with no message saying "truncated".

The structured-output retry lives in `stay/agents/structured.py`, not in a node `RetryPolicy`: `include_raw=True`, and on `parsing_error` a schema-repair turn that shows the model its own error. Node retries stay for transport failures.

### Langfuse: self-hosted v4, degrading to no-ops

**Vendor** `infra/langfuse/docker-compose.yml` rather than `git clone`ing langfuse/langfuse. The stack needs five local modifications anyway (the `LANGFUSE_INIT_*` block, MinIO on host 9090, worker bound to 127.0.0.1, `TZ=UTC`, pinned tags), and upstream's compose tracks `main` — a clone makes "reproducible" a property of Langfuse's release cadence rather than of this repo.

`scripts/langfuse.sh` with `up | down | status | logs | reset`:
- **`up`** generates secrets on first run only into a gitignored `.env` at the repo root, consumed by *both* compose (`--env-file`) and the app (`python-dotenv`) — one file means the keys the stack was bootstrapped with are definitionally the keys the SDK uses. Pre-flight checks: `ENCRYPTION_KEY` is exactly 64 hex chars (the single most common self-host failure — the container starts, then exits, and the reason scrolls past) and the six ports are free (compose otherwise reports an opaque bind error *after* pulling six images). Then polls `/api/public/health` with visible progress; 3–5 minutes cold is normal.
- Headless bootstrap via `LANGFUSE_INIT_ORG_ID`/`_PROJECT_ID`/`_PROJECT_PUBLIC_KEY`/`_PROJECT_SECRET_KEY`/`_USER_EMAIL`/`_USER_PASSWORD` — **no UI signup, ever**. Idempotent on first boot only.
- **`down` never passes `-v`.** Only `reset` does, it is interactive, and it deletes `.env` in the same breath so the two can never disagree.

`stay/observability/tracing.py` exposes `callbacks()` returning `[]` when tracing is off — so `config={"callbacks": []}` is valid LangGraph and **there is no `if tracing:` branch anywhere in the graph code**, which is what stops the degradation path from rotting untested. Four independent layers of graceful degradation: `LANGFUSE_TRACING_ENABLED=false`, missing keys short-circuiting before any network call, a `@cache`d `auth_check()` in a `try/except` (one timeout per process, not per node), and `contextlib.suppress` around every `create_score`/`flush`. A course run that fails because the observability stack is down has traded a diagnostic for an outage.

**Validator defects as Langfuse scores is the payload** — everything else is plumbing to make it line up. Mint the trace id up front with `Langfuse.create_trace_id(seed=slug)` and pass it via `CallbackHandler(trace_context={"trace_id": …})`, so scores attach deterministically even though they are ingested after the graph finishes. Push one score per defect owner, **including zeros** — a missing score reads as "not measured", a zero reads as "measured, and clean". That turns Langfuse into a regression dashboard for the method: whether tomorrow's run of the same course produces fewer defects than today's.

**Prompt management: no.** It contradicts the shared-constants decision — moving prompt text behind a network call while enforcement stays in `constants.py` reintroduces exactly the drift `house-style.yaml` was written to prevent. **Datasets/experiments: yes, once parity is green** — the fixture course plus its known `7 failures / 1505 passes` is already a complete offline-eval setup with zero LLM-judge spend, and the Tier-4 mutations are five more items for free.

## Build order

Each step lands with its tests green before the next begins.

0. **Drop the two design documents into the repo** — `PLAN.md` (this plan) and `statistical-layer-design.md` (drafted in full, content outlined below). No code, no dependencies; these are what the rest of the work is measured against.
1. **`schemas/` + `store/` + `validate/`** — the half of the project that has nothing to do with LangGraph and everything to do with whether the courses on disk stay readable. Gate: Tier 0–2 parity green, `test_yaml_roundtrip` green.
2. **`config/models.py` + `agents/structured.py` + `course models`** — provable against v2's proxy with no API key.
3. **`graph/state.py` + `graph/build.py`** compiled with `MemorySaver` and stub nodes; `course graph` renders mermaid. Topology before behaviour.
4. **Design spine** — `intake` → `assessment`, gate 1 as three nodes, `AsyncSqliteSaver`. `course new` + `course resume`.
5. **`plan_module` self-loop + gate 2.** `course plan`.
6. **The wave** — `collect_lessons`, `Send` fan-out, `write_lesson`, `write_capstone`, deferred `gather`, `merge_glossary`, `land_manifest`. `course write`.
7. **Repair loop.** `course repair`, then `course build --yes` end to end.
8. **Langfuse** — compose + script + `tracing.py` + `scores.py`.
9. **`README.md` + `statistical-layer-design.md`.**

## `statistical-layer-design.md` — contents

Design only; nothing implemented. Prerequisite: parity green at Tiers 1, 2 and 4. Python was chosen over TypeScript for exactly one reason — deterministic linguistic validation is a solved problem in Python and an unsolved one in Node — and this document is the cash-in.

**§1 The premise.** Every parity rule is a count or a correspondence. Four rules already try to measure *language*, and all four are regexes doing a linguist's job. One house-style rule — `register.rhythm`, "a page of uniformly medium sentences reads as a manual regardless of the words in it" — is **not enforced at all**: forty consecutive 19-word sentences passes both current sentence checks with room to spare.

**§2 Concrete failures**, with tables:
- `sentences()` = `re.split(r"(?<=[.?!])\s+", …)` splits on "e.g.", "i.e.", "U.S.", "et al." — every break makes the average *lower* and the longest sentence *shorter* than reality, so the check is **biased toward passing**, the wrong direction for a gate. The fixture's `[31, 33, 37, 42]` are lower bounds, not measurements. The `len(s.split()) > 1` filter compounds it by discarding exactly the one-word fragments `house-style.yaml` explicitly endorses.
- `mentions()` = `re.search(r"\b" + re.escape(form), text)` has a left word boundary and **no right boundary at all**. On the fixture's own glossary: `port`→`portable`/`portion` (false positive — silently claims a term is retrieved when it never is), `index`→`indices` and `resolver`→`resolution` (false negatives). The two rules `validate_spacing` calls the ones "nothing else in the pipeline can see" are therefore the least reliable in the validator. Also noted: v1's `mentions` is case-sensitive over lowercased input, v2's passes `'i'` and doesn't lowercase — they agree on the fixture and will not agree forever.
- **Part of v2's LLM scorers is arithmetic being billed as judgement.** `distractors.ts` pays a model to notice an option "twice as long as the others"; that's a `len()`.

**§3 Seven proposed checks**, each with library, rule, threshold, severity and what it catches:

| # | Check | Library | Threshold | Severity | New class? |
|---|---|---|---|---|---|
| C-1 | Punkt segmentation | nltk | replaces `sentences()` | FAIL (inherited) | fixes existing |
| C-2 | Lemma/phrase term matching | spaCy `PhraseMatcher(attr="LEMMA")` | replaces `mentions()` | FAIL (inherited) | fixes existing |
| C-3 | Readability band | textstat | FK grade 8–13 (beginner) | WARN + SCORE | **yes** |
| C-4 | Sentence-length variance | `statistics` | CV ≥ 0.35 | WARN + SCORE | **yes** (`rhythm`) |
| C-5 | Undefined jargon | wordfreq + spaCy | Zipf < 3.0 and unglossed | WARN → FAIL | **yes** |
| C-6 | Duplicate quiz items | scikit-learn TF-IDF | cos ≥ 0.75 / 0.90 | WARN / FAIL | **yes** |
| C-7 | Outcome lexical coverage | scikit-learn + spaCy | ≥ 0.5 | WARN + SCORE | pre-filter |

Three notes worth carrying: **spaCy over WordNet** for C-2, because four of the fixture's seventeen glossary terms are multi-word (`certificate authority`, `header field`, `start line`, `TCP connection`) and `PhraseMatcher` handles those natively. **C-5 is the genuinely new one** — `terminology_introduced` is currently checked for consistency with the glossary and never for *completeness against the prose*, so a term introduced in passing, never glossed, then relied on two lessons later is invisible today. **C-7 pre-filters rather than replaces** v2's uncalibrated LLM scorer: lexical overlap answers the "merely named" half, the model answers the "actually taught" half, and scorer spend drops in proportion to how bad the prose is. Never FAIL on lexical overlap — synonymy is what a good writer produces.

**§4 Severity discipline.** Readability, variance and coverage never FAIL. Hard-failing on Flesch–Kincaid teaches agents to write choppy prose to game the metric, which is worse than the disease.

**§5 A/B methodology.** `--layer=parity|statistical|both`, default `both`, where **the parity pass alone determines the exit code** and the statistical pass runs only to produce a diff. The one guarded invariant:

> Every defect parity finds, the statistical layer must also find. The reverse is not required — new checks are the point. A defect parity finds and statistics does not is a **regression**, and it is the only way the new layer can make the pipeline worse.

Push `layer.parity_defects`, `layer.statistical_defects`, `layer.lost_from_parity`, `layer.new_findings` to Langfuse every run, so divergence is a time series rather than a one-off investigation. `layer.lost_from_parity` should be flat at zero forever. Promotion to default requires zero losses across ≥5 courses and a full release cycle of WARN-only with unchanged thresholds.

**§6 The central risk, stated plainly: NLTK changes behaviour, and behaviour change is what the parity guarantee forbids.** Five hazards with mitigations: the parity harness stays on regex forever (C-1/C-2 are new functions in `text_nlp.py`, never edits to `text.py`, which becomes append-only once Tier 1 is green); punkt model data is **vendored into the repo**, never `nltk.download()`ed at runtime, with `nltk==3.9.x` pinned exactly and a golden segmentation test; spaCy models pinned by exact wheel URL, not `spacy download`; and a one-line `zipf_frequency("resolver", "en")` canary so a corpus change can't silently reclassify half a lesson's vocabulary as jargon.

The structural mitigation behind all five: the layer never determines an exit code until promotion. Until then an NLTK upgrade that changes behaviour changes a Langfuse chart, not whether a course ships.

## Critical files to port from

| Source | What it gives |
|---|---|
[`../stay-learning/.github/skills/course-state/scripts/validate.py`](../stay-learning/.github/skills/course-state/scripts/validate.py) | the validator to port line-for-line; every regex, id shape, limit and constant |
[`../stay-learning/.github/skills/course-state/references/schema.md`](../stay-learning/.github/skills/course-state/references/schema.md) | the 626-line authoritative artefact spec |
[`../stay-learning-mastra/src/mastra/schemas/common.ts`](../stay-learning-mastra/src/mastra/schemas/common.ts) | shared vocabulary, id regexes, constant tables |
[`../stay-learning-mastra/src/mastra/workflows/wave.ts`](../stay-learning-mastra/src/mastra/workflows/wave.ts) | `buildLessonJobs`, three lesson stages, capstone, glossary merge, the concurrency argument |
[`../stay-learning-mastra/src/mastra/store/manifest.ts`](../stay-learning-mastra/src/mastra/store/manifest.ts) | `stringifyManifest` — the byte-format contract with the viewer |
[`../stay-learning-mastra/src/mastra/store/hashes.ts`](../stay-learning-mastra/src/mastra/store/hashes.ts) | dependency graph, derived staleness |
[`../stay-learning-mastra/src/mastra/store/gates.ts`](../stay-learning-mastra/src/mastra/store/gates.ts) | hashed approvals, `firstUnmet`, `howToClear` |
[`../stay-learning-mastra/src/mastra/agents/`](../stay-learning-mastra/src/mastra/agents/) | nine prompts to port near-verbatim |
[`../stay-learning-mastra/src/mastra/config/models.ts`](../stay-learning-mastra/src/mastra/config/models.ts) | role→model with base-URL override |
[`../stay-learning-mastra/cli/index.ts`](../stay-learning-mastra/cli/index.ts) | command surface and exit-code semantics |
[`../stay-learning/docs/src/content/blog/copilot-agents-vs-mastra.md`](../stay-learning/docs/src/content/blog/copilot-agents-vs-mastra.md) | the design argument for every decision above |

## Gotchas (each already has a mitigation in the design)

| Risk | Mitigation |
|---|---|
| `interrupt()` replays its node — naive gate re-validates the course and double-writes the ledger | three nodes per gate; the `ask` node's body is one dict lookup |
| Reducers accumulate across invocations, because `thread_id = slug` outlives the run | custom `extend` reducer where `None` resets; `collect_lessons`/`repair_seed` clear their channels |
| `max_concurrency` inside `configurable` is silently ignored | set top-level at one call site; unit-test the key's position |
| Concurrency multiplies: 4 lessons × 3 calls = 12 in flight, but the proxy defaults to 2 | an `asyncio.Semaphore` in `config/models.py` bounding total in-flight calls, independent of graph width |
| `recursion_limit` defaults to 25; the module loop + repair loop are supersteps | `recursion_limit=150`, plus a topology test on worst-case superstep count |
| `RetryPolicy` doesn't retry `ValidationError` (and shouldn't) | schema-repair turn in `agents/structured.py` with `include_raw=True` |
| Fan-in order is nondeterministic → nondeterministic run log and git diff | sort inside `write_lesson` and again in `land_manifest` |
| PyYAML sorts keys, un-indents sequences, escapes unicode, double-quotes multi-line strings — any one reformats every course on first touch | `ArtefactDumper` + `test_yaml_roundtrip` against the v2 fixture |
| Langfuse spans detach under `asyncio.gather` — a lesson's 3 calls become 3 orphan traces | `config` threaded explicitly; signature `write_prose(job, *, config)` makes forgetting it a `TypeError` |
| Python 3.14 is this box's default; wheels may not exist | `requires-python ">=3.12,<3.14"`, `uv python pin 3.13`, verified before any code is written |
| ClickHouse OOM; port collisions on 3000/5432/6379/9000 | memory limit in compose, MinIO on 9090, pre-flight port check in `langfuse.sh` |
| Docker context is `desktop-linux` pointing at a dead socket, and the user isn't in the `docker` group | out of scope per the user; `langfuse.sh status` will report it clearly rather than failing opaquely |

## Verification

**Deterministic core** (no API key, no Docker, no network):
```bash
uv run pytest tests/parity -v          # v3 = 7 failures (v1's 12 minus the 5 sanctioned), pass count 1505
uv run pytest tests/ -v                # yaml byte-parity, store hashes/gates, topology, tracing-off
uv run python -m stay.validate courses/how-http-requests-travel --strict
```

**Graph shape, before any model call:**
```bash
uv run course graph                    # mermaid; eyeball the two gate triples and the fan-out
uv run course models                   # which model backs each role
```

**End to end without an API key**, using v2's existing proxy:
```bash
node ../stay-learning-mastra/tools/claude-proxy/server.ts &
export STAY_MODEL_URL=http://127.0.0.1:8787/v1
uv run course new --topic "how DNS resolution works" --audience "backend developers" \
                  --experience beginner --time "90 minutes"
# suspends at gate 1
uv run course resume how-dns-resolution-works        # prints summary + defects, asks
uv run course plan how-dns-resolution-works          # suspends at gate 2
uv run course resume how-dns-resolution-works
uv run course write how-dns-resolution-works
uv run course validate how-dns-resolution-works
uv run course repair how-dns-resolution-works
```
Then confirm the unattended path neither predecessor has: `course build --topic … --yes` in one process.

**Observability:**
```bash
./scripts/langfuse.sh up               # generates .env, waits for /api/public/health
./scripts/langfuse.sh status
# rerun a course; then in the UI at localhost:3000:
#   - one trace tree per course, session = slug
#   - a span per node, nested calls per lesson (not orphaned)
#   - validator_defect_count and per-owner scores on the trace, zeros included
./scripts/langfuse.sh down             # never -v
```

**Degradation:** stop the stack, rerun a course, confirm it completes with zero errors and zero warnings about tracing.

**Viewer:** `npm --prefix web run dev` renders a v3-authored course, and `git diff` on a re-run of one quiz leaves the other files byte-identical (v1 measured 17 of 19).
