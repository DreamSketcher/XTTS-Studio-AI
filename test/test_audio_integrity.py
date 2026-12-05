"""Regression tests for data integrity across the synthesis/export pipeline.

XTTS itself is mocked; these tests do not measure model or voice quality.
"""

import os
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

import engine.tts as tts
from engine.normalizer import TextNormalizer
from engine.tts import cache, export


def _wav(path, amplitude=0.2, duration=1.0):
    samples = np.arange(int(24000 * duration))
    audio = (amplitude * np.sin(2 * np.pi * 310 * samples / 24000)).astype("float32")
    sf.write(str(path), audio, 24000)


def _item(path, text="Hello."):
    return {"path": str(path), "source_text": text, "processed_text": text, "no_pause": False}


def _export(items, target, params=None):
    return export.export_audio(
        items,
        params or {"de_esser_intensity": 0, "trim_mode": "off"},
        str(target),
        False,
        None,
        SimpleNamespace(get_pause_ms=lambda *_: 0),
        lambda _: None,
        lambda *_: None,
        lambda: False,
    )


def test_english_numbers_are_not_russian():
    n = TextNormalizer()
    assert n.normalize("There are 12 apples and 20% remain.", language="en") == (
        "There are twelve apples and twenty percent remain."
    )
    assert "двенадцать" in n.normalize("12 яблок")
    assert n.normalize("Il y a 12 pommes", language="fr") == "Il y a 12 pommes."


def test_cache_depends_on_content_and_configuration(tmp_path):
    ref = tmp_path / "voice.wav"
    ref.write_bytes(b"one")

    def key(**kwargs):
        return cache._chunk_cache_key("spoken text", "en", {}, 1.0, str(ref), **kwargs)

    first = key(model_hash="model-1")
    ref.write_bytes(b"two")
    assert key(model_hash="model-1") != first
    assert key(model_hash="model-2") != key(model_hash="model-1")
    assert key(model_hash="model-1", language_split=True) != key(model_hash="model-1")
    assert key(model_hash="model-1", qc_enabled=False) != key(model_hash="model-1")


def test_model_fingerprint_changes_when_weights_change(tmp_path):
    for name in ("model.pth", "config.json", "vocab.json", "speakers_xtts.pth"):
        (tmp_path / name).write_bytes(b"first")
    first = cache.model_fingerprint(str(tmp_path))
    (tmp_path / "model.pth").write_bytes(b"different")
    assert cache.model_fingerprint(str(tmp_path)) != first


def test_corrupt_cache_entry_is_not_used(tmp_path):
    Path(cache._chunk_cache_path(str(tmp_path), "abc")).write_bytes(b"not a wav")
    assert cache._chunk_cache_get(str(tmp_path), "abc") is None


def test_missing_or_short_chunk_prevents_export(tmp_path):
    valid = tmp_path / "valid.wav"
    short = tmp_path / "short.wav"
    _wav(valid)
    _wav(short, duration=0.01)
    for bad in (short, tmp_path / "missing.wav"):
        with pytest.raises(RuntimeError):
            _export([_item(valid), _item(bad)], tmp_path / "output.wav")
        assert not (tmp_path / "output.wav").exists()
    assert valid.exists()
    assert not list(tmp_path.glob(".xtts-export-*"))


def test_export_never_overwrites_and_limits_sample_peak(tmp_path):
    chunk = tmp_path / "chunk.wav"
    _wav(chunk, amplitude=0.9)
    existing = tmp_path / "output.wav"
    existing.write_bytes(b"previous")
    output = Path(_export([_item(chunk)], existing))
    assert existing.read_bytes() == b"previous"
    assert output.name == "output (1).wav"
    audio, sr = sf.read(output)
    assert sr == 24000
    assert np.max(np.abs(audio)) <= 10 ** (-1 / 20) + 0.001


def test_existing_mp3_never_overwritten_even_with_wav_target(tmp_path, monkeypatch):
    chunk = tmp_path / "chunk.wav"
    _wav(chunk)
    original = tmp_path / "output.mp3"
    original.write_bytes(b"old mp3")

    # Mock only the encoder, retaining the actual export/publish path.
    def fake_export(self, out_f, format, **kwargs):
        Path(out_f).write_bytes(b"new encoded mp3")

    monkeypatch.setattr(export.AudioSegment, "export", fake_export)
    result = _export(
        [_item(chunk)],
        tmp_path / "output.wav",
        {"export_format": "mp3", "de_esser_intensity": 0, "trim_mode": "off"},
    )
    assert original.read_bytes() == b"old mp3"
    assert Path(result).name == "output (1).mp3"
    assert Path(result).read_bytes() == b"new encoded mp3"


