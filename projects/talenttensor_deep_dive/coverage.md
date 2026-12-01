# TalentTensor handbook coverage

**Source**  
*TalentTensor Architecture & Training Handbook, Deep Dive v1.3*, 52 PDF pages. The inspected configuration is the handbook's 11 October 2026 snapshot. Page numbers here are the physical PDF pages, starting at the cover. The fictional résumé and its outcomes are teaching examples. The film groups repeated appendix explanations under the scenes that answer them.

## Main handbook

| PDF pages | Topics | Film scenes |
| --- | --- | --- |
| 1–2 | Reading guide, evidence status, summary and corrections | 01, 16, 24, 27, 45 |
| 3–4 | Preparation and model repositories, task interfaces, architecture inventory | 02–03, 06, 09–19 |
| 5–7 | SentencePiece BPE, alternatives, ID contract, byte fallback, governance, quality and vocabulary alignment | 04–06, 36 |
| 7–10 | Presets, exact weight allocation, tied embedding, activation size, vocabulary and width choices | 07–08, 16 |
| 10–14 | Hidden stream, sandwich norm, fused QKV, attention output, GeGLU, inference and training traces, source map | 09–19, 22–23, 45 |
| 14–16 | Causal sliding window and global attention, GQA/MHA/MQA, rotary bases, kernel implementation, KV calculation, context and thinking | 09, 12–14, 17, 19–21, 33 |
| 16–17 | Operations versus throughput, token ratios, Stage 1 estimate, context-sensitive work | 28–29 |
| 17–19 | BF16 memory, activations, uneven replicas, Windows versus Ubuntu, RCCL/Gloo, matched benchmark | 30–32 |
| 19–21 | CE and variants, z-loss, ranking alternatives, masks, calibration and two evaluation axes | 18, 22, 26–27, 38–40 |
| 21–23 | Random initialization, update, reduction, optimizers, learning rate, the step budget, restart | 22–24, 31, 43 |
| 23–25 | Four-stage curriculum, optional bridge, data ratios, prompt formats, language replay, reasoned supervision | 06, 19, 24–27, 41 |
| 25–28 | Thirteen performance topics, current capabilities versus experiments and acceptance criteria | 13, 21, 23, 30–35 |
| 28–29 | Teacher roles, soft verdicts, generated answers, aligned KL, student FT and KD, offline automation | 36–37, 39 |
| 29–30 | Trusted full checkpoint, weights-only release, HF, GGUF, LoRA, parity and fine-tuning | 43–44 |
| 30–32 | Design decisions, disabled switches, objectives versus engineering, experiment priorities and glossary | 09–35, 37–45 |
| 32–33 | First-run setup, provenance and limits of smoke tests and estimates | 01, 03, 40, 45 |
| 33–42 | Appendix A, technical questions and worked answers | See question index below |
| 43–52 | Appendix B, historical discussion | See historical index below |

## Appendix A question index

