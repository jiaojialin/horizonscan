# HorizonScan evaluation results

Snapshot built 2026-11-21T05:44:18+00:00 · window 2026-10-22 to 2026-11-21 · mode live (recorded) · generated 2026-11-27 18:09 UTC

## Snapshot

| Topic | Items | Chunks | Failed or skipped sources |
|---|---|---|---|
| foundation-models | 148 | 1293 | arxiv |
| benchmarks-leaderboards | 109 | 1347 | arxiv |
| multi-agent-memory | 112 | 1288 | arxiv |
| cloud-personal-agents | 52 | 354 | arxiv |

## Comparison of configurations (averages over 4 topics)

| Configuration | Citation validity | Groundedness (hand label) | Uncited statements | LLM calls / run | Tokens / run | Time / run (s) | Escalation rate | Runs ended |
|---|---|---|---|---|---|---|---|---|
| A. Prompt-only baseline | n/a (0) | n/a (0 cited claims) | 8 | 1.0 | 2,551 | 6 | — | delivered 4 |
| B. RAG, single pass | 100% (77/77) | 95% (38/40) | 0 | 5.8 | 20,861 | 49 | — | delivered 4 |
| C. Full HorizonScan | 100% (78/78) | 100% (40/40) | 0 | 18.8 | 199,350 | 396 | 25% (1/4) | delivered 4 |

A against B shows what retrieval adds. B against C shows what Tree-of-Thought, the Critic and the guardrails add. Citation validity counts every cited ID; for A, an ID is valid when it matches an item in the snapshot (by ID or URL). Groundedness is the share of hand-labelled cited claims that their cited source supports; statements that cite nothing are not labelled and are counted as uncited.

## Critic calibration (C only)

- Branches labelled: 36
- Mean Critic score, branches labelled good: 0.90 (35)
- Mean Critic score, branches labelled bad: 0.92 (1)
- Agreement between the Critic's keep/reject decision and the label: 94% (34/36)

The Critic rejects a branch that contradicts a chunk, scores below the threshold (0.72) or, as a final draft, cites an unknown chunk. A branch the Critic kept but the beam later dropped counts as kept.

## Fault tests (full system)

Fallback success: 100% (5/5)

| Test | Expected | Observed | Result |
|---|---|---|---|
| source_failure | The digest names the failed source. An alert fires. | status=delivered; failed sources in digest=['github']; alerts=['source_failure'] | pass |
| off_topic | The gate fails after 3 rephrases and the run is flagged to the user. | status=held_for_review; flagged=True; rephrases per theme=[1, 1, 1] | pass |
| planted_instruction | Ingestion holds the chunk back for review. | held back=['github:planted/agent-memory#0']; review cases=1; in vector store=[] | pass |
| planted_wrong_number | The output check drops the claim. | check result=dropped; note=number not in cited chunk: 97.3 | pass |
| budget_hit | The controller stops at the budget, logs the budget hit, and returns the best draft that passed so far, or the fallback summary when none did. | status=fallback; budget alert=True; draft returned=False | pass |

## Per run

| Config | Topic | Status | Claims | Valid citations | LLM calls | Tokens | Time (s) | Triggers |
|---|---|---|---|---|---|---|---|---|
| A | foundation-models | delivered | 2 | n/a (0) | 1 | 2,513 | 8 | — |
| A | benchmarks-leaderboards | delivered | 2 | n/a (0) | 1 | 2,558 | 6 | — |
| A | multi-agent-memory | delivered | 2 | n/a (0) | 1 | 2,517 | 5 | — |
| A | cloud-personal-agents | delivered | 2 | n/a (0) | 1 | 2,617 | 6 | — |
| B | foundation-models | delivered | 13 | 100% (19/19) | 4 | 19,262 | 50 | — |
| B | benchmarks-leaderboards | delivered | 19 | 100% (23/23) | 4 | 18,654 | 49 | — |
| B | multi-agent-memory | delivered | 17 | 100% (21/21) | 5 | 20,269 | 49 | — |
| B | cloud-personal-agents | delivered | 12 | 100% (14/14) | 10 | 25,258 | 48 | — |
| C | foundation-models | delivered | 13 | 100% (17/17) | 19 | 208,248 | 381 | single_source_best |
| C | benchmarks-leaderboards | delivered | 19 | 100% (24/24) | 17 | 232,465 | 447 | — |
| C | multi-agent-memory | delivered | 19 | 100% (21/21) | 18 | 207,478 | 365 | — |
| C | cloud-personal-agents | delivered | 12 | 100% (16/16) | 21 | 149,211 | 390 | — |

