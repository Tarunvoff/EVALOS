# EVALOS: Phase 1D Benchmark CLI & Execution Implementation Reportx

**Date:** November 2026  
**Auditor / Engineer:** Principal AI Infrastructure Engineer & Senior Test Architect  
**Task:** Phase 1D — Benchmark CLI & Execution Stabilization  

---

## 1. Summary of Changes

To stabilize benchmark execution, the following minimal, surgical improvements were implemented across the benchmark subsystem:

### 1.1 `src/evalos/benchmarks/models.py`
- Added `render_charts: bool = False` to `BenchmarkConfig`.
- Preserved existing schema defaults and Pydantic serialization/deserialization.

### 1.2 `src/evalos/benchmarks/reporting.py`
- Updated `export_reports(run: BenchmarkRun, *, render_visualizations: bool | None = None) -> Path`:
  ```python
  should_render = (
      render_visualizations
      if render_visualizations is not None
      else getattr(run.config, "render_charts", False)
  )
  if should_render:
      render_charts(output_dir, run)
  ```
- Result: Standard benchmark execution exports JSON, CSV, and Markdown summaries without requiring `matplotlib`. When charts are requested, `render_charts()` is called and provides clear, actionable instructions if the extra is not installed.

### 1.3 `src/evalos/benchmarks/cli.py` & `src/evalos/benchmarks/__main__.py`
- Added `--charts` CLI option to `run` and `replay-run` commands (`help="Render benchmark charts (requires evalos[bench])"`).
- Added `if __name__ == "__main__": app()` to `cli.py`.
- Created `src/evalos/benchmarks/__main__.py` to support `python -m evalos.benchmarks` directly.

### 1.4 `src/evalos/benchmarks/runner.py`
- Updated `replay(run_path: str, *, render_charts: bool | None = None) -> BenchmarkRun` to allow controlling chart export during run replays.

### 1.5 `src/evalos/benchmarks/strategies.py`
- Implemented `_normalize_citations(citations: list[dict[str, Any] | CitationMapping] | None) -> list[CitationMapping] | None` to validate and convert fixture citation dictionaries into `CitationMapping` models before passing them to `GroundingEvaluator` and `CitationEvaluator`.
- Enhanced `ensure_strategy_names(items: Iterable[str]) -> list[StrategyName]` to validate requested strategies against `ALLOWED_STRATEGIES` (`{"vanilla", "retry", "best_of_n", "evalos"}`) and raise an actionable `ValueError` when an unknown strategy is passed.

---

## 2. Regression Test Suite: `tests/test_benchmark_execution.py`

A 10-test automated regression suite was added covering all required conditions:

1. `test_benchmark_cli_help`: Tests CLI `--help`, `run --help`, and `replay-run --help` options including `--charts`.
2. `test_benchmark_config_defaults_and_serialization`: Tests `BenchmarkConfig` defaults, dictionary export, and roundtrip deserialization.
3. `test_benchmark_runner_init_and_fixture_loading`: Validates loading JSONL cases from `benchmarks/fixtures`.
4. `test_deterministic_fake_provider_execution`: Executes all 4 strategies (`vanilla`, `retry`, `best_of_n`, `evalos`) with a deterministic fake provider and verifies valid `StrategyRun` outputs.
5. `test_metric_calculation`: Validates `build_metrics()` calculations including quality, pass rate, grounding, hallucination, token efficiency, and latency.
6. `test_result_serialization_and_load_run`: Tests `BenchmarkRun` JSON serialization and `load_run()` deserialization.
7. `test_report_generation`: Validates generation of `benchmark_results.json`, `benchmark_results.csv`, and `summary.md`.
8. `test_missing_optional_chart_dependency_raises`: Verifies that explicitly requesting charts without `matplotlib` raises an actionable `ImportError` citing `pip install 'evalos[bench]'`.
9. `test_invalid_benchmark_strategy_names`: Tests that unknown strategies raise an actionable `ValueError`.
10. `test_benchmark_execution_failure_handling`: Verifies that provider failure raises `CriteriaError` via the structured EVALOS exception hierarchy.