| Question | Topic | Film scenes |
| --- | --- | --- |
| 01 | End-to-end product and inference paths | 01–03, 18–19, 46 |
| 02 | Scratch training versus Qwen fine-tuning | 02, 24–25, 37, 40–41 |
| 03 | Choice of model size and its comparison presets | 16, 41 |
| 04 | Dense versus MoE, encoder or decoder | 02, 09, 15, 35 |
| 05 | Exact parameter arithmetic | 07–08, 11, 15–16 |
| 06 | Scaled dot-product attention | 11–12 |
| 07 | GQA versus MHA and MQA | 13 |
| 08 | Hybrid window/global schedule | 09, 12, 17, 28 |
| 09 | KV cache and memory arithmetic | 20–21 |
| 10 | Context versus reasoning budget | 17, 19–21, 27 |
| 11 | RoPE and the two bases | 14 |
| 12 | RMSNorm, QK-Norm and GeGLU | 10, 15 |
| 13 | Custom 32K tokenizer | 04–06 |
| 14 | Cross-entropy and additional objectives | 22, 26–27 |
| 15 | One-pass relevance scoring | 08, 18 |
| 16 | Muon and AdamW | 23, 34 |
| 17 | Four stages and task curriculum | 24–27 |
| 18 | 4K before 64K and effective context | 24, 28, 41 |
| 19 | Knowledge distillation | 36–37 |
| 20 | Thinking supervision, budgets and RL options | 21, 27 |
| 21 | Candidate and query-family leakage | 03, 37–39 |
| 22 | Noisy judge labels and soft targets | 26, 36, 39 |
| 23 | Synthetic coverage and provenance | 38–39 |
| 24 | Baseline metrics and fair comparison | 38, 40–41 |
| 25 | Fairness, robustness and human review | 01, 39, 42, 44 |
| 26 | Asymmetric AMD data parallelism | 31–32, 34–35 |
| 27 | GFLOP units and Stage 1 cost | 28–29 |
| 28 | OOM, stability and recoverability | 23, 30–34, 43 |
| 29 | Large-scale deployment | 18, 40, 44 |
| 30 | Architecture risks and tests | 40–42 |
| 31 | Block execution and selective row lookups | 07–09, 18 |
| 32 | Inference versus eager-training allocations | 20, 30 |
| 33 | Think tokens inside the same context | 19–21 |
| 34 | Scaling heuristic versus SFT | 29 |
| 35 | Attention kernel comparisons | 33–34 |
| 36 | Internal optimizer, RNG and position state | 43 |
| 37 | Reproducibility across hardware | 32–34, 43 |
| 38 | BF16 SafeTensors release master | 43–44 |
| 39 | Quantization and borderline scores | 44 |
| 40 | Deferring MoE, TP, PP and sequence parallelism | 09, 15, 35 |
| 41 | Optional 16K bridge | 24 |
| 42 | Shared prefill and cache across modes | 19–20 |
| 43 | Existing 0.8B FT and KD job definitions | 37, 40 |
| 44 | Pickle files versus SafeTensors | 43 |
| 45 | Drift across prompt builders and packers | 03, 05–06, 45 |
| 46 | Two independent generalization axes | 38, 40 |
| 47 | Gated attention, value residual and global NoPE | 17, 41 |
| 48 | Smoke checks versus trained models | 40, 45 |
| 49 | Missing runtime dependencies | 45 |
| 50 | Configured leaderboard jobs versus results | 37, 40, 45 |
| 51 | Fixed parameter count at initialization | 16, 23 |
| 52 | Next-token target shift | 22–23 |
| 53 | Ubuntu and native Windows dual-GPU paths | 31–32 |
| 54 | Single-GPU OS variability | 32 |
| 55 | Tokenizer mechanics, checks and rationale | 04–06 |
| 56 | Embedding dimensions, tying and memory | 07–08 |
| 57 | Exact end-to-end architecture and tensor shapes | 07–19 |

## Appendix B historical index

| Original discussion topic | Film scenes |
| --- | --- |
| 1. GFLOPs and training computation | 28–29 |
| 2. KV memory calculation and think budget | 20–21 |
| 3. Why KV caching helps decode | 19–21 |
| 4. CE, z-loss, ranking and other objectives | 22, 26–27 |
| 5. Curriculum, step limits and context choices | 23–24, 29–32 |
| 6. Example inputs, data mix, reasoning and RL policy | 06, 19, 24–27, 39 |
| 7. Attention and competing designs | 09–15, 17, 41 |
| 8. Number and allocation of active parameters | 07–09, 16, 18 |
| 9. Dense versus MoE | 09, 15, 35 |
| 10. Research roadmap, outstanding measurements and deployment | 31–35, 38–45 |

## Reading the technical scenes

