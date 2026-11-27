# EVALOS: Phase 1E Adaptive Memory & Threshold Investigation Report

**Date:** November 2026  
**Auditor / Engineer:** Principal AI Infrastructure Engineer & LLM Reliability Researcher  
**Task:** Phase 1E — Adaptive Memory & Threshold Correction  

---

## 1. Executive Summary

In Phase 1E, we conducted an empirical and mathematical audit of the adaptive threshold and reliability memory subsystems implemented in `src/evalos/memory/adaptive_thresholds.py` and `src/evalos/memory/memory.py`.

Our investigation **definitively confirmed** the existence of the critical defect identified in the architectural assessment:
**The positive feedback failure loop / runaway threshold escalation defect.**

Whenever an LLM fails an evaluation criterion, the adaptive memory algorithm previously penalized the model by **increasing** the threshold for that criterion. Under repeated failures, this caused the threshold to escalate toward the hard ceiling (`0.98`), virtually guaranteeing that all future responses would fail and locking the system into a perpetual failure-and-repair cycle.

---

## 2. Root Cause & Mathematical Defect Reproduction

### 2.1 The Broken Recommendation Formula
In `src/evalos/memory/adaptive_thresholds.py` (lines 29–35):
```python
def recommend_threshold(*, base_threshold: float, avg_score: float, failure_rate: float) -> float:
    # Tighten thresholds when failures persist or quality drifts low.
    penalty = max(0.0, 0.85 - avg_score) * 0.05
    risk_adjust = failure_rate * 0.1
    recommended = base_threshold + penalty + risk_adjust
    return _clamp_threshold(recommended)
```

Both `penalty` and `risk_adjust` are strictly non-negative additive terms:
- `penalty = max(0.0, 0.85 - avg_score) * 0.05` $\in [0.0, 0.0425]$
- `risk_adjust = failure_rate * 0.1` $\in [0.0, 0.10]$

### 2.2 Numerical Demonstration of the Runaway Failure Spiral

Consider an evaluation criterion initialized with `base_threshold = 0.70`:

| Step | Generation Score | Outcome | Sample Count | Avg Score | Failure Count | Failure Rate | Penalty | Risk Adjust | Recommended Threshold | Override (capped delta=0.08) |
|---|---|---|---|---|---|---|---|---|---|---|
| **Init** | — | — | 0.0 | 0.00 | 0.0 | 0.00 | 0.0000 | 0.0000 | 0.7000 | 0.7000 |
| **Run 1** | 0.55 | **FAIL** | 1.0 | 0.55 | 1.0 | 1.00 | 0.0150 | 0.1000 | **0.8150** | **0.7800** |
| **Run 2** | 0.65 | **FAIL** (would pass base 0.70) | 2.0 | 0.60 | 2.0 | 1.00 | 0.0125 | 0.1000 | **0.8125** | **0.7800** |
| **Run 3** | 0.68 | **FAIL** (would pass base 0.70) | 3.0 | 0.63 | 3.0 | 1.00 | 0.0110 | 0.1000 | **0.8110** | **0.7800** |
| **Run 10** | 0.65 | **FAIL** | 10.0 | 0.65 | 10.0 | 1.00 | 0.0100 | 0.1000 | **0.8100** | **0.7800** |

**Empirical Finding:**  
Even if a model improves its output from `0.55` to `0.68` (close to the baseline target of 0.70), it is evaluated against the escalated threshold of `0.78`! It cannot pass because its initial failure permanently raised the required bar.

Furthermore, in `src/evalos/memory/memory.py`:
```python
if failures and self._decayed_failure(failures) >= 3:
    overrides[criterion.name] = max(
        overrides.get(criterion.name, criterion.threshold),
        criterion.threshold + self._config.model_threshold_boost,  # +0.05
    )
```
This compound mechanism guaranteed that three consecutive failures added another +0.05 boost to the criterion threshold.

### 2.3 Success Asymmetry
Conversely, when a model succeeded with perfect quality (`avg_score = 0.95`, `failure_rate = 0.0`):
- `penalty = 0.0`
- `risk_adjust = 0.0`
- `recommended = base_threshold + 0.0 + 0.0 = base_threshold`

The old system never adapted thresholds in response to demonstrated excellence; it exclusively escalated thresholds on failure.

---

## 3. Architecture & Data Flow Mapping

```
Evaluation Result (score, passed)
  │
  ▼
Memory._record_evaluation()
  ├── model_stats (criterion_failures)
  ├── domain_stats (criterion_failures)
  └── update_threshold_stats()
        │
        ├── Calculates avg_score & failure_rate
        └── recommend_threshold()
              │
              ▼
Memory.get_threshold_overrides()
  ├── [Model-specific & Domain-specific lookup]
  ├── _cap_delta() (bounds change within ±max_threshold_delta)
  └── Clamps within [min_threshold, max_threshold]
        │
        ▼
Evaluator.evaluate() / Pipeline.generate()
```

---

## 4. Key Architectural Flaws Identified

1. **Unbounded Failure Escalation:** No separation between failure alerts and threshold adjustments.
2. **Hardcoded Clamp Bounds:** `_clamp_threshold()` hardcoded `[0.5, 0.98]` rather than reading configuration.
3. **Cross-Model Contamination:** `ThresholdStats` in `MemoryState` was keyed solely by `criterion_name` (`dict[str, ThresholdStats]`). All models evaluated on `"clarity"` shared the same statistics, allowing a weak model to contaminate the threshold of a frontier model.
4. **Missing Decay in ThresholdStats:** While `ModelStats` applied time decay to failure counts, `ThresholdStats` lacked a timestamp and accumulated raw sample and failure totals indefinitely.

