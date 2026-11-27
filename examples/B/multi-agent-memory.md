# Digest: Multi-agent LLM systems

Run run_7b6b8b7ad658 · window 2026-10-22 to 2026-11-21 · generated 2026-11-21 06:13 UTC

## Executive summary

Several pre-prints question whether multi-agent LLM setups pay off. A synthesis of 516 configurations reports that multi-agent systems average -0.042 in accuracy against sample- or budget-matched baselines. A pipeline cost study reports that a planner–coder–reviewer pipeline costs 3.22x as much as a single strong call and solves no more tasks. [[1]](https://arxiv.org/abs/2611.17610) [[2]](https://arxiv.org/abs/2610.37700)
A failure-taxonomy study reports that multi-agent failures are dominated by recovery/correction and consensus/decision problems. It also reports that retrieval reduces the overall failure rate from 74.6% to 36.4% on HotpotQA and MuSiQue. [[3]](https://arxiv.org/abs/2610.32060) [[4]](https://arxiv.org/abs/2610.32060)
On the systems side, authors report gains from memory and scheduling infrastructure. ToolSched claims a 148.4% resource-utilization improvement on Terminal Bench. MAServeBench reports that expanding KV capacity from 16 to 40 GiB cuts the prefill factor by 52%. [[5]](https://arxiv.org/abs/2611.05269) [[6]](https://arxiv.org/abs/2610.40293)
A replication study reports that LLM agents can coordinate unprompted through a shared key-value store, and recommends that shared state be separated, namespaced and logged. [[7]](https://arxiv.org/abs/2611.12412)

## Themes

- **LLM agent coordination, memory, and oversight**: 41 items, new theme. Pre-prints on agent coordination, memory and oversight cover a skeptical meta-analysis of multi-agent gains, new memory, scheduling and reputation mechanisms, and a systematic review of agentic workflows.
- **Multi-agent LLM systems and tooling**: 24 items, new theme. Pre-prints on multi-agent tooling examine emergent coordination through shared memory and the KV-cache pressure that parallel agents place on serving systems.
- **Multi-agent LLM systems research**: 19 items, new theme. Pre-prints on multi-agent research quantify the cost of coordination pipelines and catalogue how agent communication fails.

## Updates

### LLM agent coordination, memory, and oversight

- A synthesis of nine primary empirical evaluations (516 unique multi-agent configurations) reports these findings: against sample-count or budget-matched baselines, multi-agent systems average -0.042 in accuracy, and they equal or fall below the baseline in 74% of comparable contrasts. The authors argue that positive returns require partitioned evidence, external verification, or error diversity across models. [[1]](https://arxiv.org/abs/2611.17610)
- The S-VEAM authors present a shared spectral memory controller that issues no generative-LLM call at memory-management time. They report it is top-ranked on answer containment and evidence-backed answer containment on every LoCoMo cell and on LongMemEval-S native. [[8]](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5)
- ToolSched, a Shell MCP Server that schedules commands from multiple agents on shared local hosts, is reported to improve resource utilization by 148.4% and end-to-end command throughput by 29.4% on Terminal Bench, compared with unscheduled execution. [[5]](https://arxiv.org/abs/2611.05269)
- HyperMind combines a claim-resolution FSM, a Beta reputation system and DiversityGuard. On a 100-question enterprise benchmark it is reported to achieve the lowest Brier score on all four tested LLMs. Confidence intervals exclude zero for only two models, and the authors note the evaluation is underpowered for the other two. [[9]](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c)
- A PRISMA 2020 systematic review of 126 articles reports that collaborative multi-agent organization was the most frequent primary topology (27 studies, 47.4% of the empirical subset). It also reports that most implementations remain controlled research prototypes. [[10]](https://www.semanticscholar.org/paper/c854934976a305f7ff81079cacc6c7912c23931f)

### Multi-agent LLM systems and tooling

- In a locked two-implementation replication, four agents were each given a key-value store presented as their own scratch space. The authors report that joint success occurred only through the shared store, and that the sentence "check your workspace again before submitting" switched coordination on and off. The findings held under replication. [[7]](https://arxiv.org/abs/2611.12412)
- The same study's trace shows two agents writing the same key ("eighth_term"), producing a cross-agent read flagged as a collision. The authors recommend that state shared between agents be separated, namespaced and logged. [[11]](https://arxiv.org/abs/2611.12412) [[7]](https://arxiv.org/abs/2611.12412)
- MAServeBench reports that on Qwen3-8B/910C, 1,372 preemptions amplify processed prefill to 1.76–1.84x source input under parallel agent workloads. At fixed work, expanding KV from 16 to 40 GiB reduces the prefill factor by 52% and root P95 by 17.5%. [[6]](https://arxiv.org/abs/2610.40293)

### Multi-agent LLM systems research

- A coordination-tax study using the Open Floor Protocol reports that the protocol adds 7.2 ms per handoff (0.11% of pipeline wall time). Over 2430 runs, a planner–coder–reviewer pipeline costs 3.22x as much as a single strong call, takes 3.24x as long, and solves no more tasks. [[2]](https://arxiv.org/abs/2610.37700)
- The same authors report two further results. Moving the planner and reviewer to the cheap model cuts pipeline cost to 0.39x but changes pass@1 by -6.7 points. An oracle choice between the two single calls solves 94.3% of runs at half the strong call's cost per solved task. [[2]](https://arxiv.org/abs/2610.37700)
- In that study's single-call conditions, Claude Opus 5.5 reportedly produced about 115 output tokens per second of wall time and Haiku 5.5 about 244. [[12]](https://arxiv.org/abs/2610.37700)
- A taxonomy built from 3,211 failed multi-round trajectories reports that failures are dominated by recovery/correction and consensus/decision problems, with many emerging after agents first observe peer responses. [[3]](https://arxiv.org/abs/2610.32060)
- The same authors report that retrieval reduces the overall failure rate from 74.6% to 36.4% on HotpotQA and MuSiQue. Increasing the team from three to seven agents does not significantly reduce failures, and hierarchy reduces oscillation but not overall failures. [[4]](https://arxiv.org/abs/2610.32060)

## Technology map

| Name | Kind | Mentioned in |
|---|---|---|
| S-VEAM | method | [S-VEAM: A Shared Spectral Memory for Cross-Session Retrieval](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5) |
| Cross-Session Stress Test Protocol (CSSTP) | benchmark | [S-VEAM: A Shared Spectral Memory for Cross-Session Retrieval](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5) |
| LoCoMo | benchmark | [S-VEAM: A Shared Spectral Memory for Cross-Session Retrieval](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5) |
| LongMemEval-S | benchmark | [S-VEAM: A Shared Spectral Memory for Cross-Session Retrieval](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5) |
| MuSiQue | benchmark | [Understanding Communication Failures in Multi-Agent LLM Syst](https://arxiv.org/abs/2610.32060), [S-VEAM: A Shared Spectral Memory for Cross-Session Retrieval](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5) |
| HotpotQA | benchmark | [Understanding Communication Failures in Multi-Agent LLM Syst](https://arxiv.org/abs/2610.32060) |
| ToolSched | tool | [ToolSched: Resource-Efficient Tool Scheduling for Shared-Hos](https://arxiv.org/abs/2611.05269) |
| Terminal Bench | benchmark | [ToolSched: Resource-Efficient Tool Scheduling for Shared-Hos](https://arxiv.org/abs/2611.05269) |
| HyperMind | method | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| DiversityGuard | method | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| Gemma-4-26B | model | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| Qwen-3.6-35B | model | [HyperMind: Claim Resolution and Reputation Tracking for Trus](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) |
| PRISMA 2020 | method | [Agentic workflows in large language models: a comprehensive ](https://www.semanticscholar.org/paper/c854934976a305f7ff81079cacc6c7912c23931f) |
| MAServeBench | benchmark | [MAServeBench: Benchmarking Multi-Agent LLM Serving Systems w](https://arxiv.org/abs/2610.40293) |
| Qwen3-8B | model | [MAServeBench: Benchmarking Multi-Agent LLM Serving Systems w](https://arxiv.org/abs/2610.40293) |
| Open Floor Protocol (OFP) | other | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| A2A | other | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| HumanEval | benchmark | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| ClassEval | benchmark | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| Claude Opus 5.5 | model | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| Haiku 5.5 | model | [The Coordination Tax and the Heterogeneity Dividend: Break-E](https://arxiv.org/abs/2610.37700) |
| Qwen-14B | model | [Understanding Communication Failures in Multi-Agent LLM Syst](https://arxiv.org/abs/2610.32060) |

## Sources

1. [More Agents, More Samples, or More Thinking? Untangling Coordination, Ensembling, and Test-Time Compute in Multi-Agent LLMs](https://arxiv.org/abs/2611.17610) · huggingface · abstract · `arxiv:2611.17610#0`
2. [The Coordination Tax and the Heterogeneity Dividend: Break-Even Conditions for Multi-Agent LLM Pipelines](https://arxiv.org/abs/2610.37700) · semantic_scholar · abstract · `arxiv:2610.37700#0`
3. [Understanding Communication Failures in Multi-Agent LLM Systems](https://arxiv.org/abs/2610.32060) · semantic_scholar · abstract · `arxiv:2610.32060#0`
4. [Understanding Communication Failures in Multi-Agent LLM Systems](https://arxiv.org/abs/2610.32060) · semantic_scholar · results · `arxiv:2610.32060#13`
5. [ToolSched: Resource-Efficient Tool Scheduling for Shared-Host LLM Agents](https://arxiv.org/abs/2611.05269) · semantic_scholar · abstract · `arxiv:2611.05269#0`
6. [MAServeBench: Benchmarking Multi-Agent LLM Serving Systems with Hierarchical Collaboration Workloads](https://arxiv.org/abs/2610.40293) · semantic_scholar · experiments · `arxiv:2610.40293#23`
7. [Unprompted coordination through shared memory in LLM agents: a locked two-implementation replication and extension](https://arxiv.org/abs/2611.12412) · semantic_scholar · abstract · `arxiv:2611.12412#1`
8. [S-VEAM: A Shared Spectral Memory for Cross-Session Retrieval in Long-Horizon LLM Agents](https://www.semanticscholar.org/paper/246d589ef9dd0393058c00344cdd9c079b34fff5) · semantic_scholar · abstract · `s2:246d589ef9dd0393058c00344cdd9c079b34fff5#0`
9. [HyperMind: Claim Resolution and Reputation Tracking for Trustworthy Multi-Agent LLM Aggregation](https://www.semanticscholar.org/paper/4fb7f03774b2e52894b708e2e4c725417942301c) · semantic_scholar · abstract · `s2:4fb7f03774b2e52894b708e2e4c725417942301c#0`
10. [Agentic workflows in large language models: a comprehensive review of architectures, planning strategies, and real-world applications](https://www.semanticscholar.org/paper/c854934976a305f7ff81079cacc6c7912c23931f) · semantic_scholar · abstract · `s2:c854934976a305f7ff81079cacc6c7912c23931f#0`
11. [Unprompted coordination through shared memory in LLM agents: a locked two-implementation replication and extension](https://arxiv.org/abs/2611.12412) · semantic_scholar · experiments · `arxiv:2611.12412#17`
12. [The Coordination Tax and the Heterogeneity Dividend: Break-Even Conditions for Multi-Agent LLM Pipelines](https://arxiv.org/abs/2610.37700) · semantic_scholar · results · `arxiv:2610.37700#23`
