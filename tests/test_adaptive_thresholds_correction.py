from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from evalos.memory import Memory, MemoryConfig
from evalos.memory.adaptive_thresholds import _clamp_threshold, recommend_threshold, update_threshold_stats
from evalos.memory.models import MemoryState, ThresholdStats
from evalos.types import Criterion, CriterionResult, EvaluationResult, Section


def _make_eval(score: float, criterion_name: str = "clarity", threshold: float = 0.7) -> EvaluationResult:
    passed = score >= threshold
    return EvaluationResult(
        passed=passed,
        failed=[] if passed else [criterion_name],
        weighted_score=score,
        pass_rate=1.0 if passed else 0.0,
        results=[
            CriterionResult(
                name=criterion_name,
                score=score,
                passed=passed,
                threshold=threshold,
                severity="medium",
                confidence=1.0,
            )
        ],
        sections=[Section(id="s1", text="Sample", start=0, end=6)],
    )


def _criterion(name: str = "clarity", threshold: float = 0.7) -> Criterion:
    return Criterion(name=name, description="Test", weight=1.0, threshold=threshold)


# 1. Initial threshold behavior
def test_initial_threshold_behavior():
    stats = ThresholdStats()
    assert stats.observations == 0
    assert stats.sample_count == 0.0
    assert stats.avg_score == 0.0
    assert stats.recommended_threshold is None

    # First update with base_threshold=0.70
    update_threshold_stats(
        stats,
        score=0.70,
        passed=True,
        base_threshold=0.70,
    )
    assert stats.observations == 1
    assert stats.sample_count == 1.0
    assert stats.avg_score == 0.70
    assert stats.recommended_threshold == 0.70


# 2. Repeated successful evaluations (gentle bounded adaptation upward toward excellence)
def test_repeated_successful_evaluations():
    stats = ThresholdStats()
    base_threshold = 0.70
    # 10 successful evaluations with score 0.90
    for _ in range(10):
        update_threshold_stats(
            stats,
            score=0.90,
            passed=True,
            base_threshold=base_threshold,
            adaptation_gain=0.1,
        )

    assert stats.observations == 10
    assert stats.failure_count == 0.0
    assert pytest.approx(stats.avg_score, 0.01) == 0.90
    # Quality margin is 0.90 - 0.70 = 0.20; 0.20 * 0.1 = +0.02
    assert stats.recommended_threshold == pytest.approx(0.72, 0.01)
    assert stats.recommended_threshold >= base_threshold


# 3. Repeated failed evaluations (ELIMINATION of positive feedback loop)
def test_repeated_failed_evaluations_no_runaway_escalation():
    stats = ThresholdStats()
    base_threshold = 0.70
    # 20 failed evaluations with score 0.40
    for _ in range(20):
        update_threshold_stats(
            stats,
            score=0.40,
            passed=False,
            base_threshold=base_threshold,
            adaptation_gain=0.1,
            enable_failure_escalation=False,
        )

    assert stats.observations == 20
    assert stats.failure_count == 20.0
    # Crucial assertion: Recommended threshold must NOT escalate above base_threshold!
    assert stats.recommended_threshold <= base_threshold
    assert stats.recommended_threshold == pytest.approx(0.60, 0.01)


# 4. Alternating success and failure
def test_alternating_success_and_failure():
    stats = ThresholdStats()
    base_threshold = 0.70
    for i in range(20):
        score = 0.85 if i % 2 == 0 else 0.55
        passed = score >= base_threshold
        update_threshold_stats(
            stats,
            score=score,
            passed=passed,
            base_threshold=base_threshold,
            adaptation_gain=0.1,
        )

    assert stats.observations == 20
    assert stats.failure_count == 10.0
    # Threshold remains bounded near base_threshold without runaway behavior
    assert 0.5 <= stats.recommended_threshold <= 0.75


