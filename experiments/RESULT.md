# Does a decision cascade improve the harness?

**Hypothesis:** the harness's micro-decisions (e.g. the DivideConquer planner: "does this task split, or is it atomic?") can be made by a cheap judge, escalating to the expensive model only when confidence is low — saving cost without losing quality.

**Method:** a benchmark of 40 hand-labeled tasks, labeled BEFORE running (20 clearly atomic, 20 clearly composite; ambiguous cases are excluded to avoid measuring labeler noise). Three configurations against the real API (your-endpoint.example), temperature 0:

- **A** — glm5.3 decides everything (expensive baseline)
- **B** — glm5.3-flash decides everything (cheap)
- **C** — cascade: flash decides; if its self-reported confidence < 0.75, glm5.3 takes over

Script: `experiments/decision_benchmark.py` · raw data: `experiments/result_raw.json` (2026-12-01).

## Results

| Config | Accuracy | Tokens in | Tokens out | Expensive calls | Median latency |
|---|---|---|---|---|---|
| A (glm5.3) | 100% | 6.940 | 6.305 | 40 | 3,2 s |
| **B (flash)** | **100%** | **5.820** | **5.687** | **0** | 3,6 s |
| C (cascade) | 100% | 8.610 (+48%) | 8.971 (+42%) | 16 | 4,0 s |

## Conclusions (with numbers, not assumptions)

**1. The cascade with self-reported confidence does NOT improve: it makes things worse.** C costs +48% more tokens than B at identical accuracy. The cause is measured: flash's mean self-reported confidence on **correct** answers was **0,7515** — with the threshold at 0.75, 40% of good decisions escalated to the expensive model for nothing. A generative LLM's self-reported confidence **does not discriminate** hits from errors; thresholding on it is random escalation at extra cost.

**2. For this decision, the cheap judge alone is enough (B).** Flash got 100% right with the fewest tokens of any configuration. Measured recommendation for the DivideConquer planner: a flash-class model; glm5.3 for the work, not for deciding whether to divide.

**3. Declared limitation of the benchmark:** only obvious-label cases — that is by design, so the labels would be reliable. Consequence: the benchmark does not discriminate accuracy between configurations (all perfect); it only measures cost. The real value of a cascade could only show up in hard cases **where the cheap judge errs** — and that is where calibration matters (point 4).

**4. What this says about Jev (the refined hypothesis).** The experiment does NOT refute the decision models: it refutes **self-reported probabilities**. The one thing we could not test here is exactly what Jev provides natively: **calibrated probabilities** (RLCD, ECE ~0,03 per independent tests), which thresholding DOES discriminate on. The infrastructure (`IDecisionProvider`, `LLMDecisionProvider`, `CascadeDecisionProvider` + this benchmark) is ready: once there is a Jev/Kev key, the same experiment measures whether its cascade wins — and this time the unknown is its real calibration, not our faith.

## Integration decision

- ✅ `IDecisionProvider` + implementations: **integrated** (judgment family, tested)
- ✅ Planner-on-flash recommendation: **adopted** (the numbers back it)
- ❌ Cascade with self-reported confidence: **NOT integrated** into the harness — the numbers show it costs without winning; kept documented as a negative result
- ⏳ Cascade with calibrated judges (Jev/Kev): **open hypothesis** — requires a provider key; the measurement bench is ready


---

# Benchmark-2: SUBTLE cases (answer to the reviewer's critique)

The critique was valid: benchmark-1 had a ceiling effect (flash 100% ⇒ the cascade could not win by design). Benchmark-2 fixes that: 30 cases built by structure (truth by construction) where the surface form misleads — verbose atomics that look composite, one-word composites ("internationalize the application"), and buried counting. Near-miss pairs.

## Results (same API, same question, threshold 0.75)

| Config | Accuracy | Tokens in | Note |
|---|---|---|---|
| glm5.3 alone | **77%** | 5.364 | **worse than flash** |
| flash alone | **80%** | ~4.500 | 6 errors |
| **Cascade** | **90%** | 6.829 (expensive: 2.305) | **recovers half of flash's errors** |

**Measured calibration of flash:** mean confidence **0,600 on its 6 errors** vs **0,773 on its 24 hits** — its self-reported confidence DOES discriminate on the difficult margin (benchmark-1 could not show this: there were no errors). With threshold 0.75, most errors escalate and half get corrected.

## Revised conclusion (with numbers)

**1. The cascade is the MOST accurate configuration in both benchmarks** (100% on easy, 90% on subtle — never below any single judge). The unexpected finding: on the subtle cases, glm5.3 alone (77%) is WORSE than flash (80%) — they make **different errors**, and escalation works as a second opinion that corrects both. The cascade exploits error diversity, not just economics.

**2. The cascade's extra cost only appears on low-confidence decisions** (13/30 on subtle, 16/40 on easy at threshold 0.75 — tunable). In $, the cascade mostly uses flash (cheap): only 2.305 of 6.829 tokens are from the expensive model.

**3. Declared limits:** n=30, one run, one decision type, labels by construction (not opinion) but my own design. The 0.75 threshold is not optimized (future: precision/cost curve per threshold).

## Final integration decision

- ✅ **Cascade adopted for planner decisions** where tasks may be subtle: it is the most accurate measured, with cost bounded to the doubtful cases
- ✅ **Flash-only as a budget option** for domains of trivial decisions (benchmark-1: same accuracy, fewer tokens)
- ✅ `CascadeDecisionProvider` with `escalations`/`total_calls` as ready telemetry
- ⏳ Jev/Kev with calibrated probabilities: the unknown remains their REAL calibration vs the self-reported one measured here (0,600/0,773 discriminates, but imperfectly); bench ready for when there is a key
