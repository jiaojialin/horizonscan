# Digest: New foundation models

Run run_67f360a43288 · window 2026-10-22 to 2026-11-21 · generated 2026-11-21 06:11 UTC

## Executive summary

Five new pre-print technical reports describe compact or efficient models. They cover a mixture-of-experts diffusion language model, an open agent foundation model, a medical guardrail, a 0.8B OCR model and a protein language model. The authors report strong benchmark results that are not independently confirmed. [[1]](https://arxiv.org/abs/2611.24636) [[2]](https://arxiv.org/abs/2611.03233) [[3]](https://arxiv.org/abs/2611.25509) [[4]](https://arxiv.org/abs/2610.33066) [[5]](https://arxiv.org/abs/2611.12000)
On the LMArena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in most listed categories, including coding, english, expert and hard_prompts. [[6]](https://lmarena.ai/leaderboard/text)
On the LMArena webdev leaderboard published 2026-11-20, Claude Fable 5.2 (xHigh) is now first overall. On the LMArena vision leaderboard published 2026-11-19, Claude models now lead the chinese, english and humor categories. [[7]](https://lmarena.ai/leaderboard/webdev) [[8]](https://lmarena.ai/leaderboard/vision)

## Themes

- **AI model technical reports and methods**: 52 items, new theme. New pre-print technical reports present diffusion, agent, medical-safety, OCR and protein models, each with author-reported benchmark and efficiency results.
- **AI model technical reports and leaderboards**: 42 items, new theme. LMArena leaderboards dated 2026-11-19 and 2026-11-20 show Gemini 4 Carbon (High) leading most text categories, Claude Fable 5.2 (xHigh) leading webdev, and Claude models leading several vision categories.

## Updates

### AI model technical reports and methods

- The DiffuSpace Technical Team reports that Clover-35B-A3B-Preview is a mixture-of-experts diffusion language model with 35 billion total and 3 billion activated parameters that adapts Gated Delta Networks to block diffusion. The authors claim it scores 73.6 on SWE-bench Verified and 51.7 on Terminal-Bench 2.1. They also report a generation speed of 680 tokens/s on internal agent workloads using one NVIDIA GB300 GPU at BF16 precision and batch size one. [[1]](https://arxiv.org/abs/2611.24636)
- According to its authors, Axion 1.0 is a fully open agent foundation model trained in three stages: two lightweight SFT stages followed by reinforcement learning, without dedicated mid-training, DPO or on-policy distillation. The authors claim it is competitive with leading commercial models on several agentic benchmarks and say the complete training recipe and code are released. [[2]](https://arxiv.org/abs/2611.03233)
- The Ling Team reports that LingSante MedGuard, a medical guardrail trained with SFT followed by multi-teacher on-policy distillation, achieves mean F1 scores of 82.3%, 82.4% and 87.4% at 4B, 9B and 27B scales. These scores are on the new LingSante MedGuardBench, which has 11 risk-detection subsets. The authors report that the 4B model reaches 73.9% mean accuracy across MedHallu and MedHALT-NOTA under retrieval-enabled evaluation. [[3]](https://arxiv.org/abs/2611.25509)
- The authors of OvisOCR3, a 0.8B model unifying document parsing, general OCR, KIE, figure captioning and cross-page table reconstruction, report an overall score of 96.74 on OmniDocBench v1.6. They also report a first-place ranking on OCRBench v2, with 65.9 on the English split and 61.3 on the Chinese split. [[4]](https://arxiv.org/abs/2610.33066)
- The HyPLM report claims that HyPLM-Flash, a 650-million-parameter protein language model trained on 726 billion tokens by the research agent Hyra 2.0, embeds about 130,000 residues per second on a single NVIDIA H20 GPU. The authors say this is 1.9 to 2.7 times faster than other 600M-class encoders. They report a ProteinGym zero-shot Spearman correlation of 0.409, statistically tied with ESM-2 650M, ESM C 600M and E1-600M. [[5]](https://arxiv.org/abs/2611.12000)

### AI model technical reports and leaderboards

- On the LMArena text leaderboard published 2026-11-19, Gemini 4 Carbon (High) is now first in coding, creative_writing and hard_prompts_english, replacing Claude Opus 5.5 (High). It is also first in english, exclude_ties and hard_prompts, replacing Gemini 4 Argon (High), and first in expert, replacing Claude Opus 5 (High). [[6]](https://lmarena.ai/leaderboard/text)
- On the same LMArena text leaderboard (2026-11-19), Gemini 4 Hydrogen (High) is now first in chinese and Gemini 4 Neon (High) is now first in french. Gemini 4 Argon (High) is now first in german, replacing Claude Opus 5 (Max). [[6]](https://lmarena.ai/leaderboard/text)
- The LMArena text leaderboard published 2026-11-19 shows GPT-6.1 Sol (Max) moving from rank 54.0 to rank 40.0 in coding, from 39.0 to 31.0 in expert, and from 71.0 to 54.0 in chinese. On the same leaderboard, GLM-5.3 (Max) moved from rank 19.0 to rank 16.0 in expert. [[9]](https://lmarena.ai/leaderboard/text)
- On the LMArena vision leaderboard published 2026-11-19, Claude Opus 5 (High) is now first in chinese, Claude Opus 5.5 (High) in english and Claude Fable 5 (High) in humor. Claude Sonnet 5.5 (xHigh) enters chinese at rank 6. In diagram, GPT-6 Astra (Max) moved from rank 36 to rank 33. [[8]](https://lmarena.ai/leaderboard/vision) [[10]](https://lmarena.ai/leaderboard/vision)
- On the LMArena webdev leaderboard published 2026-11-20, Claude Fable 5.2 (xHigh) is now first in overall, webdev and webdev-react, replacing Claude Opus 5.5 (Max). GPT-6.2 Astra (Max) is now first in webdev-html, replacing GPT-6.1 Sol (Max). New overall entries include Gemini 4 Carbon (High) at rank 4 and GPT-6.2 Astra (Max) at rank 5. [[7]](https://lmarena.ai/leaderboard/webdev)

## Technology map

| Name | Kind | Mentioned in |
|---|---|---|
| Clover-35B-A3B-Preview | model | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Gated Delta Networks | method | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Block diffusion | method | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| SWE-bench Verified | benchmark | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Terminal-Bench 2.1 | benchmark | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| NVIDIA GB300 | other | [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) |
| Axion 1.0 | model | [Axion 1.0: Open Agent Foundation Models, Simplified](https://arxiv.org/abs/2611.03233) |
| LingSante MedGuard | model | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| LingSante MedGuardBench | benchmark | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| MedHallu | benchmark | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| MedHALT-NOTA | benchmark | [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| Multi-teacher on-policy distillation | method | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066), [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) |
| OvisOCR3 | model | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| OmniDocBench v1.6 | benchmark | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| OCRBench v2 | benchmark | [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) |
| HyPLM-Flash | model | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| Hyra 2.0 | tool | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| ProteinGym | benchmark | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| ESM-2 650M | model | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| NVIDIA H20 | other | [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) |
| LMArena text leaderboard | benchmark | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) |
| LMArena vision leaderboard | benchmark | [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| LMArena webdev leaderboard | benchmark | [Arena webdev leaderboard (2026-11-20)](https://lmarena.ai/leaderboard/webdev) |
| Gemini 4 Carbon (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text), [Arena webdev leaderboard (2026-11-20)](https://lmarena.ai/leaderboard/webdev) |
| Claude Fable 5.2 (xHigh) | model | [Arena webdev leaderboard (2026-11-20)](https://lmarena.ai/leaderboard/webdev) |
| Claude Opus 5.5 (High) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text), [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) |
| GPT-6.1 Sol (Max) | model | [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text), [Arena webdev leaderboard (2026-11-20)](https://lmarena.ai/leaderboard/webdev) |
| GPT-6.2 Astra (Max) | model | [Arena webdev leaderboard (2026-11-20)](https://lmarena.ai/leaderboard/webdev) |

## Sources

1. [Clover-35B-A3B-Preview Technical Report](https://arxiv.org/abs/2611.24636) · semantic_scholar · abstract · `arxiv:2611.24636#0`
2. [Axion 1.0: Open Agent Foundation Models, Simplified](https://arxiv.org/abs/2611.03233) · huggingface · abstract · `arxiv:2611.03233#0`
3. [LingSante MedGuard Technical Report](https://arxiv.org/abs/2611.25509) · semantic_scholar · abstract · `arxiv:2611.25509#0`
4. [OvisOCR3 Technical Report](https://arxiv.org/abs/2610.33066) · huggingface · abstract · `arxiv:2610.33066#0`
5. [HyPLM Technical Report](https://arxiv.org/abs/2611.12000) · semantic_scholar · abstract · `arxiv:2611.12000#0`
6. [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) · arena · results · `arena:text@2026-11-19#0`
7. [Arena webdev leaderboard (2026-11-20)](https://lmarena.ai/leaderboard/webdev) · arena · results · `arena:webdev@2026-11-20#0`
8. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#0`
9. [Arena text leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/text) · arena · results · `arena:text@2026-11-19#5`
10. [Arena vision leaderboard (2026-11-19)](https://lmarena.ai/leaderboard/vision) · arena · results · `arena:vision@2026-11-19#4`
