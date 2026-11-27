# Digest: New foundation models

Run run_cfc587e8d80f · window 2026-10-22 to 2026-11-21 · generated 2026-11-21 06:20 UTC

## Executive summary

New pre-prints report both capability and efficiency gains. The DiffuSpace Technical Team reports that Clover-35B-A3B-Preview scores 73.6 on SWE-bench Verified. The HyPLM technical report says HyPLM-Flash embeds about 130,000 residues per second on a single NVIDIA H20 GPU. [[1]](https://arxiv.org/abs/2611.24636) [[2]](https://arxiv.org/abs/2611.12000)
Three other technical reports claim strong benchmark results: a fully open agent foundation model (Axion 1.0), a medical guardrail (LingSante MedGuard) and a 0.8B OCR model (OvisOCR3). These are findings reported by the authors, not settled results. [[3]](https://arxiv.org/abs/2611.03233) [[4]](https://arxiv.org/abs/2611.25509) [[5]](https://arxiv.org/abs/2610.33066)
On LMArena's Arena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in categories including 'coding' and 'expert'. On the Arena vision leaderboard of the same date, Claude models now lead 'chinese', 'english' and 'humor'. [[6]](https://lmarena.ai/leaderboard/text) [[7]](https://lmarena.ai/leaderboard/vision)

## Themes

- **AI model research papers and reports**: 52 items, new theme. New technical reports and pre-prints make author-reported capability, efficiency and openness claims for agentic, medical-safety, OCR and protein language models.
- **AI model leaderboards and technical reports**: 42 items, new theme. The LMArena text and vision leaderboards published 2026-11-19 show new category leaders and rank movements, and the Artificial Analysis index dated 2026-11-21 lists Intelligence Index, price and speed figures for several models.

## Updates

### AI model research papers and reports

- The DiffuSpace Technical Team reports that Clover-35B-A3B-Preview leads the seven evaluated agent metrics, including 73.6 on SWE-bench Verified and 51.7 on Terminal-Bench 2.1. Clover is a mixture-of-experts diffusion language model with 35 billion total and 3 billion activated parameters. The pre-print also reports a generation speed of 680 tokens/s on internal agent workloads, using one NVIDIA GB300 GPU at BF16 precision and batch size one. For a decision-model variant, it reports that joint prediction on an internal set of 500 groups raises question accuracy from 90.37% to 93.88%. [[1]](https://arxiv.org/abs/2611.24636)
- The Axion 1.0 authors claim their fully open agent foundation model is competitive with leading commercial models on several agentic benchmarks. It is trained with two lightweight SFT stages followed by reinforcement learning. The authors say they release the complete recipe, including data construction, prompts and training code. [[3]](https://arxiv.org/abs/2611.03233)
- The Ling Team's LingSante MedGuard pre-print reports mean benchmark F1 scores of 82.3%, 82.4% and 87.4% at 4B, 9B and 27B on its LingSante MedGuardBench benchmark, which has 11 risk-detection subsets. It also reports 73.9% mean accuracy for the 4B model across MedHallu and MedHALT-NOTA under retrieval-enabled evaluation. [[4]](https://arxiv.org/abs/2611.25509)
- According to its technical report, the 0.8B OvisOCR3 achieves an overall score of 96.74 on OmniDocBench v1.6. The report says it ranks first on OCRBench v2, scoring 65.9 on the English split and 61.3 on the Chinese split, and outperforms the baselines on OCRBench and all four KIE benchmarks. [[5]](https://arxiv.org/abs/2610.33066) *(single source: verify)*
- The HyPLM technical report says the 650-million-parameter HyPLM-Flash reaches a ProteinGym zero-shot Spearman correlation of 0.409, statistically tied with ESM-2 650M, ESM C 600M and E1-600M. The authors report it embeds about 130,000 residues per second on a single NVIDIA H20 GPU, 1.9 to 2.7 times faster than other 600M-class encoders. [[2]](https://arxiv.org/abs/2611.12000)

### AI model leaderboards and technical reports

- According to Arena text leaderboard (2026-11-19), on LMArena's Arena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in categories including 'coding', 'creative_writing', 'english', 'expert' and 'hard_prompts'. In 'coding' and 'creative_writing' it replaces Claude Opus 5.5 (High). Gemini 4 Hydrogen (High) now leads 'chinese', Gemini 4 Neon (High) leads 'french' and Gemini 4 Argon (High) leads 'german'. [[6]](https://lmarena.ai/leaderboard/text)
- According to Arena text leaderboard (2026-11-19), on LMArena's Arena text leaderboard published 2026-11-19, GPT-6.1 Sol (Max) moved from rank 54.0 to 40.0 in 'coding' and from 39.0 to 31.0 in 'expert'. GLM-5.3 (Max) moved from rank 19.0 to 16.0 in 'expert'. [[8]](https://lmarena.ai/leaderboard/text)
- According to Arena vision leaderboard (2026-11-19), on LMArena's Arena vision leaderboard published 2026-11-19, Claude Opus 5 (High) now leads 'chinese', Claude Opus 5.5 (High) leads 'english' and Claude Fable 5 (High) leads 'humor'. Claude Sonnet 5.5 (xHigh) is a new entry in 'chinese' at rank 6, and Claude Fable 5.2 (Max) is a new entry in 'diagram' at rank 16. [[7]](https://lmarena.ai/leaderboard/vision)
- According to Arena vision leaderboard (2026-11-19), on LMArena's Arena vision leaderboard published 2026-11-19, GPT-6 Astra (Max) moved from rank 36 to 33 in 'diagram', and Gemma 4 31B moved from rank 49 to 45 in the same category. [[9]](https://lmarena.ai/leaderboard/vision)
- The Artificial Analysis model index dated 2026-11-21 lists Gemini 4 Hydrogen (Low) (Google) at rank 64, with an Intelligence Index of 26.9, $3.00 per 1M tokens (blended 3:1) and 160 output tokens/s. It lists Mistral Large 4 (Medium) at rank 72 with an Intelligence Index of 23.1. [[10]](https://artificialanalysis.ai/leaderboards/models)

## Technology map

| Name | Kind | Mentioned in |
|---|---|---|
| Clover-35B-A3B-Preview | model | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Mixture-of-experts diffusion language model | method | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| SWE-bench Verified | benchmark | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Terminal-Bench 2.1 | benchmark | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| NVIDIA GB300 | product | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Axion 1.0 | model | [Axion 1.0: Open Agent Foundation Models, Simplified](https://arxiv.org/abs/2611.03233) |
| SFT followed by reinforcement learning training recipe | method | [Axion 1.0: Open Agent Foundation Models, Simplified](https://arxiv.org/abs/2611.03233) |
| LingSante MedGuard | model | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| LingSante MedGuardBench | benchmark | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| MedHallu | benchmark | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| MedHALT-NOTA | benchmark | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| OvisOCR3 | model | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| OmniDocBench v1.6 | benchmark | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| OCRBench v2 | benchmark | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| OCRBench | benchmark | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| HyPLM-Flash | model | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| ESM-2 650M | model | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| ESM C 600M | model | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| E1-600M | model | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| ProteinGym | benchmark | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| NVIDIA H20 | product | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| Arena text leaderboard (LMArena) | benchmark | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Arena vision leaderboard (LMArena) | benchmark | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Artificial Analysis Intelligence Index | benchmark | [Artificial Analysis model index (2026-11-21)](https://artificialanalysis.ai/leaderboards/models) |
| Gemini 4 Carbon (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Gemini 4 Hydrogen (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Gemini 4 Neon (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Gemini 4 Argon (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Claude Opus 5.5 (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text), [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| GPT-6.1 Sol (Max) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| GLM-5.3 (Max) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| Claude Opus 5 (High) | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Claude Fable 5 (High) | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Claude Sonnet 5.5 (xHigh) | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Claude Fable 5.2 (Max) | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| GPT-6 Astra (Max) | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Gemma 4 31B | model | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| Gemini 4 Hydrogen (Low) | model | [Artificial Analysis model index (2026-11-21)](https://artificialanalysis.ai/leaderboards/models) |
| Mistral Large 4 (Medium) | model | [Artificial Analysis model index (2026-11-21)](https://artificialanalysis.ai/leaderboards/models) |

## Sources

1. [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) · semantic_scholar · abstract · `arxiv:2611.24636#0`
2. [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) · semantic_scholar · abstract · `arxiv:2611.12000#0`
3. [Axion 1.0: Open Agent Foundation Models, Simplified](https://arxiv.org/abs/2611.03233) · huggingface · abstract · `arxiv:2611.03233#0`
4. [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) · semantic_scholar · abstract · `arxiv:2611.25509#0`
5. [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) · huggingface · abstract · `arxiv:2610.33066#0`
6. [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) · arena · results · `arena:text@2026-11-19#0`
7. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#0`
8. [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) · arena · results · `arena:text@2026-11-19#5`
9. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#4`
10. [Artificial Analysis model index (2026-11-21)](https://artificialanalysis.ai/leaderboards/models) · artificial_analysis · results · `aa:llms@2026-11-21#5`
