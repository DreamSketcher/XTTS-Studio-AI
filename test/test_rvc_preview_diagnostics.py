"""Parameter preview diagnostics and isolated worker tracing without ML downloads."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine import rvc_preview, rvc_pipeline, rvc_environment


def request(tmp_path):
    source = tmp_path / "reference.wav"
    source.write_bytes(b"source")
    return {
        "reference_path": str(source),
        "cache_path": str(tmp_path / "cache.wav"),
        "model_name": "voice",
        "f0_method": "rmvpe",
        "index_rate": 0.75,
        "pitch_shift": 0,
    }


def test_preview_failure_is_reported_and_temporary_files_cleaned(tmp_path, monkeypatch):
    req = request(tmp_path)
    trace = []
    monkeypatch.setattr(rvc_preview, "diagnostic_emit", lambda *a, **kw: trace.append((a, kw)))
    temp = tmp_path / "source.wav"
    temp.write_bytes(b"clip")

    def fail(**kwargs):
        assert kwargs["trace_id"] == "request-1"
        Path(kwargs["output_path"]).write_bytes(b"partial")
        raise RuntimeError("asset missing")

    with pytest.raises(RuntimeError, match="asset missing"):
        rvc_preview.render_parameter_preview(
            req,
            SimpleNamespace(run_inference_via_lib=fail),
            lambda _: (str(temp), str(temp)),
            lambda *a, **kw: pytest.fail("must not prune"),
            "request-1",
        )
    assert not temp.exists()
    assert not Path(req["cache_path"] + ".part.wav").exists()
    assert not Path(req["cache_path"]).exists()
    assert not Path(req["cache_path"] + ".source.wav.part").exists()
    assert any(
        item[0][0] == "RVC preview failed" and "asset missing" in str(item[1]["error"])
        for item in trace
    )


def test_preview_success_publishes_and_reports(tmp_path, monkeypatch):
    req = request(tmp_path)
    trace = []
    monkeypatch.setattr(rvc_preview, "diagnostic_emit", lambda *a, **kw: trace.append((a, kw)))
    pruned = []

    def convert(**kwargs):
        Path(kwargs["output_path"]).write_bytes(b"audio")

    rvc_preview.render_parameter_preview(
        req,
        SimpleNamespace(run_inference_via_lib=convert),
        lambda path: (path, None),
        lambda *a, **kw: pruned.append((a, kw)),
        "request-2",
    )
    assert Path(req["cache_path"]).read_bytes() == b"audio"
    assert Path(req["cache_path"] + ".source.wav").read_bytes() == b"source"
    assert pruned == [(("voice",), {"keep": 6})]
    assert any(a[0] == "RVC preview complete" and "request-2" in a[1] for a, _ in trace)


def test_isolated_worker_progress_is_streamed_and_error_tail_retained(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(rvc_pipeline, "diagnostic_emit", lambda *a, **kw: seen.append((a, kw)))
    script = "import sys; print('[Диагностика 01:02:03] RVC model: loaded',flush=True); print('detail from traceback', file=sys.stderr); sys.exit(2)"
    result = rvc_pipeline._run_traced_rvc_worker(
        [sys.executable, "-u", "-c", script],
        env=dict(os.environ, PYTHONIOENCODING="utf-8"),
        cwd=str(tmp_path),
        trace_id="req",
        timeout=10,
    )
    assert result.returncode == 2
    assert "detail from traceback" in result.stderr
    assert any(
        a[0] == "RVC worker progress" and "loaded" in a[1] and "id=req" in a[1] for a, _ in seen
    )


def test_traced_worker_timeout_terminates_child(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        rvc_pipeline._run_traced_rvc_worker(
            [sys.executable, "-u", "-c", "import time; time.sleep(60)"],
            env=os.environ.copy(),
            cwd=str(tmp_path),
            trace_id="req",
            timeout=0.2,
        )


def test_traced_isolated_failure_propagates_error_and_trace(tmp_path, monkeypatch):
    monkeypatch.setattr(rvc_environment, "mode", lambda: "isolated")
    monkeypatch.setattr(rvc_environment, "is_worker", lambda: False)
    monkeypatch.setattr(rvc_pipeline, "diagnostics_enabled", lambda: True)
    events = []
    monkeypatch.setattr(rvc_pipeline, "diagnostic_emit", lambda *a, **kw: events.append((a, kw)))
    model = tmp_path / "voice.pth"
    model.write_bytes(b"trusted")
    rvc_pipeline.mark_rvc_checkpoint_trusted(str(model))
    wav = tmp_path / "source.wav"
    wav.write_bytes(b"original")

    def worker(cmd, **kwargs):
        assert cmd[-2:] == ["--trace-id", "request-3"]
        return SimpleNamespace(
            returncode=1, stdout="worker start", stderr="Traceback\nmodel load failed"
        )

    monkeypatch.setattr(rvc_pipeline, "_run_traced_rvc_worker", worker)
    with pytest.raises(rvc_pipeline.RVCPipelineError, match="model load failed"):
        rvc_pipeline.RVCPostProcessor(str(tmp_path), "cpu").run_inference_via_lib(
            str(wav), str(wav), "voice", trace_id="request-3"
        )
    assert wav.read_bytes() == b"original"
    assert any(a[0] == "RVC worker exit" and "Traceback" in a[1] for a, _ in events)
    assert any(a[0] == "RVC failed" and "request-3" in a[1] and kw.get("error") for a, kw in events)


def test_pruning_keeps_or_removes_ab_as_one_entry(tmp_path, monkeypatch):
    from engine.rvc_catalog import preview

    monkeypatch.setattr(preview, "_parameter_preview_model_dir", lambda _: str(tmp_path))
    for i in range(3):
        a = tmp_path / f"{i}.wav.source.wav"
        b = tmp_path / f"{i}.wav"
        a.write_bytes(b"A")
        b.write_bytes(b"B")
        os.utime(a, (100 + i, 100 + i))
        os.utime(b, (100 + i, 100 + i))
    preview.prune_parameter_preview_cache("voice", keep=2)
    assert not (tmp_path / "0.wav").exists()
    assert not (tmp_path / "0.wav.source.wav").exists()
    assert (tmp_path / "2.wav").exists()
    assert (tmp_path / "2.wav.source.wav").exists()


@pytest.mark.parametrize(
    "values",
    [(0.6, 0.2, 3), (-0.1, 0.2, 3), (0.3, float("nan"), 3), (0.3, 0.2, 2.5), (0.3, 0.2, -1)],
)
def test_advanced_rvc_options_are_validated(values):
    with pytest.raises(rvc_pipeline.RVCPipelineError):
        rvc_pipeline.validate_rvc_advanced(*values)


def test_advanced_options_reach_isolated_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(rvc_environment, "mode", lambda: "isolated")
    monkeypatch.setattr(rvc_environment, "is_worker", lambda: False)
    monkeypatch.setattr(rvc_pipeline, "diagnostics_enabled", lambda: False)
    model = tmp_path / "voice.pth"
    model.write_bytes(b"trusted")
    rvc_pipeline.mark_rvc_checkpoint_trusted(str(model))
    source = tmp_path / "voice.wav"
    source.write_bytes(b"input")
    seen = []

    def run(cmd, **kwargs):
        seen.extend(cmd)
        Path(cmd[cmd.index("--output") + 1]).write_bytes(b"audio")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(rvc_pipeline.subprocess, "run", run)
    rvc_pipeline.RVCPostProcessor(str(tmp_path), "cpu").run_inference_via_lib(
        str(source), str(source), "voice", protect=0.12, rms_mix_rate=0.7, filter_radius=1
    )
    assert seen[seen.index("--protect") + 1] == "0.12"
    assert seen[seen.index("--rms-mix-rate") + 1] == "0.7"
    assert seen[seen.index("--filter-radius") + 1] == "1"


def test_advanced_options_reach_preview_processor(tmp_path):
    req = request(tmp_path)
    req.update(protect=0.12, rms_mix_rate=0.7, filter_radius=1)
    received = []

    def convert(**kwargs):
        received.append(kwargs)
        Path(kwargs["output_path"]).write_bytes(b"output")

    rvc_preview.render_parameter_preview(
        req,
        SimpleNamespace(run_inference_via_lib=convert),
        lambda p: (p, None),
        lambda *a, **k: None,
        "id",
    )
    assert (received[0]["protect"], received[0]["rms_mix_rate"], received[0]["filter_radius"]) == (
        0.12,
        0.7,
        1,
    )


def test_traced_worker_emits_heartbeat_while_silent(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(rvc_pipeline, "diagnostic_emit", lambda *a, **kw: seen.append((a, kw)))
    result = rvc_pipeline._run_traced_rvc_worker(
        [sys.executable, "-u", "-c", "import time; time.sleep(0.35)"],
        env=os.environ.copy(),
        cwd=str(tmp_path),
        trace_id="heartbeat",
        timeout=5,
        heartbeat_interval=0.1,
    )
    assert result.returncode == 0
    assert any(a[0] == "RVC worker started" and "pid=" in a[1] for a, _ in seen)
    assert any(a[0] == "RVC worker waiting" and "heartbeat" in a[1] for a, _ in seen)


def test_diagnostics_stream_is_opt_in_and_redacts_url(monkeypatch):
    from engine import diagnostics
    import io

    capture = io.StringIO()
    monkeypatch.setattr(diagnostics, "enabled", lambda: False)
    diagnostics.emit("step", "https://example.org/file?token=SECRET", stream=capture)
    assert capture.getvalue() == ""
    monkeypatch.setattr(diagnostics, "enabled", lambda: True)
    diagnostics.emit("step", "https://example.org/file?token=SECRET", stream=capture)
    assert "[redacted]" in capture.getvalue()
    assert "SECRET" not in capture.getvalue()
