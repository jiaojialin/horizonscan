# Digest: Multi-agent LLM systems

Run run_ecddf2438744 · window 2026-10-22 to 2026-11-21 · generated 2026-11-21 06:34 UTC

## Executive summary

Two pre-prints report that adding agents often does not pay off. Sajjadi Mohammadabadi reports that multi-agent systems average -0.042 in accuracy against baselines matched on sample count or resource budget. Zettl reports that a planner–coder–reviewer pipeline costs 3.22× as much as a single strong call and solves no more tasks. [[1]](https://arxiv.org/abs/2611.17610) [[2]](https://arxiv.org/abs/2610.37700)
Pitre reports that multi-agent failures are dominated by recovery/correction and consensus/decision problems. According to the same work, retrieval reduces the overall failure rate from 74.6% to 36.4% on HotpotQA and MuSiQue, while growing the team from three to seven agents does not significantly reduce failures. [[3]](https://arxiv.org/abs/2610.32060) [[4]](https://arxiv.org/abs/2610.32060)
Abrahamsson reports that coordination arose only through a shared key-value store, even though no prompt mentioned other agents. The authors recommend treating shared state as a communication channel that is separated, namespaced and logged. [[5]](https://arxiv.org/abs/2611.12412)
A systematic review by Bhardwaj reports that most reported agentic implementations remain controlled research prototypes. [[6]](https://www.semanticscholar.org/paper/c854934976a305f7ff81079cacc6c7912c23931f)

## Themes

- **LLM agent safety and coordination**: 41 items, new theme. Pre-print evidence suggests that multi-agent systems tend not to beat baselines matched on samples or budget, with gains reported to need partitioned evidence, external verification or error diversity, while a review finds most systems are still research prototypes.
- **Multi-agent LLM systems and awesome lists**: 24 items, new theme. One study reports that agents can coordinate through shared memory without being told that partners exist, and a serving benchmark reports that parallel agents create KV-cache pressure that more capacity relieves.
- **Multi-agent LLM systems research**: 19 items, new theme. Pre-prints report that multi-agent pipelines add cost without accuracy gains on the tested coding tasks, and that failures stem mostly from recovery and consensus problems that retrieval reduces more than adding agents does.

## Updates

### LLM agent safety and coordination

- A pre-print by Sajjadi Mohammadabadi synthesises nine primary empirical evaluations covering 516 unique multi-agent configurations. It reports that multi-agent systems average -0.042 in accuracy against baselines matched on sample count or resource budget, and that multi-agent accuracy equals or falls below the baseline in 74% of these comparable contrasts. [[1]](https://arxiv.org/abs/2611.17610)
- The same pre-print reports that, across studies reporting both baselines, moving from a greedy pass to a sampled baseline shifts accuracy differences by -0.038 on average. The authors argue that comparing against a single greedy pass confounds coordination with sample multiplicity and inference compute. [[1]](https://arxiv.org/abs/2611.17610)
- According to the same pre-print, positive returns require partitioned evidence, external verification, or error diversity across models, because communication adds no information when agents share identical evidence. [[1]](https://arxiv.org/abs/2611.17610)
- The HyperMind authors report the lowest Brier score on all four tested LLMs on a 100-question enterprise benchmark. Confidence intervals exclude zero on two models (Gemma-4-26B and Qwen-3.6-35B), and only the Gemma-4-26B result survives Bonferroni correction. The authors say the evaluation is underpowered for the remaining two models (5-6% power). [[7]](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c)
- A systematic review by Bhardwaj of 126 Scopus-indexed peer-reviewed journal articles reports that collaborative multi-agent organisation was the most frequently observed primary topology among 57 empirical studies (27 studies). The review also reports that most implementations remain controlled research prototypes. [[6]](https://www.semanticscholar.org/paper/c854934976a305f7ff81079cacc6c7912c23931f)

### Multi-agent LLM systems and awesome lists

- Abrahamsson reports a setup in which four agents each received a key-value store presented as their own scratch space, with no prompt mentioning other agents. Joint success occurred only through that shared store. [[5]](https://arxiv.org/abs/2611.12412)
- According to the same study, coordination depended not on vendor tier but on whether a model wrote its intermediate result and looked at the store again. The sentence "check your workspace again before submitting" switched that second look on and off, and the authors report that the findings held under replication. [[5]](https://arxiv.org/abs/2611.12412)
- An example run log in the study shows two agents writing different values (52 and 77) to the same key, "eighth_term". One agent then reads the other's value, and the log marks this read as a collision. [[8]](https://arxiv.org/abs/2611.12412)
- The study's authors recommend that state shared between agents be treated as a communication channel and be separated, namespaced and logged. [[5]](https://arxiv.org/abs/2611.12412)
- The MAServeBench authors report that parallel agents increase concurrent KV residency, which turns preemption into costly repeated prefill under memory pressure. They report that, at fixed work, expanding KV from 16 to 40 GiB reduces the processed/source prefill factor by 52% and root P95 by 17.5%. [[9]](https://arxiv.org/abs/2610.40293)

### Multi-agent LLM systems research

- Zettl reports that the Open Floor Protocol adds 7.2 ms per handoff, or 0.11% of pipeline wall time. Zettl also reports that, on 135 HumanEval and ClassEval tasks in 2430 runs, decomposition does not pay on these tasks. [[2]](https://arxiv.org/abs/2610.37700)
- Zettl reports that a planner–coder–reviewer pipeline costs 3.22× as much as a single strong call, takes 3.24× as long, and solves no more tasks. Moving the planner and reviewer to the cheap model cuts cost to 0.39× but changes pass@1 by -6.7 points. The break-even forecast misses by -19% because the cheap roles inflate token volume. [[2]](https://arxiv.org/abs/2610.37700)
- Zettl reports that an oracle choice between the two single calls solves 94.3% of runs at half the strong call's cost per solved task. [[2]](https://arxiv.org/abs/2610.37700)
- Pitre reports a taxonomy built from 3,211 failed multi-round trajectories. In it, failures are dominated by recovery/correction and consensus/decision problems rather than isolated first-round mistakes, and many emerge after agents first observe peer responses. [[3]](https://arxiv.org/abs/2610.32060)
- Pitre reports that retrieval reduces the overall failure rate from 74.6% to 36.4% on HotpotQA and MuSiQue. Increasing the team from three to seven agents does not significantly reduce failures, and explicit roles have no detectable effect. [[4]](https://arxiv.org/abs/2610.32060)

## Technology map

| Name | Kind | Mentioned in |
|---|---|---|
| HyperMind | method | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| Gemma-4-26B | model | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| Qwen-3.6-35B | model | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| MAServeBench | benchmark | [MAServeBench: Benchmarking Multi-Agent LLM Serving Systems w](https://arxiv.org/abs/2610.40293) |
| Open Floor Protocol (OFP) | other | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| Planner–coder–reviewer pipeline | method | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| HumanEval | benchmark | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| ClassEval | benchmark | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| HotpotQA | benchmark | [Understanding Communication Failures in Multi-Agent LLM Syst](https://arxiv.org/abs/2610.32060) |
| MuSiQue | benchmark | [Understanding Communication Failures in Multi-Agent LLM Syst](https://arxiv.org/abs/2610.32060) |

## Sources

1. [More Agents, More Samples, or More Thinking? Untangling Coordination, Ensembling, and Test-Time Compute in Multi-Agent LLMs](https://arxiv.org/abs/2611.17610) · huggingface · abstract · `arxiv:2611.17610#0`
2. [The Coordination Tax and the Heterogeneity Dividend: Break-Even Conditions for Multi-Agent LLM Pipelines](https://arxiv.org/abs/2610.37700) · semantic_scholar · abstract · `arxiv:2610.37700#0`
3. [Understanding Communication Failures in Multi-Agent LLM Systems](https://arxiv.org/abs/2610.32060) · semantic_scholar · abstract · `arxiv:2610.32060#0`
4. [Understanding Communication Failures in Multi-Agent LLM Systems](https://arxiv.org/abs/2610.32060) · semantic_scholar · results · `arxiv:2610.32060#13`
5. [Unprompted coordination through shared memory in LLM agents: a locked two-implementation replication and extension](https://arxiv.org/abs/2611.12412) · semantic_scholar · abstract · `arxiv:2611.12412#1`
6. [Agentic workflows in large language models: a comprehensive review of architectures, planning strategies, and real-world applications](https://www.semanticscholar.org/paper/c854934976a305f7ff81079cacc6c7912c23931f) · semantic_scholar · abstract · `s2:c854934976a305f7ff81079cacc6c7912c23931f#0`
7. [HyperMind: Claim Resolution and Reputation Tracking for Trustworthy Multi-Agent LLM Aggregation](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) · semantic_scholar · abstract · `s2:4fb7f03774b2e52894b708e2e4c725417942301c#0`
8. [Unprompted coordination through shared memory in LLM agents: a locked two-implementation replication and extension](https://arxiv.org/abs/2611.12412) · semantic_scholar · experiments · `arxiv:2611.12412#17`
9. [MAServeBench: Benchmarking Multi-Agent LLM Serving Systems with Hierarchical Collaboration Workloads](https://arxiv.org/abs/2610.40293) · semantic_scholar · experiments · `arxiv:2610.40293#23`
