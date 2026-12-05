"""Render one RVC parameter preview, with opt-in diagnostics and safe cleanup."""

import os
import shutil
import time
from engine.diagnostics import emit as diagnostic_emit, enabled as diagnostics_enabled


def _audio_description(path):
    """Metadata only: do not put samples or speech text in diagnostics."""
    try:
        import soundfile as sf

        info = sf.info(path)
        return f"bytes={os.path.getsize(path)}; rate={info.samplerate}; channels={info.channels}; frames={info.frames}; format={info.format}; subtype={info.subtype}"
    except Exception as error:
        return f"metadata_unavailable={type(error).__name__}: {error}"


def render_parameter_preview(request, processor, prepare_source, prune_cache, trace_id):
    started = time.monotonic()
    source_path = request["reference_path"]
    temp_source = None
    part_path = request["cache_path"] + ".part.wav"
    source_cache = request["cache_path"] + ".source.wav"
    source_part = source_cache + ".part"
    diagnostic_emit(
        "RVC preview start",
        f"id={trace_id}; model={request['model_name']!r}; "
        f"reference={source_path!r}; reference_exists={os.path.isfile(source_path)}; "
        f"cache={request['cache_path']!r}; f0={request['f0_method']!r}; "
        f"pitch={request['pitch_shift']}; index_rate={request['index_rate']}",
    )
    try:
        source_path, temp_source = prepare_source(request["reference_path"])
        diagnostic_emit(
            "RVC preview source",
            f"id={trace_id}; path={source_path!r}; exists={os.path.isfile(source_path)}; "
            f"temporary={bool(temp_source)}",
        )
        if os.path.isfile(part_path):
            os.remove(part_path)
        shutil.copyfile(source_path, source_part)
        processor.run_inference_via_lib(
            input_path=source_path,
            output_path=part_path,
            model_name=request["model_name"],
            index_rate=request["index_rate"],
            pitch_shift=request["pitch_shift"],
            f0_method=request["f0_method"],
            trace_id=trace_id,
            protect=request.get("protect", 0.33),
            rms_mix_rate=request.get("rms_mix_rate", 0.25),
            filter_radius=request.get("filter_radius", 3),
        )
        if not os.path.isfile(part_path) or os.path.getsize(part_path) == 0:
            raise RuntimeError("RVC preview output was not created")
        if diagnostics_enabled():
            diagnostic_emit(
                "RVC preview output metadata", f"id={trace_id}; {_audio_description(part_path)}"
            )
        os.replace(source_part, source_cache)
        os.replace(part_path, request["cache_path"])
        diagnostic_emit(
            "RVC preview published",
            f"id={trace_id}; output={request['cache_path']!r}; source={source_cache!r}",
        )
        prune_cache(request["model_name"], keep=6)
        diagnostic_emit(
            "RVC preview complete", f"id={trace_id}; elapsed={time.monotonic() - started:.2f}s"
        )
    except Exception as error:
        diagnostic_emit(
            "RVC preview failed",
            f"id={trace_id}; elapsed={time.monotonic() - started:.2f}s; error={error}",
            error=error,
        )
        raise
    finally:
        for temporary_path in (temp_source, part_path, source_part):
            if temporary_path:
                try:
                    if os.path.isfile(temporary_path):
                        os.remove(temporary_path)
                except OSError as error:
                    diagnostic_emit(
                        "RVC preview cleanup failed",
                        f"id={trace_id}; path={temporary_path!r}",
                        error=error,
                    )
