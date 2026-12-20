from pathlib import Path

from agentops.cli import main


def test_demo_command_prints_trace_id(tmp_path: Path, capsys) -> None:
    db = tmp_path / "demo.db"
    code = main(["demo", "--port", "8877", "--db", str(db)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "trace_id:" in captured.out
    assert "demo data" in captured.out
    assert "Tallinn" in captured.out
    trace_line = [line for line in captured.out.splitlines() if line.startswith("trace_id:")][0]
    trace_id = trace_line.split(":", 1)[1].strip()
    assert len(trace_id) == 32
    show = main(["show", trace_id, "--port", "8877", "--db", str(db)])
    shown = capsys.readouterr()
    assert show == 0, shown.err
    assert trace_id in shown.out
    assert "lookup_fact" in shown.out