def test_mp3_export_with_real_ffmpeg_when_available(tmp_path, monkeypatch):
    ffmpeg = os.environ.get("XTTS_TEST_FFMPEG") or shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg not available")
    monkeypatch.setattr(export.AudioSegment, "converter", ffmpeg)
    chunk = tmp_path / "chunk.wav"
    _wav(chunk)
    result = _export(
        [_item(chunk)],
        tmp_path / "out.wav",
        {"export_format": "mp3", "de_esser_intensity": 0, "trim_mode": "off"},
    )
    decoded = tmp_path / "decoded.wav"
    subprocess.run(
        [ffmpeg, "-v", "error", "-y", "-i", result, str(decoded)],
        check=True,
        capture_output=True,
    )
    data, rate = sf.read(decoded)
    assert rate == 24000
    assert len(data) > rate
    assert np.max(np.abs(data)) > 0


def test_fallback_honours_no_pause(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "PYDUB_OK", False)
    one = tmp_path / "one.wav"
    two = tmp_path / "two.wav"
    _wav(one)
    _wav(two)
    first = _item(one)
    first["no_pause"] = True
    result = _export([first, _item(two)], tmp_path / "out.wav")
    audio, rate = sf.read(result)
    assert len(audio) == 2 * rate


def test_fallback_mp3_fails_instead_of_writing_wav(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "PYDUB_OK", False)
    with pytest.raises(RuntimeError, match="MP3"):
        _export([_item(tmp_path / "none.wav")], tmp_path / "out.wav", {"export_format": "mp3"})


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    ref = tmp_path / "ref.wav"
    _wav(ref)
    calls = []

    def inference(**kwargs):
        calls.append(kwargs)
        rng = np.random.default_rng(9)
        return {"wav": rng.normal(0, 0.1, 24000).astype("float32")}

    model = SimpleNamespace(inference=inference)
    fake_tts = SimpleNamespace(synthesizer=SimpleNamespace(tts_model=model))
    monkeypatch.setattr(tts, "get_tts", lambda: fake_tts)
    monkeypatch.setattr(tts.ref_processor, "process_reference", lambda path: path)
    monkeypatch.setattr(tts, "model_fingerprint", lambda _: "model-hash")
    monkeypatch.setattr(tts, "_get_embedding", lambda *_: ("latent", "embedding"))
    monkeypatch.setattr(tts, "path", lambda *parts: str(tmp_path.joinpath(*parts)))
    monkeypatch.setattr(
        tts.word_replacer, "apply", lambda text: text.replace("C++", "see plus plus")
    )
    return ref, calls, model


def test_real_dictionary_sees_special_characters(pipeline, tmp_path, monkeypatch):
    from engine.word_replacer import WordReplacer

    ref, calls, _ = pipeline
    replacer = WordReplacer(rules_path=str(tmp_path / "rules.json"))
    replacer.add_rule("C++", "see plus plus")
    replacer.add_rule("C#", "see sharp")
    monkeypatch.setattr(tts, "word_replacer", replacer)
    tts.run_tts("C++ and C#", str(ref), language="en", quality_params={"de_esser_intensity": 0})
    assert "see plus plus" in calls[0]["text"]
    assert "see sharp" in calls[0]["text"]


def test_language_split_preserves_non_ascii_letters():
    from engine.tts.utils import _split_by_language

    text = "Hello café résumé 世界"
    parts = _split_by_language(text, base_lang="en")
    assert " ".join(part for part, _ in parts).replace(" ", "") == text.replace(" ", "")


def test_short_text_is_synthesized(pipeline):
    ref, calls, _ = pipeline
    result = tts.run_tts("Да", str(ref), language="ru", quality_params={"de_esser_intensity": 0})
    assert Path(result).exists()
    assert calls[0]["text"] == "Да."


def test_short_text_batch_params_and_symbol_dictionary(pipeline, tmp_path):
    ref, calls, _ = pipeline
    result = tts.run_tts(
        text="C++",
        ref_path=str(ref),
        language="en",
        quality_params={
            "output_path_override": str(tmp_path / "batch.wav"),
            "de_esser_intensity": 0,
        },
    )
    assert Path(result).is_file()
    assert calls[0]["text"] == "see plus plus."
    assert "output_path_override" not in calls[0]


def test_cache_invalidated_when_reference_or_spoken_text_changes(pipeline, tmp_path, monkeypatch):
    ref, calls, _ = pipeline
    params = {"de_esser_intensity": 0}
    tts.run_tts("Hello world", str(ref), language="en", quality_params=params)
    tts.run_tts("Hello world", str(ref), language="en", quality_params=params)
    assert len(calls) == 1
    _wav(ref, amplitude=0.4)
    tts.run_tts("Hello world", str(ref), language="en", quality_params=params)
    assert len(calls) == 2
    monkeypatch.setattr(tts.word_replacer, "apply", lambda text: text.replace("Hello", "Greetings"))
    tts.run_tts("Hello world", str(ref), language="en", quality_params=params)
    assert len(calls) == 3


