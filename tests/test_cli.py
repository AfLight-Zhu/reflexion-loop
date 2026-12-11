"""CLI 测试：默认场景、全量导出、参数覆盖与错误退出码。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reflexion_loop.cli import main


def test_cli_default_runs_copywriting(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "task=copywriting-001" in out
    assert "termination : quality_met" in out
    assert "answer      :" in out
    assert "「随手记」" in out


def test_cli_all_scenarios_with_json_and_trace_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    json_out = tmp_path / "out" / "results.json"
    trace_dir = tmp_path / "traces"
    code = main(["--scenario", "all", "--json-out", str(json_out), "--trace-dir", str(trace_dir)])
    assert code == 0
    out = capsys.readouterr().out
    assert "task=copywriting-001" in out
    assert "task=sql-repair-001" in out
    assert out.count("termination : quality_met") == 2

    results = json.loads(json_out.read_text(encoding="utf-8"))
    assert [item["task_id"] for item in results] == ["copywriting-001", "sql-repair-001"]
    assert all(item["termination_reason"] == "quality_met" for item in results)
    assert results[1]["answer"].endswith("LIMIT 5")

    for task_id in ("copywriting-001", "sql-repair-001"):
        trace = json.loads((trace_dir / f"{task_id}.json").read_text(encoding="utf-8"))
        assert trace["events"][0]["kind"] == "run_started"
        assert trace["events"][-1]["kind"] == "terminated"


def test_cli_reports_config_error_with_exit_code_1(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--threshold", "1.5"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "配置校验失败" in captured.err
    assert "quality_threshold" in captured.err


def test_cli_overrides_force_max_iterations(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--scenario", "sql_repair", "--threshold", "0.99", "--max-iterations", "2"])
    assert code == 0
    out = capsys.readouterr().out
    assert "termination : max_iterations" in out
    assert "evaluations=2" in out


def test_cli_rejects_unknown_scenario() -> None:
    with pytest.raises(SystemExit):
        main(["--scenario", "does-not-exist"])
