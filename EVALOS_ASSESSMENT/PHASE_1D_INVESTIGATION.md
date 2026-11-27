# EVALOS: Phase 1D Benchmark CLI & Execution Investigation Report

**Date:** November 2026  
**Auditor / Engineer:** Principal AI Infrastructure Engineer & Senior Test Architect  
**Task:** Phase 1D — Benchmark CLI & Execution Stabilization  

---

## 1. Executive Summary

In Phase 1D, we investigated the complete benchmark subsystem in `src/evalos/benchmarks/`. While Phase 1A decoupled top-level `matplotlib` import from module import time, deeper end-to-end execution revealed three critical latent defects that prevented the benchmark CLI and runner from executing beyond displaying help:

1. **Missing Module Entry Point (`__main__.py` and `if __name__ == "__main__":`):**  
   The documented CLI invocation command `python -m evalos.benchmarks.cli run ...` defined the Typer `app` object but lacked the standard `if __name__ == "__main__": app()` execution guard, causing the CLI command to exit silently with code 0 without executing any benchmarks or showing errors. Furthermore, running `python -m evalos.benchmarks` failed due to missing `__main__.py`.
2. **Unconditional Chart Generation in `export_reports`:**  
   `export_reports()` in `reporting.py` unconditionally invoked `render_charts(output_dir, run)` at line 26. In any standard installation where optional visualization dependencies (`evalos[bench]` / `matplotlib`) are absent, benchmark runs crashed with an `ImportError` during final report export, discarding or blocking report generation even when the user only required JSON/CSV/Markdown summaries.
3. **Data Contract Type Mismatch for RAG Fixture Citations:**  
   `BenchmarkCase.citations` loads raw JSON dictionaries (`list[dict[str, Any]]`) from benchmark fixtures. However, `GroundingEvaluator.evaluate()` and `CitationEvaluator.evaluate()` require `list[CitationMapping]` and access attributes such as `.claim_id` and `.doc_id` directly, causing `AttributeError: 'dict' object has no attribute 'claim_id'` when evaluating fixtures with citation data.

---

## 2. Architecture & Execution Flow Mapping

The benchmark subsystem follows this end-to-end flow:

```
CLI (cli.py / __main__.py)
  │
  ▼
BenchmarkConfig (models.py)
  │
  ▼
BenchmarkRunner (runner.py)
  ├── load_cases() ──► Fixtures (*.jsonl)
  ├── CriteriaGenerator ──► ResilientProvider ──► ProviderRegistry (e.g. LiteLLM / Fake)
  └── Strategy Registry (strategies.py)
        ├── VanillaStrategy
        ├── RetryStrategy
        ├── BestOfNStrategy
        └── EvalOSStrategy ──► Pipeline.generate()
              │
              ▼
        Scoring & Metrics (scoring.py)
              │
              ▼
        Report Export (reporting.py)
          ├── benchmark_results.json
          ├── benchmark_results.csv
          ├── summary.md
          └── [Optional] render_charts() (charts.py)
```

---

## 3. Detailed Defect Analysis

### 3.1 Silent Exit on `python -m evalos.benchmarks.cli`
- **File:** `src/evalos/benchmarks/cli.py`
- **Observation:** `evalos-bench` entry point functioned because `pyproject.toml` pointed directly to `evalos.benchmarks.cli:app`. However, README documented:
  ```bash
  python -m evalos.benchmarks.cli run --model llama3:latest --provider litellm
  ```
  Executing this invoked `cli.py` as `__main__`, but because `app()` was never called under `__name__ == "__main__"`, Python parsed the file, defined the functions, and immediately terminated without running anything.

### 3.2 Coupling of Benchmark Reporting to `matplotlib`
- **File:** `src/evalos/benchmarks/reporting.py` line 26
- **Observation:**
  ```python
  def export_reports(run: BenchmarkRun) -> Path:
      ...
      _write_csv(output_dir / "benchmark_results.csv", run.results)
      _write_markdown(output_dir / "summary.md", run)
      render_charts(output_dir, run)  # <--- Crashes if matplotlib is missing
      return output_dir
  ```
- **Impact:** Benchmark execution could not be completed without `matplotlib`, violating the design rule that visualization dependencies are optional.

### 3.3 Fixture Citation Normalization
- **File:** `src/evalos/benchmarks/strategies.py` lines 85 & 282
- **Observation:** Fixtures loaded from `benchmarks/fixtures/*.jsonl` represent `citations` as lists of dicts. When passed into `_grounding.evaluate()` or `_citation.evaluate()`, dict items lack `.claim_id` and cause runtime attribute errors.

---

## 4. Scope Assessment & Guardrails

- **Scope:** Confined to `src/evalos/benchmarks/` and `tests/test_benchmark_execution.py`.
- **Core Pipeline Untouched:** No changes to `src/evalos/pipeline.py`, `repair.py`, `memory.py`, or `grounding.py`.
- **Backward Compatibility:** All existing options, arguments, and default values are preserved.

