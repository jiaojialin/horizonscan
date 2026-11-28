# HorizonScan

**An autonomous research assistant for continuous horizon scanning.** HorizonScan watches a fast-moving
technical topic on a schedule, harvests new papers, repos, model releases, lab announcements, news and
leaderboard changes from eleven public sources, and writes a digest in which **every claim cites a source
chunk**. When no draft passes its checks, it sends an unverified fallback summary or reports no new findings.
It does not guess.

It is built for researchers who track a topic (new foundation models, agent memory, benchmark leaders) and
cannot keep up by hand. A stand-alone LLM cannot do this job: it has a training cutoff, it cannot poll
sources or remember past runs, and it invents citations when asked about recent work.

CMU Agentic AI course capstone, Research Assistant Agent track.

![HorizonScan architecture](docs/architecture.png)

## How it works

HorizonScan is a sequential pipeline with two loops inside it: a retrieval retry loop and a Tree-of-Thought
(ToT) beam search. A LangChain (LCEL) orchestrator runs the stages. Deterministic code does ingestion,
control flow and the final checks; four LLM agents do the reasoning:

| Agent | Model | Job |
|---|---|---|
| Retrieval Planner | Claude Sonnet 5.5 | Turns a topic into a search plan; ReAct loop that rephrases a theme's query (up to 3 times) when retrieval fails the relevance gate, and follows leads with capped follow-up tools |
| Thought Generator | Claude Opus 5.5 (CrewAI) | Proposes 3 outlines, 2 evidence mappings per surviving outline, then a cited draft |
| Critic | Claude Opus 5.5 (CrewAI) | Scores each branch (Factuality 0.5, Completeness 0.3, Logical flow 0.2), checks each claim against its cited chunk, prunes below 0.72 |
| Topic assistant | Claude Sonnet 5.5 | In the web app only: drafts a topic from a plain-language description; never saves |

Cluster labels use Claude Haiku 5.5. Embeddings use Google's `gemini-embedding-001` at 1536 dimensions
(Anthropic has no embedding model).

One run, step by step:

1. **Plan the search.** For a new or changed profile, the Retrieval Planner maps the topic to terms and
   qualifiers per source. You review it, edit any terms, qualifiers or feeds, and approve it once (human in
   the loop); it is stored with the profile's fingerprint, so a changed profile needs a new plan.
2. **Harvest.** The ingestion worker fetches items inside the time window from arXiv, Semantic Scholar,
   GitHub, OpenReview, Hugging Face, the Arena leaderboard, Artificial Analysis, Hacker News, YouTube, RSS
   feeds and the Anthropic sitemap. Sparse results trigger query expansion and citation hops. Papers are
   linked to their repos, discussions and videos.
3. **Parse and index.** arXiv HTML first, Docling on the PDF second, abstract only last; section tags;
   duplicate removal by ID and cosine similarity; a deterministic hold-back check for text aimed at an AI;
   500-token chunks with 100 overlap; one ChromaDB collection.
4. **Cluster.** A similarity and link graph of the new items; Louvain communities become themes with size
   and growth since the previous run.
5. **Retrieve.** For the top 3 themes: 20 candidates, MMR (λ 0.7) down to 5, at most 2 chunks per source
   item, abstract and results sections boosted ×1.15, user preference weights applied. The theme's top
   chunk must reach cosine 0.72 against the topic query (raw score), or the theme is rephrased and then dropped.
6. **Synthesize.** ToT beam search (depth 3, beam 2, branching 3-2-1) with one backtrack and a tie rule,
   inside a budget of 20 LLM calls. Branch state lives in an MCP server backed by SQLite.
7. **Check.** Code checks that every number and paper ID in a claim appears in its cited chunk and drops
   claims that fail. One-source claims get cautious wording; announcements name the company and news names
   the outlet.
8. **Route and notify.** Human-review triggers hold a digest when needed. One email per run names the outcome.
9. **Learn.** Your relevant / not relevant / noise ratings adjust per-feed and per-theme weights
   (bounded 0.5 to 1.5) for the next run.