# 5. Minimum threshold enforcement
def test_minimum_threshold_enforcement():
    stats = ThresholdStats()
    # Extremely low scores with high failure rate
    for _ in range(30):
        update_threshold_stats(
            stats,
            score=0.0,
            passed=False,
            base_threshold=0.55,
            min_threshold=0.50,
            max_threshold=0.90,
            adaptation_gain=0.5,
        )

    assert stats.recommended_threshold == 0.50


# 6. Maximum threshold enforcement
def test_maximum_threshold_enforcement():
    stats = ThresholdStats()
    for _ in range(30):
        update_threshold_stats(
            stats,
            score=1.0,
            passed=True,
            base_threshold=0.92,
            min_threshold=0.50,
            max_threshold=0.95,
            adaptation_gain=0.5,
        )

    assert stats.recommended_threshold == 0.95


# 7. Time-based decay behavior in ThresholdStats
def test_decay_behavior():
    stats = ThresholdStats()
    base_threshold = 0.70
    decay_lambda = 0.1  # Fast decay for test

    # Record 5 failures at t = 100.0
    for _ in range(5):
        update_threshold_stats(
            stats,
            score=0.40,
            passed=False,
            base_threshold=base_threshold,
            timestamp=100.0,
            decay_lambda=decay_lambda,
        )
    assert stats.failure_count == 5.0

    # Advance time to t = 150.0 (50s later, decay factor = exp(-0.1 * 50) ~ 0.0067)
    update_threshold_stats(
        stats,
        score=0.90,
        passed=True,
        base_threshold=base_threshold,
        timestamp=150.0,
        decay_lambda=decay_lambda,
    )

    # Historical failures should have decayed near zero, new success dominates
    assert stats.failure_count < 1.0


# 8. Deterministic updates
def test_deterministic_updates():
    stats_a = ThresholdStats()
    stats_b = ThresholdStats()
    scores = [0.8, 0.6, 0.9, 0.75, 0.4]

    for s in scores:
        update_threshold_stats(stats_a, score=s, passed=s >= 0.7, base_threshold=0.7)
        update_threshold_stats(stats_b, score=s, passed=s >= 0.7, base_threshold=0.7)

    assert stats_a.observations == stats_b.observations
    assert stats_a.avg_score == stats_b.avg_score
    assert stats_a.failure_count == stats_b.failure_count
    assert stats_a.recommended_threshold == stats_b.recommended_threshold


# 9. Model-specific adaptation isolation
@pytest.mark.asyncio
async def test_model_specific_adaptation_isolation(tmp_path: Path):
    config = MemoryConfig(
        storage_path=str(tmp_path / "memory.json"),
        min_observations=3,
    )
    memory = Memory(config=config)
    crit = [_criterion("clarity", 0.7)]

    # Model A passes consistently
    for _ in range(5):
        await memory.arecord_evaluation(
            model="model_a",
            domain="domain_x",
            criteria=crit,
            evaluation=_make_eval(0.95, "clarity", 0.7),
            stability_score=1.0,
        )

    # Model B fails consistently
    for _ in range(5):
        await memory.arecord_evaluation(
            model="model_b",
            domain="domain_x",
            criteria=crit,
            evaluation=_make_eval(0.30, "clarity", 0.7),
            stability_score=1.0,
        )

    overrides_a = memory.get_threshold_overrides(criteria=crit, model="model_a", domain="domain_x")
    overrides_b = memory.get_threshold_overrides(criteria=crit, model="model_b", domain="domain_x")

    assert "clarity" in overrides_a
    assert "clarity" in overrides_b
    # Model A adapted to higher standard, Model B did NOT escalate
    assert overrides_a["clarity"] > overrides_b["clarity"]
    assert overrides_b["clarity"] <= 0.70