- **Vocabulary contract, scenes 04–08.** Preserve the SentencePiece `.model` and verify special IDs and masks. The task markers are `<|task_extract|>`, `<|task_relevance|>`, `<|task_classify|>`, `<|resume|>`, `<|query|>`, `<|candidate|>`, `<|answer|>`, `<|relevant|>`, `<|not_relevant|>`, `<|think|>`, `<|/think|>` and `<|sep|>`. BOS, EOS and PAD are vocabulary controls as well. The source identifies SentencePiece export compatibility with the llama.cpp route as one rationale. Golden cases should compare exact IDs, truncation, masks and answers between data preparation and serving.
- **One block, scenes 10–16.** With E shaped 32,000 × 1,024, embedding gathers yield B × T × 1,024. Shared output is hidden times E transposed. The fused QKV matrix is 1,024 × 1,536 in input-by-output notation. Attention is softmax of scaled QK transposed plus the mask, multiplied by V. Each MLP is 1,024 × 5,120 for the fused gate/up matrix and 2,560 × 1,024 for the down matrix. Exact count is 32,768,000 + 30 × (2,621,440 + 7,864,320 + 4,352) + 1,024 = **347,472,384**. The handbook's 28-layer all-global preset and its 30-layer matched arithmetic comparison describe two different controls.
- **One cache, scenes 19–21.** At BF16, KV bytes = 2 × 2 × 128 × 2 × [5T + 25 min(T, 1024)]. At T = 65,536, this is 345 MiB for one sequence. Fast relevance does not need a persistent generation cache. Standard parallel pretraining does not use that inference cache either. The KV ratio and estimate of attention work use different calculations.
- **One update, scenes 22–27.** The historical transcript prints CE as minus a probability. The working objective is minus the natural logarithm of the expected token probability. The older 3B compute calculation is 7.95 exaFLOPs at 2.65 GFLOP/token. The active 12B target yields 31.8 exaFLOPs under that same estimate.
- **One proposed reward, scene 27.** Appendix B illustrates a hypothetical reward with 40% verdict correctness, 25% mandatory requirements, 20% evidence support, 10% valid structure and 5% consistency. It is a draft experiment, with no configured rollout stage. Reward checks would need to detect unsupported evidence and avoid favoring verbosity. GRPO compares rewards among responses to the same prompt, while PPO commonly uses a learned value estimate and a clipped update.
- **One memory/throughput benchmark, scenes 30–35.** The handbook lists kernel routing, activation planning, length buckets, checkpointing, masked GQA, gradient synchronization, Muon batching, precision, compilation, state offload, sequence parallelism, pipeline parallelism and tensor parallelism. Run fixed-reference parity and record whole-step useful tokens, time components, padding, memory and failure rates before attributing gains.
- **One route through the code, scene 45.** The handbook's named locations are model prompting and tokenizer first, then model configuration, model forward, layers, KV cache, inference engine, training loop and export. Stage YAML fixes the numeric defaults when older narrative differs. Compare the declared package requirements, first-run smoke outputs, actual checkpoints and held-out reports as separate evidence.

The film explains recruitment as evidence-based decision support. Its worked résumé does not identify a real person. Any reported architecture efficiency figure is a calculation from the handbook. Film encoding performance is a separate measurement.

## Additional engineering details

