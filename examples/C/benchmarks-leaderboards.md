# Digest: Benchmarks and leaderboards

Run run_70cafabb8382 · window 2026-10-22 to 2026-11-21 · generated 2026-11-21 06:28 UTC

## Executive summary

Several new pre-print agent benchmarks report frontier scores: WebArena-Pro authors report a top score of 62.3%, shared by Codex with GPT 6.1 Sol and Claude Code with Claude Opus 5.5, and CRM-Agent-Bench authors report strict success from 64.32% to 83.60% across sixteen systems. [[1]](https://arxiv.org/abs/2611.17955) [[2]](https://arxiv.org/abs/2610.32004)
Some pre-prints report clear capability limits: Quant-Arena authors report that no model beats the equal-weight market in 2024, and SABench authors report that 15.2% of runs incur collateral damage, suggesting task success alone is a poor proxy for safe tool use. [[3]](https://arxiv.org/abs/2610.30113) [[4]](https://arxiv.org/abs/2610.34167)
On LMArena's Arena vision leaderboard published 2026-11-19, Claude models took first place in the 'chinese', 'english' and 'humor' categories, while the Arena text leaderboard of the same date shows GPT-6.1 Sol (Max) rising in several categories. [[5]](https://lmarena.ai/leaderboard/vision) [[6]](https://lmarena.ai/leaderboard/text)
On the tooling side, the evalscope README says E2B remote sandboxes were added on 2026.11.12, letting users run benchmarks such as SWE-bench Agentic in the cloud without local Docker. [[7]](https://github.com/modelscope/evalscope)

## Themes

- **LLM agent and benchmark evaluation**: 39 items, new theme. New pre-print agent benchmarks (WebArena-Pro, WeightBench, Quant-Arena, CRM-Agent-Bench) report headline scores and capability limits, and one pre-print questions how well benchmarks cover the difficulty axis.
- **AI model benchmarks and evaluation leaderboards**: 36 items, new theme. LMArena's 2026-11-19 text and vision leaderboards show new category leaders and rank movements, while pre-prints caution about ranking reliability and side effects that task success misses.
- **LLM tools, frameworks, and awesome lists**: 23 items, new theme. Open-source evaluation tooling and lists (evalscope, lighteval, vectara's hallucination leaderboard, awesome-harness-engineering) describe the frameworks used to run and track LLM evaluations.

## Updates

### LLM agent and benchmark evaluation

- The WebArena-Pro pre-print authors describe a benchmark of 300 tasks across 20 self-hosted web applications in six domain categories, treating audio and video as core observations alongside text and vision. They report a best score of 62.3%, shared by Codex with GPT 6.1 Sol and Claude Code with Claude Opus 5.5, followed by OpenCode with Kimi 3.1 Pro at 60.7%. The strongest GenericAgent configurations, Gemini 3.1 Pro omni and Gemma4 31B, both reach 30.3%. [[1]](https://arxiv.org/abs/2611.17955)
- The WeightBench pre-print authors report that Claude Opus 5.5 reaches a macro score of 0.535 on all 42 tasks (Sonnet 5.5 0.466, Haiku 5.5 0.402, DeepSeek v4-flash 0.215), and that on the 38 tasks it was run on, GPT-6.1-sol reaches 0.568 against Opus's 0.546. According to the authors, frontier agents can already read small networks and write working control policies without running them, but cannot yet patch language models, compress them without data, or tell an impossible edit from a hard one. [[8]](https://arxiv.org/abs/2611.18553)
- The Quant-Arena pre-print authors report that GPT-6 Astra scores highest among nine frontier models evaluated on end-to-end quantitative research, yet that no model beats the equal-weight market in the sealed year 2024. [[3]](https://arxiv.org/abs/2610.30113)
- The CRM-Agent-Bench pre-print authors describe 555 stateful, multi-turn tasks across nine business domains and 36 capability tags. They report strict success from 64.32% to 83.60% across sixteen systems, and say the closely grouped leading systems diverge sharply in cost and per-domain reliability. [[2]](https://arxiv.org/abs/2610.32004)
- A pre-print on benchmark difficulty reports an analysis of 25 popular benchmarks spanning 7 domains. The authors report that many benchmarks implicitly overweight certain difficulty regions, so their leaderboard conclusions should be interpreted with caution, and they propose BenchFill, a difficulty-targeted item rewriting algorithm, to reduce local coverage gaps. [[9]](https://arxiv.org/abs/2610.29927)

### AI model benchmarks and evaluation leaderboards

- According to Arena vision leaderboard (2026-11-19), on LMArena's Arena vision leaderboard published 2026-11-19, three categories have new leaders. Claude Opus 5 (High) is now first in 'chinese', replacing Gemini 3.8 Flash (High). Claude Opus 5.5 (High) is now first in 'english', replacing Claude Opus 4.6 (High). Claude Fable 5 (High) is now first in 'humor', replacing Muse Spark. [[5]](https://lmarena.ai/leaderboard/vision)
- According to Arena vision leaderboard (2026-11-19), on the same LMArena vision leaderboard (2026-11-19), Claude Sonnet 5.5 (xHigh) enters 'chinese' at rank 6 and Claude Opus 5.5 (High) at rank 7, and Claude Fable 5.2 (Max) enters 'diagram' at rank 16. In 'diagram', GPT-6 Astra (Max) moved from rank 36 to 33 and Gemma 4 31B from rank 49 to 45. [[5]](https://lmarena.ai/leaderboard/vision) [[10]](https://lmarena.ai/leaderboard/vision)
- According to Arena text leaderboard (2026-11-19), on LMArena's Arena text leaderboard published 2026-11-19, GPT-6.1 Sol (Max) moved from rank 54.0 to 40.0 in 'coding', from 39.0 to 31.0 in 'expert' and from 71.0 to 54.0 in 'chinese'. GLM-5.3 (Max) moved from rank 19.0 to 16.0 in 'expert'. [[6]](https://lmarena.ai/leaderboard/text)
- A medical-reasoning pre-print reports that the open-weight models Qwen 3.5 35B and GPT-OSS 120B score 84.3% and 83.1% overall, placing them in the middle of the roster. The authors also report that the four leading models (Qwen 3.7 Plus, GPT-5.6 Luna, DeepSeek V4 Pro and DeepSeek V4 Flash) have overlapping confidence intervals on every benchmark, so their leaderboard resolves model tiers, not individual positions within the leading tier. [[11]](https://arxiv.org/abs/2611.00460)
- The SABench pre-print authors report that, across 2,211 model-task pairs from 11 frontier LLMs, 15.2% of runs incur collateral damage. They say the risk is concentrated in ambiguity tasks (38.8% violation rate), while non-ambiguous traps average 8.4%. They also report that 12.8% of goal-satisfied runs still produce unauthorized writes and that collateral-damage rates vary by 4.7× across models at comparable goal rates. [[4]](https://arxiv.org/abs/2610.34167)

### LLM tools, frameworks, and awesome lists

- The vectara/hallucination-leaderboard repo describes itself as a leaderboard comparing LLM performance at producing hallucinations when summarizing short documents. [[12]](https://github.com/vectara/hallucination-leaderboard)
- The modelscope/evalscope repo describes itself as a streamlined and customizable framework for efficient large model (LLM, VLM, AIGC) evaluation and performance benchmarking. Its README says E2B remote sandboxes were added on 2026.11.12, letting users run benchmarks such as SWE-bench Agentic, HumanEval and LiveCodeBench in the cloud without local Docker. [[13]](https://github.com/modelscope/evalscope) [[7]](https://github.com/modelscope/evalscope)
- The evalscope README lists a 2026.06.23 expansion of agent and code evaluation. This expansion added the BigCodeBench, SWE-bench Multilingual, BrowseComp, MCP-Atlas and GDPval benchmarks, plus OpenCode and OpenHands runners. [[7]](https://github.com/modelscope/evalscope)
- The huggingface/lighteval repo describes itself as an all-in-one toolkit for evaluating LLMs across multiple backends. [[14]](https://github.com/huggingface/lighteval)
- The ai-boost/awesome-harness-engineering repo describes itself as an awesome list for AI agent harness engineering. It covers tools, patterns, evals, memory, MCP, permissions, observability and orchestration. [[15]](https://github.com/ai-boost/awesome-harness-engineering)

## Technology map

| Name | Kind | Mentioned in |
|---|---|---|
| WebArena-Pro | benchmark | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| WeightBench | benchmark | [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| Quant-Arena | benchmark | [Quant-Arena: Benchmarking LLM Agents for Quantitative Tradin](https://arxiv.org/abs/2610.30113) |
| CRM-Agent-Bench | benchmark | [CRM-Agent-Bench: Benchmarking Tool-Using Agents in Stateful ](https://arxiv.org/abs/2610.32004) |
| SABench | benchmark | [Task Success Is Not Enough: Side-effect-Aware Evaluation of ](https://arxiv.org/abs/2610.34167) |
| BenchFill | method | [Your Benchmark Is an Empirical Measure Over Difficulty](https://arxiv.org/abs/2610.29927) |
| Arena text leaderboard (LMArena) | benchmark | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Arena vision leaderboard (LMArena) | benchmark | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| vectara/hallucination-leaderboard | benchmark | [vectara/hallucination-leaderboard](https://github.com/vectara/hallucination-leaderboard) |
| modelscope/evalscope | tool | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| huggingface/lighteval | tool | [huggingface/lighteval](https://github.com/huggingface/lighteval) |
| ai-boost/awesome-harness-engineering | other | [ai-boost/awesome-harness-engineering](https://github.com/ai-boost/awesome-harness-engineering) |
| E2B remote sandboxes | tool | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| SWE-bench Agentic | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| HumanEval | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| LiveCodeBench | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| BigCodeBench | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| SWE-bench Multilingual | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| BrowseComp | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| MCP-Atlas | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| GDPval | benchmark | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| Codex | tool | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| Claude Code | tool | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| OpenCode | tool | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955), [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| OpenHands | tool | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| GenericAgent | tool | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| GPT-6.1 Sol | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text), [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955), [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| Claude Opus 5.5 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955), [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| Claude Sonnet 5.5 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| Claude Haiku 5.5 | model | [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| Claude Opus 5 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Claude Opus 4.6 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Claude Fable 5 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Claude Fable 5.2 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Gemini 3.8 Flash | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Muse Spark | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Kimi 3.1 Pro | model | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| Gemini 3.1 Pro omni | model | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| Gemma 4 31B | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| GPT-6 Astra | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [Quant-Arena: Benchmarking LLM Agents for Quantitative Tradin](https://arxiv.org/abs/2610.30113) |
| GLM-5.3 (Max) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| DeepSeek V4 Flash | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460), [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| DeepSeek V4 Pro | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |
| Qwen 3.5 35B | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |
| Qwen 3.7 Plus | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |
| GPT-OSS 120B | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |
| GPT-5.6 Luna | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |

## Sources

1. [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benchmark for Web Agents](https://arxiv.org/abs/2611.17955) · huggingface · abstract · `arxiv:2611.17955#0`
2. [CRM-Agent-Bench: Benchmarking Tool-Using Agents in Stateful Enterprise Environments](https://arxiv.org/abs/2610.32004) · huggingface · abstract · `arxiv:2610.32004#0`
3. [Quant-Arena: Benchmarking LLM Agents for Quantitative Trading Research](https://arxiv.org/abs/2610.30113) · huggingface · abstract · `arxiv:2610.30113#0`
4. [Task Success Is Not Enough: Side-effect-Aware Evaluation of Tool-Using Language Model Agents](https://arxiv.org/abs/2610.34167) · semantic_scholar · abstract · `arxiv:2610.34167#0`
5. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#0`
6. [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) · arena · results · `arena:text@2026-11-19#5`
7. [modelscope/evalscope](https://github.com/modelscope/evalscope) · github · readme · `github:modelscope/evalscope#5`
8. [WeightBench: Evaluating Language Models as Weight-Space Programmers](https://arxiv.org/abs/2611.18553) · huggingface · abstract · `arxiv:2611.18553#0`
9. [Your Benchmark Is an Empirical Measure Over Difficulty](https://arxiv.org/abs/2610.29927) · huggingface · abstract · `arxiv:2610.29927#0`
10. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#4`
11. [From Small to Large: Assessing Medical Reasoning, Benchmark Contamination, and Model Size in Language Models](https://arxiv.org/abs/2611.00460) · semantic_scholar · results · `arxiv:2611.00460#17`
12. [vectara/hallucination-leaderboard](https://github.com/vectara/hallucination-leaderboard) · github · abstract · `github:vectara/hallucination-leaderboard#0`
13. [modelscope/evalscope](https://github.com/modelscope/evalscope) · github · abstract · `github:modelscope/evalscope#0`
14. [huggingface/lighteval](https://github.com/huggingface/lighteval) · github · abstract · `github:huggingface/lighteval#0`
15. [ai-boost/awesome-harness-engineering](https://github.com/ai-boost/awesome-harness-engineering) · github · abstract · `github:ai-boost/awesome-harness-engineering#0`
