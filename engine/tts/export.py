"""Merge every generated chunk and publish the completed audio safely."""

import os
import tempfile

try:
    from pydub import AudioSegment  # type: ignore

    PYDUB_OK = True
except ImportError:
    AudioSegment = None  # type: ignore
    PYDUB_OK = False

from ..de_esser import create_de_esser
from .utils import _Cancelled
from .qc import _adaptive_trim, _normalize_loudness, _normalize_numpy_audio
from .audio_checks import audio_warnings, boundary_warnings, declick_join


def _segment_samples(segment):
    import numpy as np

    data = np.asarray(segment.get_array_of_samples(), dtype=np.float64)
    channels = max(1, int(segment.channels))
    if channels > 1:
        data = data.reshape((-1, channels))
    return data / float(2 ** (segment.sample_width * 8 - 1))


def _report_checks(index, data, sample_rate, previous=None):
    # Warnings must never break export, and the source audio is not changed.
    try:
        for warning in audio_warnings(data, sample_rate):
            print(f"[Audio QC] Chunk {index + 1}: {warning}")
        if previous is not None:
            for warning in boundary_warnings(previous, data):
                print(f"[Audio QC] Chunks {index} → {index + 1}: {warning}")
    except Exception as error:
        print(f"[Audio QC] Analysis unavailable for chunk {index + 1}: {error}")


def _publish_unique(temp_path, target_path):
    """Atomically create a new name without replacing any existing result.

    The temp file is in the destination directory. Linking, unlike rename or
    replace on Windows, cannot overwrite a concurrent writer's output.
    """
    base, ext = os.path.splitext(target_path)
    counter = 0
    while True:
        candidate = target_path if counter == 0 else f"{base} ({counter}){ext}"
        try:
            os.link(temp_path, candidate)
            return candidate
        except FileExistsError:
            counter += 1