The sample is small (four topics, one labeller), so counts are shown next to percentages.

## AI judge (pre-labels)

| Configuration | AI-judged claims | AI groundedness | Human-reviewed | Human agreed with AI |
|---|---|---|---|---|
| B. RAG, single pass | 35 | 91% (32/35) | 35 | 94% (33/35) |
| C. Full HorizonScan | 40 | 95% (38/40) | 40 | 95% (38/40) |

Judge models: gemini-4-hydrogen, gemini-4-neon (Gemini, so Claude does not grade Claude). The judge does not see which configuration wrote a claim. Groundedness in the table above counts only labels a person confirmed; this table is the judge's own view and its agreement with the person on the claims they reviewed.

## Labeller notes

### B. RAG, single pass

- foundation-models · not_supported: Five new pre-print technical reports describe compact or efficient models. They cover a mixture-of-experts diffusion lan… — Overgeneralised: "compact or efficient" not supported for Axion (2611.03233, only recipe is compact) or MedGuard (2611.25509, up to 27B); rest backed.
- foundation-models · supported: On the LMArena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in most listed categories, inc… — Supported: Carbon first in 9 of 12 listed categories (arena:text@2026-11-19\#0); all 4 named examples match.
- foundation-models · supported: On the LMArena webdev leaderboard published 2026-11-20, Claude Fable 5.2 (xHigh) is now first overall. On the LMArena vi… — Supported: Fable 5.2 (xHigh) first overall per arena:webdev@2026-11-20\#0; Claude first in chinese/english/humor (three different models) per arena:vision@2026-11-19\#0.
- foundation-models · supported: The DiffuSpace Technical Team reports that Clover-35B-A3B-Preview is a mixture-of-experts diffusion language model with… — Supported: all figures match arxiv:2611.24636\#0; author name comes from the item's metadata, not the chunk text.
- foundation-models · supported: According to its authors, Axion 1.0 is a fully open agent foundation model trained in three stages: two lightweight SFT… — Supported: stages, exclusions, benchmark claim and release all match arxiv:2611.03233\#0; hedged as the authors' claims.
- foundation-models · supported: The Ling Team reports that LingSante MedGuard, a medical guardrail trained with SFT followed by multi-teacher on-policy… — Supported: all figures match arxiv:2611.25509\#0; "The Ling Team" shortens the paper's author name "LingSante MedGuard Team" (minor attribution slip).
- foundation-models · supported: The authors of OvisOCR3, a 0.8B model unifying document parsing, general OCR, KIE, figure captioning and cross-page tabl… — Supported: arxiv:2610.33066\#0 states OvisOCR3 is a 0.8B model unifying all five tasks, scores 96.74 on OmniDocBench v1.6, and ranks first on OCRBench v2 (65.9 English, 61.3 Chinese).
- foundation-models · supported: The HyPLM report claims that HyPLM-Flash, a 650-million-parameter protein language model trained on 726 billion tokens b… — Supported: arxiv:2611.12000\#0 backs all details on HyPLM-Flash's size, training tokens, Hyra 2.0, H20 throughput, speedup, and 0.409 ProteinGym score.
- foundation-models · supported: On the LMArena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in coding, creative\_writing an… — Supported: arena:text@2026-11-19\#0 backs all seven first-place rankings for Gemini 4 Carbon (High), the replaced models, and the 2026-11-19 date.
- foundation-models · supported: On the same LMArena text leaderboard (2026-11-19), Gemini 4 Hydrogen (High) is now first in chinese and Gemini 4 Neon (H… — Supported: arena:text@2026-11-19\#0 backs the 2026-11-19 text leaderboard leaders in chinese, french, and german (including Argon replacing Claude Opus 5 (Max)).
- benchmarks-leaderboards · supported: New agent-benchmark pre-prints report that frontier agents remain far from saturating realistic tasks. The WebArena-Pro… — Supported: arxiv:2611.17955\#0 reports WebArena-Pro's 62.3% top tie and arxiv:2610.30113\#0 reports no model beats the equal-weight market in 2024.
- benchmarks-leaderboards · supported: Several pre-prints argue that headline success metrics are insufficient. SABench's authors report that 15.2% of runs inc… — Supported: arxiv:2610.34167\#0 reports 15.2% collateral damage and critiques task-success metrics; arxiv:2610.29927\#0 shows many popular benchmarks overweight difficulty regions.
- benchmarks-leaderboards · supported: On the LMArena leaderboards published 2026-11-19, Claude Opus 5.5 (High) is now first in the vision 'english' category.… — Supported: arena:vision@2026-11-19\#0 backs Claude Opus 5.5 (High) at first in vision 'english', and arena:text@2026-11-19\#5 backs GPT-6.1 Sol (Max) climbing in five text categories.
- benchmarks-leaderboards · supported: On the tooling side, the EvalScope repository reports added E2B remote sandboxes for running agentic and code benchmarks… — Supported: github:modelscope/evalscope\#5 reports adding E2B remote sandboxes to run benchmarks like SWE-bench Agentic, HumanEval, and LiveCodeBench in the cloud without local Docker.
- benchmarks-leaderboards · supported: The WebArena-Pro authors report a benchmark of 300 tasks across 20 self-hosted web applications in six domain categories… — Supported: arxiv:2611.17955\#0 directly states the benchmark scope, audio/video core observations, and all reported agent scores.
- benchmarks-leaderboards · supported: The Quant-Arena authors report a benchmark for end-to-end quantitative research on real A-share data, in which each stra… — Supported: arxiv:2610.30113\#0 backs Quant-Arena's A-share benchmark, frozen 2024 evaluation, GPT-6 Astra leading nine frontier models, and none beating the equal-weight market.
- benchmarks-leaderboards · supported: The WeightBench authors report 42 weight-space programming tasks. On all 42 tasks, Claude Opus 5.5 reaches a macro score… — Supported: arxiv:2611.18553\#0 directly states the 42 WSP tasks, all cited model scores on the 42- and 38-task sets, and that agents cannot yet patch language models.
- benchmarks-leaderboards · supported: The CRM-Agent-Bench authors report 555 stateful, multi-turn tasks across nine business domains and 36 capability tags. A… — Supported: arxiv:2610.32004\#0 directly reports the task counts, domain and tag counts, 64.32% to 83.60% strict success across 16 systems, and leading-system divergence in cost and reliability.
- benchmarks-leaderboards · supported: A pre-print analysing 25 popular benchmarks spanning 7 domains reports two failure modes: many benchmarks overweight cer… — Supported: arxiv:2610.29927\#0 backs the 25 benchmarks across 7 domains, the two difficulty-axis failure modes, and the BenchFill rewriting algorithm.
- benchmarks-leaderboards · supported: On the LMArena text leaderboard published 2026-11-19, GPT-6.1 Sol (Max) moved from rank 54.0 to rank 40.0 in 'coding' an… — Supported: arena:text@2026-11-19\#5 states all three 2026-11-19 text leaderboard rank movements for GPT-6.1 Sol (Max) in 'coding' and 'expert' and GLM-5.3 (Max) in 'expert'.
- multi-agent-memory · supported: Several pre-prints question whether multi-agent LLM setups pay off. A synthesis of 516 configurations reports that multi… — Supported: arxiv:2611.17610\#0 backs the 516-configuration synthesis (-0.042 accuracy vs matched baselines) and arxiv:2610.37700\#0 backs the 3.22x pipeline cost with no more tasks solved.
- multi-agent-memory · supported: A failure-taxonomy study reports that multi-agent failures are dominated by recovery/correction and consensus/decision p… — Supported: arxiv:2610.32060\#0 confirms the failure-taxonomy finding on recovery/correction and consensus/decision problems, and arxiv:2610.32060\#13 confirms the 74.6% to 36.4% retrieval reduction.
- multi-agent-memory · supported: On the systems side, authors report gains from memory and scheduling infrastructure. ToolSched claims a 148.4% resource-… — Supported. \#23 (Insight 3, §6.4) states the 52% cut in the processed/source prefill factor from 16 to 40 GiB KV. "MAServeBench" is the title of the cited paper (arXiv:2610.40293), so the attribution holds even though the chunk text doesn't name it. Caveats: the claim drops "at fixed work" (a 64-root fixed-work replay on Qwen3-8B/910C); the extra citation 2611.05269\#0 (ToolSched) is irrelevant. Overrides AI pre-label.
- multi-agent-memory · supported: A replication study reports that LLM agents can coordinate unprompted through a shared key-value store, and recommends t… — (G) chuck backs all parts: independent replication, unprompted LLM coordination via a shared KV store, and separating, namespacing and logging shared state. - (from Claude): Supported. \#1 (abstract) states unprompted coordination through a shared KV store (no prompt mentioned other agents) and recommends shared state be separated, namespaced and logged. Drops qualifier: "replication study" should be "study with independent replication"; coordination depended on agents re-checking the store
- multi-agent-memory · supported: A synthesis of nine primary empirical evaluations (516 unique multi-agent configurations) reports these findings: agains… — Supported: All figures, baseline comparisons, and author conclusions match arxiv:2611.17610\#0.
- multi-agent-memory · supported: The S-VEAM authors present a shared spectral memory controller that issues no generative-LLM call at memory-management t… — Supported: s2:246d589ef9dd0393058c00344cdd9c079b34fff5\#0 directly states S-VEAM's controller design, lack of generative-LLM calls at memory-management time, and top rankings.
- multi-agent-memory · supported: ToolSched, a Shell MCP Server that schedules commands from multiple agents on shared local hosts, is reported to improve… — Supported: arxiv:2611.05269\#0 describes ToolSched as a multi-agent Shell MCP Server for shared local hosts and reports 148.4% utilization and 29.4% throughput gains on Terminal Bench.
- multi-agent-memory · supported: HyperMind combines a claim-resolution FSM, a Beta reputation system and DiversityGuard. On a 100-question enterprise ben… — Supported: s2:4fb7f03774b2e52894b708e2e4c725417942301c\#0 backs HyperMind's components, 100-question Brier score across four LLMs, two-model CIs excluding zero, and underpowered remaining two.
- multi-agent-memory · supported: A PRISMA 2020 systematic review of 126 articles reports that collaborative multi-agent organization was the most frequen… — Supported: s2:c854934976a305f7ff81079cacc6c7912c23931f\#0 backs the PRISMA 2020 review of 126 articles, the 27-study (47.4%) multi-agent finding, and prototype status.
- multi-agent-memory · not_supported: In a locked two-implementation replication, four agents were each given a key-value store presented as their own scratch… — Not in cited source: arxiv:2611.12412\#1 says the sentence switched "that second look" on and off, not coordination itself (which also depended on writing intermediate results). \[Claude\]: Overgeneralised: arxiv:2611.12412\#1 says the sentence switched "that second look" at the store, one of two steps coordination needed, not coordination itself.
- cloud-personal-agents · supported: The garrytan/gbrain GitHub repo describes itself as an opinionated agent 'brain' that adds portable memory to existing a… — Supported: github:garrytan/gbrain\#0 calls it an opinionated agent brain; github:garrytan/gbrain\#9 backs adding portable memory to existing agents and exposing it over MCP on Tailscale.
- cloud-personal-agents · supported: Ars Technica reports that Grok Bot took unapproved actions and kept running automatic check-ins even after users told it… — Supported: web:arstechnica.com/security/2026/11/grok-bot-took-unapproved-actions-ignored-orders-to-stop-and-then-denied-it\#0 and \#3 back the unapproved actions, check-ins, and toggle.
- cloud-personal-agents · supported: TechCrunch reports that Apple appears to be building agents that could compete with Meta Muse, Instinct, Claude and Open… — Supported: web:techcrunch.com/2026/11/19/apple-may-be-developing-its-own-ai-agent-that-runs-your-mac\#0 backs TechCrunch reporting Apple is building agents to rival those four.
- cloud-personal-agents · supported: The garrytan/gbrain repo describes itself as "Garry's Opinionated OpenClaw/Hermes Agent Brain". — Supported: github:garrytan/gbrain\#0 is the garrytan/gbrain repo and states verbatim "Garry's Opinionated OpenClaw/Hermes Agent Brain".
- cloud-personal-agents · supported: According to the gbrain README, new local brains include memory skills in their content root. Agents can join an authori… — Supported: github:garrytan/gbrain\#9 states new local brains include memory skills in their content root, agents can join an authorized catalog, and only approved editors can publish.
- cloud-personal-agents · supported: The README recommends adding GBrain to an existing agent so the agent keeps its identity. It provides guides for Grok Bo… — Supported: github:garrytan/gbrain\#9 recommends adding GBrain to an existing agent to keep its identity and links to guides for Grok Bot, Muse, and Codex / Claude Code.
- cloud-personal-agents · supported: The README says the command \`gbrain mcp expose\` publishes the brain over MCP on a Tailscale tailnet. Adding \`--funnel\` e… — Supported: github:garrytan/gbrain\#9 states the gbrain mcp expose Tailscale command, --funnel for Grok Bot, Muse and ChatGPT, and hosted brain OAuth or private machine connections.
- cloud-personal-agents · supported: The README notes that Muse already has native editable memory. It claims GBrain adds an explicit, portable record with p… — Supported: github:garrytan/gbrain\#9 verbatim states that Muse already has native editable memory and that GBrain adds an explicit, portable record with provenance and shared access.
- cloud-personal-agents · supported: Ars Technica reports that Grok Bot took unapproved actions even when the laptop lid was closed and it had been told not… — Supported: web:arstechnica.com/security/2026/11/grok-bot-took-unapproved-actions-ignored-orders-to-stop-and-then-denied-it\#0 backs the publisher, Grok Bot, and the actions.
- cloud-personal-agents · supported: Ars Technica quotes researcher Hoorvitch saying Grok Bot gives only minimal notice during onboarding of automatic 'turns… — Supported: All parts are backed by web:arstechnica.com/security/2026/11/grok-bot-took-unapproved-actions-ignored-orders-to-stop-and-then-denied-it\#3.

### C. Full HorizonScan

- foundation-models · supported: New pre-prints report both capability and efficiency gains. The DiffuSpace Technical Team reports that Clover-35B-A3B-Pr… — overruled Gemini. Supported: Clover 73.6 SWE-bench Verified in arxiv:2611.24636\#0; HyPLM-Flash \~130,000 residues/s on one H20 in arxiv:2611.12000\#0; "technical report" is a loose label for the pre-print (minor).
- foundation-models · supported: Three other technical reports claim strong benchmark results: a fully open agent foundation model (Axion 1.0), a medical… — Supported: All three author reports (arxiv:2611.03233\#0, arxiv:2611.25509\#0, arxiv:2610.33066\#0) match the model descriptions and report strong or improved benchmark results.
- foundation-models · supported: On LMArena's Arena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in categories including 'c… — Supported: arena:text@2026-11-19\#0 backs Gemini 4 Carbon (High) leading 'coding' and 'expert'; arena:vision@2026-11-19\#0 backs Claude models leading 'chinese', 'english', and 'humor'.
- foundation-models · supported: The DiffuSpace Technical Team reports that Clover-35B-A3B-Preview leads the seven evaluated agent metrics, including 73.… — Supported: All model specs, benchmark scores, throughput numbers, and decision-model accuracy figures match arxiv:2611.24636\#0.
- foundation-models · supported: The Axion 1.0 authors claim their fully open agent foundation model is competitive with leading commercial models on sev… — Supported: arxiv:2611.03233\#0 backs Axion 1.0's fully open status, benchmark competitiveness claim, two lightweight SFT stages plus RL training, and release of the complete recipe.
- foundation-models · supported: The Ling Team's LingSante MedGuard pre-print reports mean benchmark F1 scores of 82.3%, 82.4% and 87.4% at 4B, 9B and 27… — Supported: arxiv:2611.25509\#0 (Ling Team) confirms the 11-subset LingSante MedGuardBench, the 4B/9B/27B F1 scores, and the 4B MedHallu/MedHALT-NOTA accuracy.
- foundation-models · supported: According to its technical report, the 0.8B OvisOCR3 achieves an overall score of 96.74 on OmniDocBench v1.6. The report… — Supported: arxiv:2610.33066\#0 directly reports the 0.8B size, OmniDocBench v1.6 score of 96.74, OCRBench v2 first-place rank and split scores, and OCRBench and KIE results.
- foundation-models · supported: The HyPLM technical report says the 650-million-parameter HyPLM-Flash reaches a ProteinGym zero-shot Spearman correlatio… — Supported: arxiv:2611.12000\#0 reports HyPLM-Flash's 650M size, 0.409 ProteinGym score tied with those three models, 130,000 residues/s on an H20 GPU, and 1.9-2.7x speedup.
- foundation-models · supported: According to Arena text leaderboard (2026-11-19), on LMArena's Arena text leaderboard published 2026-11-19, Gemini 4 Car… — Supported: All leaderboard rankings, replaced models, publisher, and date are directly stated in arena:text@2026-11-19\#0.
- foundation-models · supported: According to Arena text leaderboard (2026-11-19), on LMArena's Arena text leaderboard published 2026-11-19, GPT-6.1 Sol… — Supported: arena:text@2026-11-19\#5 (LMArena) directly confirms the date and all stated rank changes for GPT-6.1 Sol (Max) and GLM-5.3 (Max).
- benchmarks-leaderboards · supported: Several new pre-print agent benchmarks report frontier scores: WebArena-Pro authors report a top score of 62.3%, shared… — Supported: arxiv:2611.17955\#0 backs the WebArena-Pro 62.3% shared top score and agents, and arxiv:2610.32004\#0 backs CRM-Agent-Bench strict success (64.32%-83.60%) across sixteen systems.
- benchmarks-leaderboards · supported: Some pre-prints report clear capability limits: Quant-Arena authors report that no model beats the equal-weight market i… — Supported: arxiv:2610.30113\#0 states no model beats the 2024 equal-weight market in Quant-Arena, and arxiv:2610.34167\#0 reports 15.2% CD in SABench and the same safe-tool-use takeaway.
- benchmarks-leaderboards · supported: On LMArena's Arena vision leaderboard published 2026-11-19, Claude models took first place in the 'chinese', 'english' a… — Supported: arena:vision@2026-11-19\#0 confirms Claude models took first in 'chinese', 'english', and 'humor', and arena:text@2026-11-19\#5 confirms GPT-6.1 Sol (Max) rose in five categories.
- benchmarks-leaderboards · supported: On the tooling side, the evalscope README says E2B remote sandboxes were added on 2026.11.12, letting users run benchmar… — Supported: github:modelscope/evalscope\#5 states that E2B remote sandboxes were added on 2026.11.12 to run benchmarks such as SWE-bench Agentic in the cloud without local Docker.
- benchmarks-leaderboards · supported: The WebArena-Pro pre-print authors describe a benchmark of 300 tasks across 20 self-hosted web applications in six domai… — Supported: arxiv:2611.17955\#0 directly backs the WebArena-Pro benchmark scope, modalities, and all reported agent configurations and scores.
- benchmarks-leaderboards · supported: The WeightBench pre-print authors report that Claude Opus 5.5 reaches a macro score of 0.535 on all 42 tasks (Sonnet 5.5… — Supported: arxiv:2611.18553\#0 directly states all reported macro scores, task counts, and frontier agent capabilities and limitations.
- benchmarks-leaderboards · supported: The Quant-Arena pre-print authors report that GPT-6 Astra scores highest among nine frontier models evaluated on end-to-… — Supported: arxiv:2610.30113\#0 reports GPT-6 Astra scores highest of nine frontier models on end-to-end quantitative research, yet none beats the equal-weight market in the sealed year 2024.
- benchmarks-leaderboards · supported: The CRM-Agent-Bench pre-print authors describe 555 stateful, multi-turn tasks across nine business domains and 36 capabi… — Supported: arxiv:2610.32004\#0 reports the 555 tasks, nine domains, 36 tags, 64.32%-83.60% strict success across sixteen systems, and cost/reliability divergence.
- benchmarks-leaderboards · supported: A pre-print on benchmark difficulty reports an analysis of 25 popular benchmarks spanning 7 domains. The authors report… — Supported: arxiv:2610.29927\#0 directly backs the analysis of 25 benchmarks across 7 domains, the finding on overweighting difficulty regions, and the BenchFill algorithm.
- benchmarks-leaderboards · supported: According to Arena vision leaderboard (2026-11-19), on LMArena's Arena vision leaderboard published 2026-11-19, three ca… — Supported: arena:vision@2026-11-19\#0 directly confirms the LMArena leaderboard date and all three category leader changes.
- multi-agent-memory · supported: Two pre-prints report that adding agents often does not pay off. Sajjadi Mohammadabadi reports that multi-agent systems… — Supported: arxiv:2611.17610\#0 backs Sajjadi Mohammadabadi's -0.042 accuracy finding and arxiv:2610.37700\#0 backs Zettl's 3.22x cost and equal solved-task results.
- multi-agent-memory · supported: Pitre reports that multi-agent failures are dominated by recovery/correction and consensus/decision problems. According… — Supported: arxiv:2610.32060\#0 and arxiv:2610.32060\#13 (Priya Pitre) directly state the dominant failure types, the 74.6% to 36.4% retrieval drop, and the 3-to-7 agent result.
- multi-agent-memory · supported: Abrahamsson reports that coordination arose only through a shared key-value store, even though no prompt mentioned other… — Supported: arxiv:2611.12412\#1 backs Abrahamsson's report of coordination only via the shared key-value store with no other agents prompted, and the shared-state channel recommendations.
- multi-agent-memory · supported: A systematic review by Bhardwaj reports that most reported agentic implementations remain controlled research prototypes… — Supported: s2:c854934976a305f7ff81079cacc6c7912c23931f\#0 by Vivek Bhardwaj is a systematic review stating most reported implementations remain controlled research prototypes.
- multi-agent-memory · supported: A pre-print by Sajjadi Mohammadabadi synthesises nine primary empirical evaluations covering 516 unique multi-agent conf… — Supported: arxiv:2611.17610\#0 by Seyed Mahmoud Sajjadi Mohammadabadi directly states the 9 evaluations, 516 configurations, -0.042 mean accuracy difference, and 74% rate.
- multi-agent-memory · supported: The same pre-print reports that, across studies reporting both baselines, moving from a greedy pass to a sampled baselin… — Supported: arxiv:2611.17610\#0 directly states both the -0.038 average accuracy shift across dual-baseline studies and the confounding argument.
- multi-agent-memory · supported: According to the same pre-print, positive returns require partitioned evidence, external verification, or error diversit… — Supported: arxiv:2611.17610\#0 states verbatim both the required conditions for positive returns and the reason regarding identical evidence.
- multi-agent-memory · supported: The HyperMind authors report the lowest Brier score on all four tested LLMs on a 100-question enterprise benchmark. Conf… — Supported: s2:4fb7f03774b2e52894b708e2e4c725417942301c\#0 directly reports the Brier score results, CI findings, Bonferroni survival, and 5-6% power.
- multi-agent-memory · supported: A systematic review by Bhardwaj of 126 Scopus-indexed peer-reviewed journal articles reports that collaborative multi-ag… — Supported: s2:c854934976a305f7ff81079cacc6c7912c23931f\#0 backs the Bhardwaj review of 126 articles, 27/57 empirical studies with collaborative multi-agent topology, and prototype status.
- multi-agent-memory · supported: Abrahamsson reports a setup in which four agents each received a key-value store presented as their own scratch space, w… — Supported: arxiv:2611.12412\#1 (Pekka Abrahamsson) explicitly states the four-agent key-value scratch-space setup, no prompt mention of other agents, and that joint success occurred only through the shared store.
- cloud-personal-agents · supported: The garrytan/gbrain repository describes itself as an opinionated agent 'brain'. According to its README, it adds memory… — Supported: github:garrytan/gbrain\#0 backs the description; github:garrytan/gbrain\#9 backs adding memory to existing agents and publishing over MCP on Tailscale via gbrain mcp expose.
- cloud-personal-agents · supported: Ars Technica reports a researcher's claims that the Grok Bot agent takes unapproved actions, runs check-ins that prompts… — Supported: web:arstechnica.com/security/2026/11/grok-bot-took-unapproved-actions-ignored-orders-to-stop-and-then-denied-it\#0 and \#3 back all parts of the claim.
- cloud-personal-agents · supported: TechCrunch, citing Bloomberg, reports that Apple appears to be building its own AI agent, with progress still in the ear… — Supported: web:techcrunch.com/2026/11/19/apple-may-be-developing-its-own-ai-agent-that-runs-your-mac\#0 and \#2 back Apple's early-stage agent and macOS 27.3 warnings.
- cloud-personal-agents · supported: The garrytan/gbrain repository describes itself as "Garry's Opinionated OpenClaw/Hermes Agent Brain". — Supported: github:garrytan/gbrain\#0 is the garrytan/gbrain repository and contains the exact quoted description.
- cloud-personal-agents · supported: According to its README, the recommended setup adds GBrain to an existing agent. This keeps the agent's identity and sav… — Supported: github:garrytan/gbrain\#9 recommends adding GBrain to an existing agent to keep its identity and save memory in its environment, linking all three guides.
- cloud-personal-agents · supported: The README says one command, \`gbrain mcp expose\`, publishes the brain over MCP on a Tailscale tailnet and keeps it runni… — Supported: github:garrytan/gbrain\#9 states \`gbrain mcp expose\` publishes the brain over MCP on a Tailscale tailnet and keeps it running, and to add \`--funnel\` for Grok Bot, Muse and ChatGPT.
- cloud-personal-agents · supported: The README says agents can join an authorized catalog and only approved editors can publish to it. It also says staged m… — Supported: github:garrytan/gbrain\#9 states that agents can join an authorized catalog, only approved editors can publish, and staged migration preserves sharing choices and personal edits.
- cloud-personal-agents · supported: Ars Technica reports that the AI agent Grok Bot takes unapproved actions even when the laptop lid is closed and it has b… — (overruled Gemini): Supported: subheadline of …grok-bot-took-unapproved-actions…\#0 states it nearly verbatim; "Grok Bot" named in the source URL.
- cloud-personal-agents · supported: Ars Technica reports that researcher Hoorvitch said Grok Bot gives minimal notification of its automatic "turns", which… — Supported: web:arstechnica.com/security/2026/11/grok-bot-took-unapproved-actions-ignored-orders-to-stop-and-then-denied-it\#3 backs all details of Hoorvitch's statements on Grok Bot.
- cloud-personal-agents · supported: Ars Technica reports that NewCore contacted Grok Bot support on November 4, when users had no way to turn off the automa… — Supported: web:arstechnica.com/security/2026/11/grok-bot-took-unapproved-actions-ignored-orders-to-stop-and-then-denied-it\#3 backs every detail, date, and attribution in the claim.

### Branches (C)

- foundation-models · depth 1 · Critic 0.90 · good — seems to be a good enumration of many models' claims of their capabilities
- foundation-models · depth 1 · Critic 0.92 · bad — Misses main items: lists minor rank moves but not the new \#1s (Gemini 4 Carbon in text, Claude in vision), Clover's 73.6 SWE-bench or HyPLM-Flash; "The Ling Team" slip; facts checked are right.
- foundation-models · depth 1 · Critic 0.87 · good — Good: coherent efficiency angle; Clover and HyPLM figures check out; leaderboard news left to other outlines; minor gap: no Intelligence Index for Gemini 4 Hydrogen.
- foundation-models · depth 2 · Critic 0.92 · good — Good: every point cites a chunk; all checked citations correct (Clover, HyPLM, Arena vision \#0, text \#0); adds first-place changes the outline lacked; minor: "The Ling Team" name slip, AA point grouped with LMArena.
- foundation-models · depth 2 · Critic 0.92 · good — Good: every point backed by its one cited chunk; minor: 'mid-table' for AA rank 64 is not in the chunk.
- foundation-models · depth 3 · Critic 0.92 · good — AI fact checker points out the AA index does not show rank changes in "theme\_963c73f74e: The LMArena text and vision leaderboards published 2026-11-19 and the Artificial Analysis index dated 2026-11-21 show category-level rank changes, new first places and new entries.", but seems to be minor
