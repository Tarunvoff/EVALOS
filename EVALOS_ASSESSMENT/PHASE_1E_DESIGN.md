# EVALOS: Phase 1E Adaptive Memory & Threshold Design Specification

**Date:** November 2026  
**Auditor / Engineer:** Principal AI Infrastructure Engineer & LLM Reliability Researcher  
**Task:** Phase 1E — Adaptive Memory & Threshold Correction  

---

## 1. Design Principles & Objectives

The corrected adaptive threshold mechanism adheres to core control systems and statistical process control (SPC) principles:

1. **Elimination of Positive Feedback:** Model failures must never cause thresholds to escalate. Failures indicate that the current operating point is at or above the model's capability; increasing the bar guarantees further failure.
2. **Excellence Incentive:** Consistently high quality (`avg_score > base_threshold` with near-zero failure rate) gently tightens the standard toward excellence, bounded by configuration.
3. **Bounded & Clamped Trajectories:** Every threshold recommendation is strictly bounded within $[\text{min\_threshold}, \text{max\_threshold}]$ and restricted by a maximum step delta ($\pm \text{max\_threshold\_delta}$).
4. **Time Decay of Historical Samples:** Historical samples and failure counts decay exponentially with time ($e^{-\lambda \Delta t}$), allowing the system to naturally adapt to model upgrades, prompt engineering improvements, and transient distribution shifts.
5. **Model-Specific Isolation:** Model-specific threshold tracking prevents weaker models from degrading the operating conditions of stronger models.

---

## 2. Mathematical Formulation

### 2.1 Recommendation Function

Given:
- $T_{\text{base}}$: Base threshold defined for the criterion (e.g. `0.70`).
- $\mu$: Decayed average score $\in [0, 1]$.
- $r_f$: Decayed failure rate $\in [0, 1]$.
- $\gamma$: Adaptation gain / learning rate (default `0.10`).
- $T_{\text{min}}, T_{\text{max}}$: Configurable bounds (default `0.50` and `0.95`).

The recommended threshold $T_{\text{rec}}$ is defined as:

$$
T_{\text{rec}} = 
\begin{cases}
T_{\text{base}} - \min(0.10, r_f \cdot \gamma), & \text{if } r_f > 0 \\
T_{\text{base}} + \max(0.0, \mu - T_{\text{base}}) \cdot \gamma, & \text{if } r_f = 0
\end{cases}
$$

Clamped by:

$$
T_{\text{clamped}} = \min(T_{\text{max}}, \max(T_{\text{min}}, T_{\text{rec}}))
$$

And when applied via `Memory.get_threshold_overrides()`:

$$
T_{\text{final}} = \min(T_{\text{clamped}}, T_{\text{base}} + \Delta_{\text{max}}), \quad \text{subject to } T_{\text{final}} \ge T_{\text{base}} - \Delta_{\text{max}}
$$

### 2.2 Numerical Scenarios Under New Design

| Scenario | $\mu$ (avg score) | $r_f$ (failure rate) | $T_{\text{base}}$ | $T_{\text{rec}}$ | Overridden $T_{\text{final}}$ ($\Delta_{\text{max}}=0.08$) | Outcome |
|---|---|---|---|---|---|---|
| **Consistently Failing** | 0.35 | 1.00 | 0.70 | $0.70 - 0.10 = \mathbf{0.60}$ | $\max(0.70 - 0.08, 0.60) = \mathbf{0.62}$ | Threshold relaxes, allowing model to stabilize. |
| **Consistently Passing** | 0.90 | 0.00 | 0.70 | $0.70 + (0.20 \cdot 0.1) = \mathbf{0.72}$ | $\mathbf{0.72}$ | Bounded excellence adaptation. |
| **Alternating / Noisy** | 0.70 | 0.50 | 0.70 | $0.70 - (0.50 \cdot 0.1) = \mathbf{0.65}$ | $\mathbf{0.65}$ | Controlled damping, no escalation. |
| **Cold Start** | 0.70 | 0.00 | 0.70 | $\mathbf{0.70}$ | $\mathbf{0.70}$ | Unchanged at baseline. |

---

## 3. Configuration Parameters (`MemoryConfig`)

All adaptive behaviors are parameter-driven:

```python
class MemoryConfig(BaseModel):
    ...
    min_threshold: float = 0.50          # Absolute lower clamp bound
    max_threshold: float = 0.95          # Absolute upper clamp bound
    adaptation_gain: float = 0.10        # Proportional adaptation constant (learning rate)
    enable_failure_escalation: bool = False # Legacy escalation disabled by default
    max_threshold_delta: float = 0.08    # Max single-criterion change from base threshold
    failure_decay_lambda: float = 1.0 / (7 * 24 * 3600) # Half-life decay constant
```