- **Format mismatch detection.** The preparation repository keeps a torch-free copy of the model's prompting and tokenizer logic. After changes, synchronize those modules, run the format-contract test, and repack with refreshed metadata. A recorded digest mismatch blocks training. An absent digest warns and provides no compatibility evidence.
- **Attention memory.** The documented local path uses query blocks of 1,024 and a small two-block mask. The global path uses scaled-dot-product attention, with a memory-bounded query-chunk fallback when configured. Benchmark causal and local masks and backward operations. Under BF16 an accidentally materialized 65,536 × 65,536 score matrix costs 8 GiB for each head.
- **Embedding calisthenics.** The shared table is 62.5 MiB in BF16 and 125 MiB in FP32. Try 32K versus 48K with the same underlying text and compare tokens per input, learned table size, full vocabulary projection cost and quality. A preset matrix-size change requires a compatible checkpoint and tokenizer.
- **Comparison presets.** The 12.6M smoke preset is 6 × 256 with 32 MiB KV at 64K. The 153.3M preset is 30 × 640 with 172 MiB. The default is 30 × 1,024 with 345 MiB. The 642.8M preset is 36 × 1,280 with 414 MiB. The 348.5M all-global control is 28 × 1,024 with 1,792 MiB. Cache estimates assume one BF16 sequence and the respective preset.
- **Distributed lanes.** In the long-context curriculum, the planning notes route up to 64K to the R9700 and up to 32K to the RX 9070 XT. Measured utilization, memory, correctness and collective recovery are the decision criteria. The handbook distinguishes Linux RCCL availability and WSL2 validation from native Windows Gloo. It makes no claim of a measured OS multiplier.
- **Loss extensions and data.** Focal loss appears in the historical discussion as an optional experiment for class imbalance or hard examples. The handbook also distinguishes learned relevance from the requirements checklist, and calls for full-document tests when teacher labels were created from shortened candidate text.
- **Artifact checks.** Compare FP32 two-logit differences, classification near calibrated thresholds, extracted JSON and generation stops for each inference export. Q8_0 and Q4_K_M use separate quantization formats. Evidence for one quantization does not establish the accuracy of the other.

## Scene timestamps

| Start | Scene |
| --- | --- |
| 00:01 | 01. Two lines, one missing fact |
| 00:59 | 02. One backbone, several jobs |
| 02:04 | 03. From two repositories to an answer |
| 03:06 | 04. Watch the tokenizer learn a merge |
| 04:13 | 05. Test the tokenizer before training |
| 05:24 | 06. The punctuation that drives the model |
| 06:33 | 07. Find one row, then move a vector |
| 07:29 | 08. The table does double duty |
| 08:33 | 09. What the thirty blocks contain |
| 09:34 | 10. The residual highway |
| 10:32 | 11. Split the fused projection |
| 11:36 | 12. Attention, calculated one row at a time |
| 12:35 | 13. Eight queries, two sets of keys and values |
| 13:39 | 14. Position is a turn, not another row |
| 14:41 | 15. GeGLU makes the channels interact |
| 15:41 | 16. Where all 347,472,384 numbers live |
| 16:55 | 17. A shortcut from position 2,000 to 55,000 |
| 18:12 | 18. Fast mode needs two logits |
| 19:15 | 19. Extraction, Explain, and Think |
| 20:20 | 20. How to remember a prefix cheaply |
| 21:27 | 21. The clock and the memory budget |
| 22:31 | 22. The next word is its own teacher |
| 23:31 | 23. One step in slow motion |
| 24:49 | 24. How a 4K model learns the long route |
| 26:01 | 25. What comes through the training window |
| 27:14 | 26. Teach the decision without drowning it in prose |
| 28:19 | 27. More thought is a testable choice |
| 29:21 | 28. One billion operations is an amount of work |
| 30:27 | 29. The scaling rule is a reference point |
| 31:26 | 30. Weights are only the first bill |
| 32:35 | 31. Two unequal cards, one consistent update |
| 33:46 | 32. Ubuntu, Windows and the stopwatch |
| 35:02 | 33. Faster attention needs a correctness gate |
| 36:13 | 34. Where did that step spend its time? |
| 37:31 | 35. Four tempting ways to split the work |
| 38:38 | 36. A teacher can share confidence or an answer |
| 39:41 | 37. Two student jobs, one clean comparison |
| 40:54 | 38. The model should sit two different exams |
| 42:03 | 39. A label can carry its uncertainty |
| 43:17 | 40. Give each benchmark a job |
| 44:31 | 41. Slide the evidence down a long résumé |
| 46:11 | 42. A verdict is a decision about evidence |
| 47:14 | 43. One checkpoint to resume, another to share |
| 48:27 | 44. Quantization can flip the closest call |
| 49:43 | 45. A green setup check tells you where to start |
| 50:56 | 46. Back to the hiring desk |