def test_rvc_error_is_not_silent_or_cached(pipeline, tmp_path, monkeypatch):
    ref, calls, _ = pipeline
    model_dir = tmp_path / "models" / "rvc"
    model_dir.mkdir(parents=True)
    (model_dir / "test.pth").write_bytes(b"fake")
    processor = SimpleNamespace(
        run_inference_via_lib=lambda **_: (_ for _ in ()).throw(ValueError("bad model"))
    )
    monkeypatch.setattr(tts, "get_rvc_processor", lambda: processor)
    monkeypatch.setattr("engine.rvc_pipeline.validate_rvc_runtime", lambda _: None)
    monkeypatch.setattr("engine.rvc_assets.package_dir", lambda: tmp_path)
    monkeypatch.setattr("engine.rvc_assets.require_assets", lambda _: None)
    with pytest.raises(RuntimeError, match="RVC conversion failed"):
        tts.run_tts(
            "Hello world",
            str(ref),
            language="en",
            quality_params={"rvc_enable": True, "rvc_model": "test", "de_esser_intensity": 0},
        )
    assert not list((tmp_path / "outputs" / "_cache").glob("*.wav"))


def test_failed_qc_is_not_reported_as_success(pipeline, monkeypatch):
    ref, calls, _ = pipeline
    monkeypatch.setattr(tts, "_validate_duration", lambda *_: True)
    with pytest.raises(RuntimeError, match="failed audio quality checks"):
        tts.run_tts("Hello world", str(ref), language="en", quality_params={"qc_enabled": True})
    assert len(calls) == 3


def test_cancel_waits_for_inflight_inference(pipeline):
    ref, _, model = pipeline
    started, release, cancelled = threading.Event(), threading.Event(), threading.Event()

    def inference(**_):
        started.set()
        release.wait(5)
        return {"wav": np.ones(24000, dtype="float32") * 0.1}

    model.inference = inference
    results = []
    worker = threading.Thread(
        target=lambda: results.append(
            tts.run_tts("Hello world", str(ref), language="en", is_cancelled=cancelled.is_set)
        )
    )
    worker.start()
    try:
        assert started.wait(5)
        cancelled.set()
        worker.join(0.3)
        assert worker.is_alive()
    finally:
        release.set()
        worker.join(5)
    assert results == [None]


def test_missing_rvc_is_rejected_before_xtts_load(pipeline, tmp_path, monkeypatch):
    ref, calls, _ = pipeline
    loaded = []
    monkeypatch.setattr(tts, "get_tts", lambda: loaded.append(True))
    with pytest.raises(RuntimeError, match="RVC-модель не найдена") as error:
        tts.run_tts("Hello", str(ref), quality_params={"rvc_enable": True, "rvc_model": "missing"})
    assert "отключите RVC" in str(error.value)
    assert not loaded and not calls
    assert not (tmp_path / "outputs").exists()


@pytest.mark.parametrize("fallback", [False, True])
def test_audio_qc_warns_at_direct_join_without_changing_audio(
    tmp_path, monkeypatch, capsys, fallback
):
    monkeypatch.setattr(export, "PYDUB_OK", not fallback)
    one, two = tmp_path / "one.wav", tmp_path / "two.wav"
    sf.write(one, np.full(24000, 0.6), 24000)
    sf.write(two, np.full(24000, -0.6), 24000)
    first = _item(one)
    first["no_pause"] = True
    result = _export([first, _item(two)], tmp_path / "merged.wav")
    assert Path(result).is_file()
    assert "possible click" in capsys.readouterr().out


@pytest.mark.parametrize("fallback", [False, True])
def test_audio_qc_does_not_check_across_intentional_pause(tmp_path, monkeypatch, capsys, fallback):
    monkeypatch.setattr(export, "PYDUB_OK", not fallback)
    one, two = tmp_path / "one.wav", tmp_path / "two.wav"
    sf.write(one, np.full(24000, 0.6), 24000)
    sf.write(two, np.full(24000, -0.6), 24000)
    _export([_item(one), _item(two)], tmp_path / "merged.wav")
    assert "possible click" not in capsys.readouterr().out


@pytest.mark.parametrize("fallback", [False, True])
def test_declick_is_opt_in_preserves_length_and_only_affects_hard_join(
    tmp_path, monkeypatch, fallback
):
    monkeypatch.setattr(export, "PYDUB_OK", not fallback)
    first_wav, second_wav = tmp_path / "one.wav", tmp_path / "two.wav"
    sf.write(first_wav, np.full(24000, 0.5), 24000)
    sf.write(second_wav, np.full(24000, -0.5), 24000)
    first = _item(first_wav)
    first["no_pause"] = True
    params = {"de_esser_intensity": 0, "trim_mode": "off"}
    untreated = _export([first, _item(second_wav)], tmp_path / "raw.wav", params)
    treated = _export(
        [first, _item(second_wav)], tmp_path / "treated.wav", dict(params, declick_joins=True)
    )
    a, sr = sf.read(untreated)
    b, sr2 = sf.read(treated)
    assert sr == sr2 and len(a) == len(b)
    assert abs(b[24000] - b[23999]) < abs(a[24000] - a[23999])
    # Export may normalize globally; compare against the center of each clip.
    assert abs(a[1000] - b[1000]) < 0.001
    assert abs(a[30000] - b[30000]) < 0.001