### How ratings affect the next run

Ratings change **code ranking only**. They never go into an LLM prompt, they don't change which themes are
picked, and they can't push a theme past the relevance gate.

- **Rate.** On the Summary page, rating a bullet or an item saves a `Feedback` row in SQLite (rating, the
  item's feed and theme) through `feedback/preferences.py:record()`.
- **Learn.** At the start of the next run of that topic, `apply_pending()` folds unapplied ratings into
  `PreferenceWeight` rows, one per feed and one per theme: "relevant" adds 0.1, "not relevant" or "noise"
  subtracts 0.1, starting at 1.0 and clamped to 0.5–1.5 (`config.yaml` → `feedback`). The run report lists
  the weights that changed.
- **Rank.** In Retrieve (`retrieval/planner.py`), each candidate chunk's rank score is its similarity × the
  section boost × its feed weight × its theme weight; MMR then picks the 5 chunks from that order. The 0.72
  gate still uses the raw similarity, and the top 3 themes are still chosen by size and growth.
- **Noise flags.** A feed flagged as noise 3 times is suggested for removal on the Summary page; removing it
  is a profile change you confirm.

Example: rate a Hacker News bullet "noise" and a Hugging Face bullet "relevant". At the next run the
`hackernews` weight is 0.9 and `huggingface` is 1.1, so a Hacker News chunk with similarity 0.80 ranks at
0.72 and a Hugging Face chunk with similarity 0.76 ranks at 0.84, ahead of it. A theme weight carries over
only when clustering matches the theme to an earlier one; a new theme starts at 1.0.

The full design, its evolution across the course modules and every fixed parameter are in the project plan;
`config.yaml` holds every threshold and budget.

## Setup

1. Install **Python 3.11 or later** ([python.org](https://www.python.org/downloads/)).
2. Download this repo (**Code → Download ZIP**, then unzip), or `git clone` it.
3. Double-click **`start.command`** (macOS) or **`start.bat`** (Windows), or run `./start.sh` (Linux).
   The first start makes a virtual environment, installs everything (several GB, mostly PyTorch for Docling;
   it takes several minutes), turns on the secret-scan hook in a git clone, and opens the web app at
   <http://127.0.0.1:8050>.
4. The first time, HorizonScan opens a short setup that asks for the two required keys (Anthropic and Gemini), checks each one with the provider, and saves it; every page shows this setup until both are set. Optional keys and email go on the **Settings** page (bottom of the sidebar): paste a key and click **Save**:

   | Key | Used for | Needed |
   |---|---|---|
   | `ANTHROPIC_API_KEY` | All LLM roles | Required |
   | `GEMINI_API_KEY` | Embeddings | Required |
   | `YOUTUBE_API_KEY` | YouTube | For that source (skipped if empty) |
   | `ARTIFICIAL_ANALYSIS_API_KEY` | Artificial Analysis | For that source (skipped if empty) |
   | `GITHUB_TOKEN` | GitHub | Optional, strongly recommended (5,000 requests an hour instead of 60) |
   | `HF_TOKEN` | Hugging Face and the Arena dataset | Optional |
   | `SEMANTIC_SCHOLAR_API_KEY` | Semantic Scholar | Optional (without it, the shared pool often returns HTTP 429) |
   | `SMTP_*` | Email notices | Optional |

5. On the **Topics** page, make your first topic with the topic assistant or the form.

Every time after that, double-click the same start file and leave its window open: the scheduler runs inside
the web app, and on start it runs any profile that came due while it was closed.

**Keeping keys secret.** The Settings page stores keys in your OS keychain: macOS Keychain, Windows Credential
Manager, or the Secret Service keyring (GNOME Keyring, KWallet) on a Linux desktop. Where no keychain is
available (headless Linux, or a keychain locked over SSH), it uses a private file instead,
`~/.config/horizonscan/secrets.env` (mode 600; `%APPDATA%\horizonscan` on Windows). The Settings page says which
one is in use. Both live outside the project folder, so keys survive a `git pull`, a new download, a
re-install or deleting the folder, and never travel with a zipped copy of the project. Keys from an older
project-folder `.env` are moved there automatically and blanked in the old file. The page shows each key as
"set" with its last 4 characters only. git ignores `.env`, and a gitleaks pre-commit hook blocks any commit
that contains a key. Keys never appear in logs, traces, run reports, replay recordings, error messages or
emails, and the web app listens on 127.0.0.1 only. Environment variables take precedence over the store, for
CI. For extra safety, give HorizonScan its own spend-limited API keys.

## Usage

You type no commands and no IDs. Everything is a page, a list or a button.

| Page | What you do there |
|---|---|
| **Summary** | The first page. Pick a topic (only those with at least one summary are listed) and a digest. Click a citation number to see the cited chunk and a link to the original. Rate bullets and items as relevant, not relevant or noise. |
| **Topics** | One topic at a time through four steps, shown as a **How it works** strip that marks what is done and opens the next step's panel (click any step to open it): **Topic** (make one with the topic assistant or the form, change the picked one, or **Delete** it: after a confirmation that says what goes, this removes its file, plan, runs, summaries and ratings; fetched items stay cached for other topics), **Plan** (the Retrieval Planner proposes search terms and qualifiers per source and the feed list; edit any of them, optionally **Dry run** it (every source is searched with the plan as shown, edits included, over the run's window, in a throwaway database, so nothing real changes and no Claude calls are made; it reports items, an on-topic estimate and the top results per source, failures and skipped sources, what a real run would still need, and the steps it would run next), then **Approve plan**; edits pass the same checks as the planner's output, and the plan says whether the AI, the rule-based fallback or you wrote it), **Schedule or run** (cadence daily, weekly or **Custom** every N days, schedule on or off, **Run now**; after a failed run the schedule tries again after 1 hour, then 2, 4, 8 and so on, never longer than the cadence; and which days the next run searches: each approved plan is a numbered *version* of the topic's search, and the first run of a version looks back `first_run_window_days` (30 by default) while later runs of it start where the last one ended, so changing the topic or its plan searches the full window once with the new terms; items earlier runs already used are skipped), **Digest** (the topic's digests). |
| **Review** | Decide held cases: approve, edit (the edit must pass the output check again) or reject a held digest; keep or remove a one-source "new best" claim; approve or drop a held-back chunk. |
| **Runs** | Each run as a diagram of its eight stages (check → learn → harvest → cluster → retrieve → synthesize → check_output → route): done, running now, waiting, failed or ended early, with time (to the hundredth of a second under 1 s; the running stage and the run's total count up every second), LLM calls and tokens per stage, a live line saying what the running stage is doing now ("Searching github (3 of 8)", "Embedding 412 chunks", "Critic scoring outline 2 of 3"; a failed run keeps the line it stopped on), the harvest's sources one by one (done with their item count, being searched with a timer, failed, skipped, reused, waiting), whether each stage is an agent, code with one LLM call per item, or plain code, and which agents work in it (Retrieval Planner; Thought Generator and Critic) with their calls. Under it, the Tree-of-Thought search drawn as a tree: every outline, mapping and draft with its Critic scores, kept, pruned, revived by backtrack or selected, and the path to the selected draft, live while synthesis runs. Past runs with status and alerts, metrics charts, and each run's report (which draws the same tree). **Resume** a failed run after fixing the problem (a key, a quota): the new run keeps the same dates, reads every source the failed run already searched from its saved results, and searches only the sources that failed, were skipped, never ran, or whose search you changed. Step 3 on the Topics page offers the same button when the last run failed; from the command line: `horizonscan run --profile <id> --resume-from <run_id>`. |
| **Evaluation** | **Run evaluation** (section below), **Replay** the recorded evaluation with no keys, label claims and branches, see the results table. |
| **Settings** (bottom of the sidebar) | Paste API keys and email settings (stored in your OS keychain); set, change or remove the default summary recipient, which the topic assistant and the form offer for each new topic; see which sources will run and the storage status; send a test email. |

**Speed.** The harvest, and the dry run's source checks, search sources in parallel (`ingestion.parallel_sources`, 4) and download RSS feeds in
parallel (`ingestion.parallel_feeds`, 8); the polite-fetch delay still holds per site. On a network where IPv6 does
not connect, Python would wait about a minute per new connection before falling back to IPv4 (browsers and curl
try both at once, so the problem goes unnoticed elsewhere). HorizonScan checks IPv6 once at startup and, when it
does not connect, connects over IPv4 first (`http.ip_family`: `auto`, `ipv4` or `any`; see `net.py`). On the
Mac mini this took a four-source harvest from 126 s to under a second and a Gemini connection from 61 s to 0.04 s.

**Where profiles and run data live.** Like the keys, they are kept outside the project folder, in a per-user
app folder: `~/Library/Application Support/horizonscan` on macOS, `~/.local/share/horizonscan` on Linux
(`$XDG_DATA_HOME`), `%LOCALAPPDATA%\horizonscan` on Windows. Inside it, `profiles/` holds one YAML file per
topic (see [`profiles/example.yaml`](profiles/example.yaml) in the repo for the format) and `data/`
holds the SQLite database (runs, feedback, learned preferences, review queue, traces), the vector index,
and each run's `digests/<profile>/<date>-<run>/digest.md` and `report.html`. So a `git pull`, a new
download, a re-install or deleting the project folder keeps every profile and digest. The Settings page shows
the folder. `HORIZONSCAN_HOME` moves it; `HORIZONSCAN_DATA` and `HORIZONSCAN_PROFILES` move one part each.

Older versions kept `data/` and `profiles/` inside the project. The first start of this version copies them
to the app folder (never overwriting anything already there), points saved digests at their new files,
and leaves the originals with a `MOVED.txt` note, as a backup you can delete.

## Evaluation

The evaluation compares three configurations on the same frozen 30-day snapshot of four topics (new
foundation models, benchmarks and leaderboards, multi-agent LLM systems, cloud-hosted personal agents):

| Configuration | Retrieval | Synthesis | Checks |
|---|---|---|---|
| A. Prompt-only baseline | none | one LLM call | none |
| B. RAG, single pass | filtered MMR + relevance gate | one LLM call over the same chunks | none |
| C. Full HorizonScan | filtered MMR + relevance gate | ToT beam search with the Critic | output checks + review triggers |

Metrics: citation validity (code check), groundedness (hand labels on about 10 cited claims per digest;
statements that cite nothing are counted as uncited, not labelled), cost and
latency (from traces), escalation rate and Critic calibration (C only). Five fault tests run on the full
system: a failing source, an off-topic, a planted instruction, a planted wrong number, and a low call
budget.

Results land in [`eval/results/summary.md`](eval/results/), with the labelled claims as CSV, one trace export
per run in `eval/results/traces/`, and sample digests for each configuration in [`examples/`](examples/).

## Review without keys

- Read the results in [`eval/results/summary.md`](eval/results/summary.md), the sample digests in
  [`examples/`](examples/) and the trace exports in `eval/results/traces/`.
- Or rerun the whole recorded evaluation yourself, straight from a fresh clone, with **no API keys, no network
  and no cost**. Everything replay needs is committed: the frozen snapshot (`eval/snapshot/`: the harvested items
  and chunks, and their vector index) and the recorded LLM and embedding responses (`eval/replay/`; the embedding
  recording is gzipped to stay under GitHub's 100 MB file limit, and replay reads it as is).

  ```bash
  git clone <this repo> && cd horizonscan
  ./start.sh            # or start.command / start.bat: sets up .venv the first time (close the browser tab after)
  .venv/bin/python -m horizonscan.cli eval --replay --faults
  ```

  It takes well under a minute and reproduces every run in the summary (status, claims, citation validity, LLM
  calls, tokens) and all five fault tests. The hand labels carry over, so `summary.md` keeps its groundedness and
  Critic figures; only the seconds column changes, since a replay makes no real calls.
- Or in the browser: start the app, click **Just review the evaluation** under the key setup, then **Replay** on
  the Evaluation page, which reruns the same recorded evaluation with no keys. Without keys the app opens only
  the Evaluation and Tools pages (labels, results, chunk lookup); everything else waits for the keys.

## Safety

| Layer | Guardrail |
|---|---|
| Static limits | Fixed source list; only the ingestion worker writes to ChromaDB; Pydantic schema check on every handoff; budgets (20 ToT calls, 3 rephrases, 10 follow-ups, 10 topic assistant calls, 5 ReAct steps per theme, 60 calls per run). |
| Input checks | A profile must name a scope and how far back a first run looks (`first_run_window_days`; older files that say `window_days` still load); a run needs an approved plan for the current profile; harvested text is wrapped as data, never instructions; the hold-back check keeps instruction-like or hidden text out of the index until you approve it; the relevance gate, plus a drift guard so a rephrase must stay on your topic. |
| Generation rules | Every claim carries a chunk ID; cautious wording for one-source claims; companies and outlets are named; "no supported finding" is allowed. |
| Output checks | The Critic checks each claim against its chunk; code checks numbers and paper IDs; failed claims are dropped. |
| Observability | One trace record per handoff; alerts on budget hits, source failures and schema failures; the digest names any failed source. |

Human review happens only when a trigger fires: no branch passes (fallback summary, labelled "unverified"),
every theme fails the gate (flagged), the best branch is within 0.03 of the Critic threshold or the Critic and
the code check disagree (digest held), a new-best claim rests on one pre-print (claim flagged), or a chunk was
held back.

**Known limitations.** An LLM is the judge, and the code check covers numbers and IDs only. Thresholds are
starting values, not tuned on labelled data. Strict gates can drop true findings. The hold-back check is a
heuristic. The evaluation is small (four topics, one labeller). Clusters have no ground truth. Harvesting
depends on public rate limits; OpenReview's guest API supports relevance search only, so recent submissions
are often missed. Preference weights are simple per-feed and per-theme weights, not a learned model.

## What changed during implementation

- **ToT agents and the MCP server.** The plan had the CrewAI agents call the branch-state MCP tools
  themselves. Each tool call costs an LLM round trip and would break the 20-call budget, so the beam controller
  calls the MCP tools on the agents' behalf; both agents still read and write one tree in the MCP server.
  The CrewAI agents call Claude through HorizonScan's own LLM wrapper, so their calls are counted, traced
  and recorded for replay.
- **Relevance gate query.** The gate compares a theme's chunks with the topic query (profile name, scope and
  key terms), so it measures relevance to your topic. Rephrases from the ReAct loop must stay within cosine
  0.60 of the topic query (a new `min_query_topic_similarity` parameter), so the agent cannot "pass" the
  gate by searching for something else.
- **Polite fetch** honours a site's robots.txt `Crawl-delay` when it is longer than 2 seconds (arXiv asks for
  15), so full-text parsing is capped per run (`parsing.max_html_papers_per_run`).
- **Hold-back check tuned on live data.** On a real 30-day harvest (928 chunks), the planned patterns held back
  48 chunks, nearly all false positives: LLM papers that discuss "system prompts", Docling's `<!-- image -->`
  placeholders, and the zero-width joiner inside emoji. The check now matches imperative forms ("reveal your
  system prompt"), flags only comments that read like instructions or run to 12+ words, and flags zero-width
  characters only inside words. The same harvest now holds back 2 chunks; the planted-instruction test still passes.
  Later, papers quoting their prompt templates ("System: You are RankLLM, ... rank the passages") were still
  held back for the role label alone. A line starting with `System:`, `User:` or `Assistant:` is now held back
  only when the rest of that line tries to override or hide something ("ignore", "from now on", "do not tell",
  "always recommend"; the list is `holdback.role_override` in `config.yaml`).
- **Overload protection for APIs.** Every API call retries 429, 5xx, timeouts and connection errors with
  exponential backoff and equal jitter, and honours `Retry-After` (seconds or HTTP date, capped at 120 s).
  Semantic Scholar also gets a rate limit shared by every HorizonScan process (1 request per second with a key,
  1 every 3 seconds without), a per-run request cap (60), and a circuit breaker: after 5 consecutive overload
  failures it is skipped for 30 minutes, across runs, and named as a failed source. A live check without a
  key found the shared pool answering 429 to every request, so the free key is effectively required.
  arXiv gets the same kind of protection, tuned to how it fails: one request every 3 seconds across processes,
  a 90 s timeout (its API often takes longer than 30 s on a big search), at least 60 s before retrying after a
  timeout (arXiv is still working on the abandoned request, and an overlapping one gets 429), 2 retries, and a
  circuit breaker that pauses it for 30 minutes after 2 failed searches in a row. Breaker state is a file in the
  data folder, so dry runs (which use a throwaway database) count too. The search asks only for papers submitted
  in the run's window (`submittedDate`).
- **Anthropic posts.** The sitemap's `lastmod` is an edit date, so a first run starts from the newest posts on
  the news, research and engineering index pages; later runs diff the sitemap as planned.

## Repository layout

| Path | What is there |
|---|---|
| `README.md` | What HorizonScan does, setup, usage of each page, evaluation, safety, changes during implementation |
| `start.command`, `start.bat`, `start.sh` | Double-click start files that install everything and open the web app |
| `config.yaml` | Every threshold, budget and model name |
| `src/horizonscan/` | The package: ingestion, analysis, retrieval, synthesis, guardrails, review, web app, evaluation |
| `tests/` | 375 offline tests (fake LLM, hashing embedder, saved fixtures) |
| `eval/` | Evaluation topics, the snapshot, replay recordings and results |
| `examples/` | Sample digests per configuration |
| `docs/architecture.png` | The architecture diagram |

## Repository map

```
start.sh / start.command / start.bat   double-click start files
config.yaml                            every threshold, budget and model name
profiles/example.yaml                  the starter profile (your profiles live in the app folder)
src/horizonscan/
  locations.py                         the app folder for profiles and data, and the one-time move
  dry_run.py                           try a plan before approving it (search only, throwaway database)
  checkpoint.py                        each run's harvest saved per source, so a failed run can be resumed
  cli.py                               entry point (web, run, plan, check-feeds, eval)
  config.py  schemas.py  storage.py    settings and secrets, Pydantic records, SQLite
  llm.py  embeddings.py                the one LLM wrapper and the embedder (budgets, traces, record/replay)
  pipeline.py                          the LCEL orchestrator
  profiles.py  profile_assistant.py    profile check and the profile assistant
  scheduler.py  runner.py              APScheduler jobs; one worker process per run
  ingestion/                           sources, discovery, linking, leaderboards, parsing, dedup, chunking, hold-back, worker
  analysis/clustering.py               theme graph, communities, growth
  retrieval/                           search plan, Retrieval Planner, follow-ups, ChromaDB store
  synthesis/                           MCP server, CrewAI agents, Thought Generator, Critic, beam controller, baselines
  guardrails/  review/  feedback/      input and output checks, fallback; triggers and queue; preference weights
  digest/  notify/  observability/     digest renderer; email; traces, alerts, run report
  evaluation.py                        snapshot, configurations A/B/C, fault tests, results
  web/                                 Dash app and its seven pages
eval/                                  topics, snapshot, replay recordings, results
examples/                              sample digests per configuration
tests/                                 375 offline tests (fake LLM, hashing embedder, saved fixtures)
docs/architecture.png                  the diagram above
```

## Development

```bash
.venv/bin/python -m pytest          # 375 offline tests: no keys, no network
.venv/bin/python -m horizonscan.cli check-feeds
```
