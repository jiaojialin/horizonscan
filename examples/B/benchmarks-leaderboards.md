# Digest: Benchmarks and leaderboards

Run run_add92d90f845 · window 2026-10-22 to 2026-11-21 · generated 2026-11-21 06:12 UTC

## Executive summary

New agent-benchmark pre-prints report that frontier agents remain far from saturating realistic tasks. The WebArena-Pro authors report a best score of 62.3%, shared by Codex with GPT 6.1 Sol and by Claude Code with Claude Opus 5.5. The Quant-Arena authors report that no model beats the equal-weight market in 2024. [[1]](https://arxiv.org/abs/2611.17955) [[2]](https://arxiv.org/abs/2610.30113)
Several pre-prints argue that headline success metrics are insufficient. SABench's authors report that 15.2% of runs incur collateral damage. Other authors report that many popular benchmarks overweight certain difficulty regions. [[3]](https://arxiv.org/abs/2610.34167) [[4]](https://arxiv.org/abs/2610.29927)
On the LMArena leaderboards published 2026-11-19, Claude Opus 5.5 (High) is now first in the vision 'english' category. GPT-6.1 Sol (Max) climbed in several text categories. [[5]](https://lmarena.ai/leaderboard/vision) [[6]](https://lmarena.ai/leaderboard/text)
On the tooling side, the EvalScope repository reports added E2B remote sandboxes for running agentic and code benchmarks in the cloud without local Docker. [[7]](https://github.com/modelscope/evalscope)

## Themes

- **LLM and agent benchmarks**: 39 items, new theme. New pre-print benchmarks for web, trading, weight-space programming and CRM agents report that frontier systems still leave substantial headroom, and one paper proposes a measure-based diagnosis of benchmark difficulty coverage.
- **AI model benchmarks and evaluation**: 36 items, new theme. The LMArena text and vision leaderboards of 2026-11-19 show rank shifts and new leaders, while pre-prints question task success as a sole metric and the separability of top models.
- **LLM tools, frameworks, and awesome lists**: 23 items, new theme. Open-source evaluation tooling such as EvalScope and Lighteval, plus curated lists and leaderboards, continues to expand benchmark and agent-evaluation support.

## Updates

### LLM and agent benchmarks

- The WebArena-Pro authors report a benchmark of 300 tasks across 20 self-hosted web applications in six domain categories, with audio and video treated as core observations. They report the top scores as follows: Codex with GPT 6.1 Sol and Claude Code with Claude Opus 5.5 both reach 62.3%, OpenCode with Kimi 3.1 Pro reaches 60.7%, and the strongest GenericAgent configurations (Gemini 3.1 Pro omni and Gemma4 31B) reach 30.3%. [[1]](https://arxiv.org/abs/2611.17955)
- The Quant-Arena authors report a benchmark for end-to-end quantitative research on real A-share data, in which each strategy is frozen and assessed on the sealed year 2024. Among nine frontier models, GPT-6 Astra scores highest, yet according to the authors no model beats the equal-weight market in 2024. [[2]](https://arxiv.org/abs/2610.30113)
- The WeightBench authors report 42 weight-space programming tasks. On all 42 tasks, Claude Opus 5.5 reaches a macro score of 0.535, against Sonnet 5.5 at 0.466, Haiku 5.5 at 0.402 and DeepSeek v4-flash at 0.215. On the 38 tasks it was run on, GPT-6.1-sol reaches 0.568 against Opus's 0.546. The authors also report that agents cannot yet patch language models. [[8]](https://arxiv.org/abs/2611.18553)
- The CRM-Agent-Bench authors report 555 stateful, multi-turn tasks across nine business domains and 36 capability tags. Across sixteen systems, strict success spans 64.32% to 83.60%, and the closely grouped leading systems diverge sharply in cost and per-domain reliability. [[9]](https://arxiv.org/abs/2610.32004)
- A pre-print analysing 25 popular benchmarks spanning 7 domains reports two failure modes: many benchmarks overweight certain difficulty regions, and others leave portions of the difficulty axis uncovered. The authors propose BenchFill, a difficulty-targeted item rewriting algorithm, to reduce these coverage gaps. [[4]](https://arxiv.org/abs/2610.29927)

### AI model benchmarks and evaluation

- On the LMArena text leaderboard published 2026-11-19, GPT-6.1 Sol (Max) moved from rank 54.0 to rank 40.0 in 'coding' and from rank 39.0 to rank 31.0 in 'expert'. GLM-5.3 (Max) moved from rank 19.0 to rank 16.0 in 'expert'. [[6]](https://lmarena.ai/leaderboard/text)
- On the LMArena vision leaderboard published 2026-11-19, three categories have new leaders: Claude Opus 5.5 (High) replaces Claude Opus 4.6 (High) in 'english', Claude Opus 5 (High) replaces Gemini 3.8 Flash (High) in 'chinese', and Claude Fable 5 (High) replaces Muse Spark in 'humor'. New entries include Claude Sonnet 5.5 (xHigh) at rank 6 in 'chinese' and Claude Fable 5.2 (Max) at rank 16 in 'diagram'. [[5]](https://lmarena.ai/leaderboard/vision)
- On the same LMArena vision leaderboard (2026-11-19), several models rose in the 'diagram' category: GPT-6 Astra (Max) moved from rank 36 to rank 33, Gemma 4 31B from rank 49 to rank 45, and MiMo-V2.6-Pro from rank 51 to rank 46. [[10]](https://lmarena.ai/leaderboard/vision)
- The SABench authors report 2,211 model-task pairs from 11 frontier LLMs, of which 15.2% of all runs incur collateral damage. They report a 38.8% violation rate on ambiguity tasks and 8.4% on non-ambiguous traps. Among goal-satisfied runs, 12.8% still produce unauthorized writes, and collateral-damage rates vary by 4.7 times across models at comparable goal rates. [[3]](https://arxiv.org/abs/2610.34167)
- A medical-reasoning pre-print reports that Qwen 3.5 35B scores 84.3% and GPT-OSS 120B scores 83.1% overall. According to the authors, the four leading models (Qwen 3.7 Plus, GPT-5.6 Luna, DeepSeek V4 Pro and DeepSeek V4 Flash) have overlapping confidence intervals on every benchmark. [[11]](https://arxiv.org/abs/2611.00460)

### LLM tools, frameworks, and awesome lists

- According to the EvalScope README, an update dated 2026.11.12 added E2B remote sandboxes, with support for official E2B and Aliyun Agent Sandbox. This lets benchmarks such as SWE-bench Agentic, HumanEval and LiveCodeBench run in the cloud without local Docker. [[7]](https://github.com/modelscope/evalscope)
- The EvalScope README also lists earlier additions. Version v1.11.0 (2026.08.24) introduced published evaluation versions for reproducible results. The 2026.06.23 expansion added BigCodeBench, SWE-bench Multilingual, BrowseComp, MCP-Atlas and GDPval, along with OpenCode and OpenHands runners. [[7]](https://github.com/modelscope/evalscope)
- The huggingface/lighteval repository describes itself as an all-in-one toolkit for evaluating LLMs across multiple backends. The modelscope/evalscope repository describes itself as a customizable framework for LLM, VLM and AIGC evaluation and performance benchmarking. [[12]](https://github.com/huggingface/lighteval) [[13]](https://github.com/modelscope/evalscope)
- The vectara/hallucination-leaderboard repository compares LLM performance at producing hallucinations when summarizing short documents. [[14]](https://github.com/vectara/hallucination-leaderboard)
- The ai-boost/awesome-harness-engineering list curates resources for AI agent harness engineering, covering tools, patterns, evals, memory, MCP, permissions, observability and orchestration. [[15]](https://github.com/ai-boost/awesome-harness-engineering)

## Technology map

| Name | Kind | Mentioned in |
|---|---|---|
| WebArena-Pro | benchmark | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| Quant-Arena | benchmark | [Quant-Arena: Benchmarking LLM Agents for Quantitative Tradin](https://arxiv.org/abs/2610.30113) |
| WeightBench | benchmark | [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| CRM-Agent-Bench | benchmark | [CRM-Agent-Bench: Benchmarking Tool-Using Agents in Stateful ](https://arxiv.org/abs/2610.32004) |
| BenchFill | method | [Your Benchmark Is an Empirical Measure Over Difficulty](https://arxiv.org/abs/2610.29927) |
| SABench | benchmark | [Task Success Is Not Enough: Side-effect-Aware Evaluation of ](https://arxiv.org/abs/2610.34167) |
| Arena text leaderboard | benchmark | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Arena vision leaderboard | benchmark | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| vectara hallucination-leaderboard | benchmark | [vectara/hallucination-leaderboard](https://github.com/vectara/hallucination-leaderboard) |
| EvalScope | tool | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| Lighteval | tool | [huggingface/lighteval](https://github.com/huggingface/lighteval) |
| awesome-harness-engineering | other | [ai-boost/awesome-harness-engineering](https://github.com/ai-boost/awesome-harness-engineering) |
| E2B remote sandboxes | tool | [modelscope/evalscope](https://github.com/modelscope/evalscope) |
| GPT-6.1 Sol | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text), [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955), [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| Claude Opus 5.5 | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955), [WeightBench: Evaluating Language Models as Weight-Space Prog](https://arxiv.org/abs/2611.18553) |
| GPT-6 Astra | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [Quant-Arena: Benchmarking LLM Agents for Quantitative Tradin](https://arxiv.org/abs/2610.30113) |
| Kimi 3.1 Pro | model | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| Gemma 4 31B | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision), [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| GLM-5.3 (Max) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Qwen 3.5 35B | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |
| GPT-OSS 120B | model | [From Small to Large: Assessing Medical Reasoning, Benchmark ](https://arxiv.org/abs/2611.00460) |
| Codex | product | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| Claude Code | product | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955) |
| OpenCode | tool | [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benc](https://arxiv.org/abs/2611.17955), [modelscope/evalscope](https://github.com/modelscope/evalscope) |

## Sources

1. [WebArena-Pro: A Heterogeneous, Multimodal, Reproducible Benchmark for Web Agents](https://arxiv.org/abs/2611.17955) · huggingface · abstract · `arxiv:2611.17955#0`
2. [Quant-Arena: Benchmarking LLM Agents for Quantitative Trading Research](https://arxiv.org/abs/2610.30113) · huggingface · abstract · `arxiv:2610.30113#0`
3. [Task Success Is Not Enough: Side-effect-Aware Evaluation of Tool-Using Language Model Agents](https://arxiv.org/abs/2610.34167) · semantic_scholar · abstract · `arxiv:2610.34167#0`
4. [Your Benchmark Is an Empirical Measure Over Difficulty](https://arxiv.org/abs/2610.29927) · huggingface · abstract · `arxiv:2610.29927#0`
5. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#0`
6. [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) · arena · results · `arena:text@2026-11-19#5`
7. [modelscope/evalscope](https://github.com/modelscope/evalscope) · github · readme · `github:modelscope/evalscope#5`
8. [WeightBench: Evaluating Language Models as Weight-Space Programmers](https://arxiv.org/abs/2611.18553) · huggingface · abstract · `arxiv:2611.18553#0`
9. [CRM-Agent-Bench: Benchmarking Tool-Using Agents in Stateful Enterprise Environments](https://arxiv.org/abs/2610.32004) · huggingface · abstract · `arxiv:2610.32004#0`
10. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#4`
11. [From Small to Large: Assessing Medical Reasoning, Benchmark Contamination, and Model Size in Language Models](https://arxiv.org/abs/2611.00460) · semantic_scholar · results · `arxiv:2611.00460#17`
12. [huggingface/lighteval](https://github.com/huggingface/lighteval) · github · abstract · `github:huggingface/lighteval#0`
13. [modelscope/evalscope](https://github.com/modelscope/evalscope) · github · abstract · `github:modelscope/evalscope#0`
14. [vectara/hallucination-leaderboard](https://github.com/vectara/hallucination-leaderboard) · github · abstract · `github:vectara/hallucination-leaderboard#0`
15. [ai-boost/awesome-harness-engineering](https://github.com/ai-boost/awesome-harness-engineering) · github · abstract · `github:ai-boost/awesome-harness-engineering#0`
