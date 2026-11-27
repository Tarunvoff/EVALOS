from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from evalos.benchmarks.cli import app
from evalos.benchmarks.models import (
    BenchmarkCase,
    BenchmarkConfig,
    BenchmarkMetrics,
    BenchmarkRun,
    StrategyRun,
)
from evalos.benchmarks.reporting import export_reports
from evalos.benchmarks.runner import BenchmarkRunner, load_run, replay
from evalos.benchmarks.scoring import build_metrics
from evalos.benchmarks.strategies import ALLOWED_STRATEGIES, ensure_strategy_names
from evalos.pipeline import ProviderRegistry
from evalos.providers.base import BaseProvider
from evalos.types import CriterionResult, EvaluationResult, Usage


class FakeBenchProvider(BaseProvider):
    name = "fake_bench_provider"

    def __init__(self, fail_generation: bool = False) -> None:
        self.fail_generation = fail_generation

    async def generate(self, *, model: str, messages: list[dict], **kwargs: Any) -> dict:
        if self.fail_generation:
            raise RuntimeError("Injected benchmark generation failure")

        system_content = messages[0]["content"] if messages else ""

        # Criteria generator request
        if "generate evaluation criteria" in system_content:
            criteria = [
                {
                    "name": "accuracy",
                    "description": "Factually accurate content",
                    "weight": 1.0,
                    "threshold": 0.7,
                    "severity": "high",
                }
            ]
            return {
                "choices": [{"message": {"content": json.dumps(criteria)}}],
                "usage": {"total_tokens": 40},
            }

        # Evaluator request
        if "adversarial evaluator" in system_content:
            results = {
                "results": [
                    {
                        "name": "accuracy",
                        "score": 0.9,
                        "passed": True,
                        "rationale": "Accurate response",
                        "confidence": 0.95,
                        "affected_section": "s1",
                        "suggested_strategy": "maintain structure",
                    }
                ]
            }
            return {
                "choices": [{"message": {"content": json.dumps(results)}}],
                "usage": {"total_tokens": 50},
            }

        # Selective repair request
        if "repair only failed criteria" in system_content:
            repairs = [
                {
                    "section_id": "s1",
                    "revised_text": "REPAIRED",
                    "criterion": "accuracy",
                    "strategy": "maintain structure",
                }
            ]
            return {
                "choices": [{"message": {"content": json.dumps(repairs)}}],
                "usage": {"total_tokens": 30},
            }

        # Default model generation
        return {
            "choices": [{"message": {"content": "This is a reliable benchmark response."}}],
            "usage": {"prompt_tokens": 15, "completion_tokens": 20, "total_tokens": 35},
        }

    async def stream(self, **kwargs: Any):
        yield None


@pytest.fixture(autouse=True)
def register_fake_provider():
    ProviderRegistry._providers["fake_bench_provider"] = FakeBenchProvider
    yield
    ProviderRegistry._providers.pop("fake_bench_provider", None)


# 1. Benchmark CLI help
def test_benchmark_cli_help():
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "run" in result.output
    assert "replay-run" in result.output

    run_help = runner.invoke(app, ["run", "--help"])
    assert run_help.exit_code == 0
    assert "--model" in run_help.output
    assert "--provider" in run_help.output
    assert "--strategy" in run_help.output
    assert "--charts" in run_help.output

    replay_help = runner.invoke(app, ["replay-run", "--help"])
    assert replay_help.exit_code == 0
    assert "--run" in replay_help.output
    assert "--charts" in replay_help.output


# 2. Configuration loading and serialization
def test_benchmark_config_defaults_and_serialization():
    config = BenchmarkConfig(model="test-model", provider="fake_bench_provider")
    assert config.model == "test-model"
    assert config.provider == "fake_bench_provider"
    assert config.temperature == 0.2
    assert config.render_charts is False

    dumped = config.model_dump(mode="json")
    assert dumped["model"] == "test-model"
    assert dumped["render_charts"] is False

    restored = BenchmarkConfig.model_validate(dumped)
    assert restored.model == config.model
    assert restored.render_charts == config.render_charts


# 3. Benchmark runner initialization and case loading
def test_benchmark_runner_init_and_fixture_loading():
    config = BenchmarkConfig(model="test-model", provider="fake_bench_provider")
    runner = BenchmarkRunner(config, fixtures_dir="benchmarks/fixtures")
    cases = runner.load_cases()
    assert len(cases) >= 5
    case_ids = {c.id for c in cases}
    assert "factual_001" in case_ids
    assert "rag_qa_001" in case_ids


# 4. Deterministic fake-provider execution across all 4 strategies
@pytest.mark.asyncio
async def test_deterministic_fake_provider_execution():
    config = BenchmarkConfig(model="fake-model", provider="fake_bench_provider")
    runner = BenchmarkRunner(config)
    # Use a single test case for fast deterministic execution
    test_case = BenchmarkCase(
        id="case_det_001",
        domain="testing",
        prompt="Explain photosynthesis.",
        optimize_for=["accuracy"],
    )
    runner.load_cases = lambda: [test_case]

    run = await runner.run(strategies=["vanilla", "retry", "best_of_n", "evalos"], export=False)
    assert isinstance(run, BenchmarkRun)
    assert len(run.results) == 4
    strategies_run = {r.strategy for r in run.results}
    assert strategies_run == {"vanilla", "retry", "best_of_n", "evalos"}

    for res in run.results:
        assert res.case_id == "case_det_001"
        assert res.evaluation_score >= 0.7
        assert res.evaluation_passed is True
        assert res.metrics.total_tokens > 0


