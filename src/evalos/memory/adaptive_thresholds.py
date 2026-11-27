from __future__ import annotations

from evalos.memory.models import ThresholdStats


def update_threshold_stats(
    stats: ThresholdStats,
    *,
    score: float,
    passed: bool,
    base_threshold: float,
    weight: float = 1.0,
    timestamp: float | None = None,
    decay_lambda: float | None = None,
    min_threshold: float = 0.5,
    max_threshold: float = 0.95,
    adaptation_gain: float = 0.1,
    enable_failure_escalation: bool = False,
) -> ThresholdStats:
    if timestamp is not None and stats.last_ts is not None and decay_lambda is not None and decay_lambda > 0.0:
        age = max(0.0, timestamp - stats.last_ts)
        decay = float(pow(2.718281828, -decay_lambda * age))
        stats.sample_count *= decay
        stats.failure_count *= decay

    stats.last_ts = timestamp

    total = stats.sample_count + weight
    stats.avg_score = ((stats.avg_score * stats.sample_count) + (score * weight)) / max(1e-6, total)
    stats.sample_count = total
    stats.observations += 1
    if not passed:
        stats.failure_count += weight
    failure_rate = stats.failure_count / max(1e-6, stats.sample_count)
    stats.recommended_threshold = recommend_threshold(
        base_threshold=base_threshold,
        avg_score=stats.avg_score,
        failure_rate=failure_rate,
        min_threshold=min_threshold,
        max_threshold=max_threshold,
        adaptation_gain=adaptation_gain,
        enable_failure_escalation=enable_failure_escalation,
    )
    return stats


def recommend_threshold(*, base_threshold: float, avg_score: float, failure_rate: float) -> float:
    # Tighten thresholds when failures persist or quality drifts low.
    penalty = max(0.0, 0.85 - avg_score) * 0.05
    risk_adjust = failure_rate * 0.1
    recommended = base_threshold + penalty + risk_adjust
    return _clamp_threshold(recommended)
def recommend_threshold(
    *,
    base_threshold: float,
    avg_score: float,
    failure_rate: float,
    min_threshold: float = 0.5,
    max_threshold: float = 0.95,
    adaptation_gain: float = 0.1,
    enable_failure_escalation: bool = False,
) -> float:
    """
    Compute bounded recommended threshold based on empirical performance.
    Eliminates the runaway failure feedback loop:
    - High quality (avg_score > base_threshold, low failure_rate) allows gentle tightening toward excellence.
    - Persistent failures damp the threshold toward or below base_threshold, never escalating it.
    - Output is strictly clamped within [min_threshold, max_threshold].
    """
    if enable_failure_escalation:
        # Legacy behavior preserved for historical benchmark comparison
        penalty = max(0.0, 0.85 - avg_score) * 0.05
        risk_adjust = failure_rate * 0.1
        recommended = base_threshold + penalty + risk_adjust
    else:
        # Corrected bounded adaptation:
        # If failures are occurring, do NOT escalate thresholds.
        # Damping relaxes or anchors to base_threshold, preventing runaway failure loops.
        if failure_rate > 0.0:
            damping = min(0.1, failure_rate * adaptation_gain)
            recommended = base_threshold - damping
        else:
            quality_surplus = max(0.0, avg_score - base_threshold)
            recommended = base_threshold + (quality_surplus * adaptation_gain)

    return _clamp_threshold(recommended, min_threshold=min_threshold, max_threshold=max_threshold)

def _clamp_threshold(value: float) -> float:
    return min(0.98, max(0.5, value))

def _clamp_threshold(
    value: float,
    *,
    min_threshold: float = 0.5,
    max_threshold: float = 0.95,
) -> float:
    return min(max_threshold, max(min_threshold, value))