def export_audio(
    chunk_items,
    quality_params,
    final_path,
    ai_conductor_enabled,
    conductor_map,
    pause_engine,
    cleanup,
    send,
    cancelled,
):
    if cancelled():
        raise _Cancelled()
    if not chunk_items:
        raise RuntimeError("No audio chunks generated")
    send("merge", 90, "Сборка аудио...")
    export_format = str((quality_params or {}).get("export_format", "wav")).lower()
    if export_format not in ("wav", "mp3"):
        raise ValueError(f"Unsupported export format: {export_format}")
    if export_format == "mp3" and not PYDUB_OK:
        raise RuntimeError("MP3 export requires pydub and FFmpeg")

    target_path = os.path.splitext(final_path)[0] + "." + export_format
    target_dir = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=".xtts-export-", suffix="." + export_format, dir=target_dir
    )
    os.close(fd)
    try:
        if PYDUB_OK:
            assert AudioSegment is not None
            combined = AudioSegment.empty()
            previous_tail = None
            for i, item in enumerate(chunk_items):
                if cancelled():
                    raise _Cancelled()
                try:
                    seg = AudioSegment.from_wav(item["path"])
                    if len(seg) < 50:
                        raise ValueError("audio shorter than 50 ms")
                    try:
                        _report_checks(i, _segment_samples(seg), seg.frame_rate)
                    except Exception as error:
                        print(f"[Audio QC] Analysis unavailable for chunk {i + 1}: {error}")
                    seg = _adaptive_trim(
                        seg,
                        chunk_text=item["source_text"],
                        base_ms=int((quality_params or {}).get("trim_ms", 80)),
                        mode=(quality_params or {}).get("trim_mode", "auto"),
                        range_ms=int((quality_params or {}).get("trim_range_ms", 15)),
                        silence_thresh_db=float(
                            (quality_params or {}).get("silence_thresh_db", -35.0)
                        ),
                    )
                    if seg.dBFS != float("-inf"):
                        seg = _normalize_loudness(seg, target_lufs=-23.0)
                except Exception as exc:
                    raise RuntimeError(f"Cannot merge chunk {i + 1}: {exc}") from exc
                # Only direct joins can click; do not inspect boundaries where
                # an intentional pause was inserted between segments.
                try:
                    samples = _segment_samples(seg)
                    if previous_tail is not None:
                        warnings = boundary_warnings(previous_tail, samples[:1])
                        for warning in warnings:
                            print(f"[Audio QC] Chunks {i} → {i + 1}: {warning}")
                        if warnings and (quality_params or {}).get("declick_joins", False):
                            fade_ms = min(5, len(combined), len(seg))
                            if fade_ms > 0:
                                combined = combined[:-fade_ms] + combined[-fade_ms:].fade_out(
                                    fade_ms
                                )
                                seg = seg.fade_in(fade_ms)
                                print(
                                    f"[Audio QC] Chunks {i} → {i + 1}: applied {fade_ms}ms edge fades"
                                )
                    previous_tail = samples[-1:] if item.get("no_pause", False) else None
                except Exception as error:
                    previous_tail = None
                    print(f"[Audio QC] Boundary analysis unavailable: {error}")
                combined += seg
                if i < len(chunk_items) - 1 and not item.get("no_pause", False):
                    if ai_conductor_enabled and conductor_map and i < len(conductor_map):
                        pause_ms = conductor_map[i].get("pause_after_ms", 350)
                    else:
                        pause_ms = pause_engine.get_pause_ms(
                            item["processed_text"], chunk_items[i + 1]["processed_text"]
                        )
                    combined += AudioSegment.silent(pause_ms, frame_rate=seg.frame_rate)

            intensity = (quality_params or {}).get("de_esser_intensity", 1.0)
            if intensity > 0:
                try:
                    combined = create_de_esser(
                        intensity=intensity, sample_rate=24000
                    ).process_segment(combined)
                except Exception as exc:
                    print(f"[De-esser] Failed, skipping: {exc}")
            combined += AudioSegment.silent(300, frame_rate=combined.frame_rate)
            combined = combined.fade_out(200)
            if combined.dBFS != float("-inf"):
                # This is a sample-peak ceiling, not EBU R128 true-peak metering.
                gain = min(-18.0 - combined.dBFS, -1.0 - combined.max_dBFS)
                combined = combined.apply_gain(gain)
            if export_format == "mp3":
                combined.export(tmp_path, format="mp3", bitrate="192k")
            else:
                combined.export(tmp_path, format="wav")
        else:
            import numpy as np
            import soundfile as sf

            audio_parts = []
            previous_tail = None
            sample_rate = None
            for i, item in enumerate(chunk_items):
                if cancelled():
                    raise _Cancelled()
                data, sr = sf.read(item["path"], dtype="float32")
                if not data.size or len(data) / sr < 0.05 or not np.isfinite(data).all():
                    raise RuntimeError(f"Invalid audio in chunk {i + 1}")
                if sample_rate is None:
                    sample_rate = sr
                elif sr != sample_rate:
                    raise RuntimeError(f"Sample rate mismatch: {sr} != {sample_rate}")
                _report_checks(i, data, sr)
                data = _normalize_numpy_audio(data, target_dbfs=-23.0)
                if previous_tail is not None:
                    try:
                        warnings = boundary_warnings(previous_tail, data[:1])
                        for warning in warnings:
                            print(f"[Audio QC] Chunks {i} → {i + 1}: {warning}")
                        if warnings and (quality_params or {}).get("declick_joins", False):
                            audio_parts[-1], data, changed = declick_join(audio_parts[-1], data, sr)
                            if changed:
                                print(f"[Audio QC] Chunks {i} → {i + 1}: applied 5ms edge fades")
                    except Exception as error:
                        print(f"[Audio QC] Boundary analysis unavailable: {error}")
                previous_tail = data[-1:] if item.get("no_pause", False) else None
                audio_parts.append(data)
                if i < len(chunk_items) - 1 and not item.get("no_pause", False):
                    if ai_conductor_enabled and conductor_map and i < len(conductor_map):
                        pause_ms = conductor_map[i].get("pause_after_ms", 350)
                    else:
                        pause_ms = pause_engine.get_pause_ms(
                            item["processed_text"], chunk_items[i + 1]["processed_text"]
                        )
                    shape = (int(sr * pause_ms / 1000),) + data.shape[1:]
                    audio_parts.append(np.zeros(shape, dtype="float32"))
            sf.write(tmp_path, np.concatenate(audio_parts, axis=0), sample_rate, format="WAV")

        if cancelled():
            raise _Cancelled()
        if os.path.getsize(tmp_path) == 0:
            raise RuntimeError("Audio export produced an empty file")
        published = _publish_unique(tmp_path, target_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    cleanup([item["path"] for item in chunk_items])
    return published
