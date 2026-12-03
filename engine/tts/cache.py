"""Content-addressed cache for generated speech chunks."""

import hashlib
import json
import os
import tempfile
from functools import lru_cache


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=16)
def _fingerprint_model_files(file_states):
    parts = [(os.path.basename(path), file_sha256(path)) for path, *_ in file_states]
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def model_fingerprint(model_dir: str) -> str:
    """Hash model files once per observed file version, not once per chunk/job."""
    files = ("model.pth", "config.json", "vocab.json", "speakers_xtts.pth")
    states = []
    for name in files:
        path = os.path.abspath(os.path.join(model_dir, name))
        stat = os.stat(path)
        states.append((path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino))
    return _fingerprint_model_files(tuple(states))


def _chunk_cache_key(
    chunk: str,
    lang: str,
    preset: dict,
    speed: float,
    ref_path: str = "",
    conductor_active: bool = False,
    *,
    reference_hash: str = "",
    model_hash: str = "",
    language_split: bool = False,
    qc_enabled: bool = True,
) -> str:
    # The caller supplies the final spoken text and content hashes. The v7
    # namespace deliberately invalidates older path-based cache entries.
    payload = {
        "version": 7,
        "text": chunk,
        "language": lang,
        "preset": preset,
        "speed": speed,
        "reference": reference_hash or (file_sha256(ref_path) if ref_path else ""),
        "model": model_hash,
        "conductor": conductor_active,
        "language_split": language_split,
        "qc": qc_enabled,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _chunk_cache_path(output_dir: str, key: str) -> str:
    cache_dir = os.path.join(output_dir, "_cache")
    os.makedirs(cache_dir, exist_ok=True)
    return os.path.join(cache_dir, f"{key}.wav")


def _chunk_cache_get(output_dir: str, key: str):
    path = _chunk_cache_path(output_dir, key)
    if not os.path.isfile(path):
        return None
    try:
        import numpy as np
        import soundfile as sf

        audio, sample_rate = sf.read(path, dtype="float32")
        if (
            sample_rate != 24000
            or audio.size == 0
            or len(audio) < sample_rate * 0.05
            or not np.isfinite(audio).all()
        ):
            raise ValueError("invalid cached audio")
    except Exception as exc:
        print(f"[CACHE] Invalid entry, regenerating: {exc}")
        return None
    print(f"[CACHE] Hit: {key[:8]}...")
    return path


def _chunk_cache_set(output_dir: str, key: str, wav_path: str):
    dst = _chunk_cache_path(output_dir, key)
    tmp = None
    try:
        import shutil

        fd, tmp = tempfile.mkstemp(prefix=".chunk-", suffix=".tmp", dir=os.path.dirname(dst))
        os.close(fd)
        shutil.copyfile(wav_path, tmp)
        os.replace(tmp, dst)
        tmp = None
    except Exception as exc:
        print(f"[CACHE] Save failed: {exc}")
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