# 10. Domain / Task-specific adaptation
@pytest.mark.asyncio
async def test_task_domain_specific_adaptation(tmp_path: Path):
    config = MemoryConfig(
        storage_path=str(tmp_path / "memory.json"),
        min_observations=3,
        domain_weight_boost=0.1,
    )
    memory = Memory(config=config)
    crit = [_criterion("math_accuracy", 0.8)]

    # Failures specifically in "math_domain"
    for _ in range(4):
        await memory.arecord_evaluation(
            model="model_m",
            domain="math_domain",
            criteria=crit,
            evaluation=_make_eval(0.2, "math_accuracy", 0.8),
            stability_score=1.0,
        )

    # Weight in math_domain is boosted for critical failure criterion
    weight_math = memory.get_weight_overrides(criteria=crit, domain="math_domain")
    assert weight_math.get("math_accuracy", 1.0) > 1.0

    # Weight in unrelated domain is untouched
    weight_other = memory.get_weight_overrides(criteria=crit, domain="general_domain")
    assert "math_accuracy" not in weight_other


# 11. Memory persistence (save and reload)
@pytest.mark.asyncio
async def test_memory_persistence(tmp_path: Path):
    path = tmp_path / "test_memory.json"
    config = MemoryConfig(storage_path=str(path), min_observations=2)
    memory_1 = Memory(config=config)
    crit = [_criterion("clarity", 0.7)]

    for _ in range(3):
        await memory_1.arecord_evaluation(
            model="m1",
            domain="d1",
            criteria=crit,
            evaluation=_make_eval(0.85, "clarity", 0.7),
            stability_score=1.0,
        )

    overrides_1 = memory_1.get_threshold_overrides(criteria=crit, model="m1", domain="d1")

    # Load fresh memory instance from the same path
    memory_2 = Memory(config=config)
    overrides_2 = memory_2.get_threshold_overrides(criteria=crit, model="m1", domain="d1")

    assert overrides_1 == overrides_2
    assert "clarity" in overrides_2


# 12. Legacy memory loading compatibility
def test_legacy_memory_loading_compatibility(tmp_path: Path):
    legacy_payload = {
        "version": 1,
        "model_stats": {"m1": {"evaluations": 5, "failed_criteria_total": 2, "criteria_total": 5, "criterion_failures": {"clarity": 2}}},
        "domain_stats": {},
        "repair_stats": {},
        "section_stats": {},
        "threshold_stats": {
            "clarity": {
                "observations": 5,
                "sample_count": 5.0,
                "avg_score": 0.75,
                "failure_count": 1.0,
                "recommended_threshold": 0.72,
            }
        },
        "threshold_history": {"clarity": [0.70, 0.71, 0.72]},
    }
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    memory = Memory(config=MemoryConfig(storage_path=str(path), min_observations=1))
    assert memory._state.memory_version == 2
    overrides = memory.get_threshold_overrides(
        criteria=[_criterion("clarity", 0.7)],
        model="m1",
        domain="d1",
    )
    assert "clarity" in overrides
    assert overrides["clarity"] <= 0.78


# 13. Corrupted memory file handling
def test_corrupted_memory_handling(tmp_path: Path):
    path = tmp_path / "corrupt.json"
    path.write_text("{ this is not valid json! @@## }", encoding="utf-8")

    memory = Memory(config=MemoryConfig(storage_path=str(path)))
    # Must not crash; gracefully returns default state
    assert memory._state.memory_version == 2
    assert memory._state.threshold_stats == {}


# 14. Concurrent updates protection
@pytest.mark.asyncio
async def test_concurrent_memory_updates(tmp_path: Path):
    config = MemoryConfig(storage_path=str(tmp_path / "concurrent.json"), min_observations=1)
    memory = Memory(config=config)
    crit = [_criterion("clarity", 0.7)]

    async def worker(model_name: str):
        for _ in range(5):
            await memory.arecord_evaluation(
                model=model_name,
                domain="concurrent_domain",
                criteria=crit,
                evaluation=_make_eval(0.8, "clarity", 0.7),
                stability_score=1.0,
            )

    # Run 4 concurrent workers recording evaluations simultaneously
    await asyncio.gather(
        worker("m_alpha"),
        worker("m_beta"),
        worker("m_gamma"),
        worker("m_delta"),
    )

    state = memory._state
    assert len(state.model_stats) == 4
    assert state.threshold_stats["clarity"].observations == 20