# 5. Metric calculation
def test_metric_calculation():
    eval_res = EvaluationResult(
        passed=True,
        weighted_score=0.88,
        pass_rate=1.0,
        failed=[],
        results=[
            CriterionResult(
                name="accuracy",
                score=0.88,
                passed=True,
                threshold=0.7,
                severity="high",
            )
        ],
    )
    usage = Usage(prompt_tokens=10, completion_tokens=20, total_tokens=30)
    metrics = build_metrics(
        evaluation=eval_res,
        grounding_score=0.9,
        hallucination_rate=0.1,
        citation_precision=0.95,
        repair_efficiency=0.5,
        rollback_frequency=0.0,
        tool_correctness_score=1.0,
        usage=usage,
        latency_ms=120.0,
    )
    assert isinstance(metrics, BenchmarkMetrics)
    assert metrics.quality_score == 0.88
    assert metrics.pass_rate == 1.0
    assert metrics.grounding_score == 0.9
    assert metrics.hallucination_rate == 0.1
    assert metrics.citation_precision == 0.95
    assert metrics.convergence_rate == 1.0
    assert metrics.total_tokens == 30
    assert metrics.token_efficiency == pytest.approx(0.88 / 30)


# 6. Result serialization and deserialization
def test_result_serialization_and_load_run(tmp_path: Path):
    config = BenchmarkConfig(model="m", provider="fake_bench_provider")
    case = BenchmarkCase(id="c1", domain="d", prompt="p")
    metrics = BenchmarkMetrics(quality_score=0.8, total_tokens=25)
    run_item = StrategyRun(
        strategy="vanilla",
        case_id="c1",
        domain="d",
        prompt="p",
        output_text="out",
        evaluation_score=0.8,
        evaluation_passed=True,
        metrics=metrics,
    )
    run = BenchmarkRun(config=config, cases=[case], results=[run_item])

    json_path = tmp_path / "benchmark_results.json"
    json_path.write_text(json.dumps(run.model_dump(mode="json")), encoding="utf-8")

    loaded = load_run(str(json_path))
    assert loaded.config.model == "m"
    assert len(loaded.cases) == 1
    assert loaded.results[0].strategy == "vanilla"
    assert loaded.results[0].metrics.quality_score == 0.8


# 7. Report generation (JSON, CSV, Markdown)
def test_report_generation(tmp_path: Path):
    config = BenchmarkConfig(
        model="m", provider="fake_bench_provider", output_dir=str(tmp_path), render_charts=False
    )
    case = BenchmarkCase(id="c1", domain="General", prompt="Hello")
    metrics = BenchmarkMetrics(quality_score=0.85, pass_rate=1.0, total_tokens=20)
    strat_run = StrategyRun(
        strategy="vanilla",
        case_id="c1",
        domain="General",
        prompt="Hello",
        output_text="World",
        evaluation_score=0.85,
        evaluation_passed=True,
        metrics=metrics,
    )
    run = BenchmarkRun(config=config, cases=[case], results=[strat_run])

    out_dir = export_reports(run)
    assert (out_dir / "benchmark_results.json").exists()
    assert (out_dir / "benchmark_results.csv").exists()
    assert (out_dir / "summary.md").exists()

    csv_content = (out_dir / "benchmark_results.csv").read_text(encoding="utf-8")
    assert "vanilla" in csv_content
    assert "General" in csv_content

    md_content = (out_dir / "summary.md").read_text(encoding="utf-8")
    assert "# EvalOS Benchmark Summary" in md_content
    assert "General" in md_content


# 8. Missing optional chart dependency raises actionable error when render_charts=True
def test_missing_optional_chart_dependency_raises(tmp_path: Path):
    config = BenchmarkConfig(
        model="m", provider="fake_bench_provider", output_dir=str(tmp_path), render_charts=True
    )
    run = BenchmarkRun(config=config, cases=[], results=[])

    with pytest.raises(ImportError) as exc_info:
        export_reports(run)

    assert "pip install 'evalos[bench]'" in str(exc_info.value)


# 9. Invalid benchmark configuration and strategy validation
def test_invalid_benchmark_strategy_names():
    with pytest.raises(ValueError) as exc_info:
        ensure_strategy_names(["vanilla", "invalid_strategy_foo"])

    assert "Unknown benchmark strategy: 'invalid_strategy_foo'" in str(exc_info.value)
    assert "best_of_n" in str(exc_info.value)


# 10. Benchmark execution failure handling
@pytest.mark.asyncio
async def test_benchmark_execution_failure_handling():
    from evalos.errors import CriteriaError

    class FailingProvider(BaseProvider):
        name = "failing_provider"

        async def generate(self, **kwargs: Any) -> dict:
            raise RuntimeError("Simulated network/model error")

        async def stream(self, **kwargs: Any):
            yield None

    ProviderRegistry._providers["failing_provider"] = FailingProvider
    config = BenchmarkConfig(model="m", provider="failing_provider")
    runner = BenchmarkRunner(config)
    runner.load_cases = lambda: [BenchmarkCase(id="fail_case", domain="d", prompt="fail prompt")]

    with pytest.raises(CriteriaError) as exc_info:
        await runner.run(strategies=["vanilla"], export=False)

    assert "Criteria generation failed" in str(exc_info.value)
