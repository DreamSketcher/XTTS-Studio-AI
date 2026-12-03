"""Fetch the real pinned XTTS weights on Windows and verify the download path.

The job performs no synthesis and does not commit or publish the checkpoint.
"""

import hashlib
import os
import sys
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from engine import xtts_engine as xe

if sys.platform != "win32":
    raise RuntimeError("Requires Windows")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

if len(sys.argv) == 3 and sys.argv[1] == "--interrupt":
    xe.ENGINE_DIR = sys.argv[2]
    cancelled = {"cancelled": False}

    def interrupt_after_first_blocks(evt):
        if evt.get("file") == "model.pth" and evt.get("file_done", 0) >= 4 * 1024 * 1024:
            cancelled["cancelled"] = True

    outcome = xe.download_engine(progress_cb=interrupt_after_first_blocks, cancelled_cb=cancelled)
    assert outcome["cancelled"], outcome
    partial = Path(xe.ENGINE_DIR) / "model.pth.part"
    assert 4 * 1024 * 1024 <= partial.stat().st_size < 1867929118
    print("SAVED_PARTIAL_BYTES", partial.stat().st_size, flush=True)
    sys.exit(0)

entry = next(item for item in xe.ENGINE_FILES if item["name"] == "model.pth")
raw_base = f"https://huggingface.co/coqui/XTTS-v2/raw/{xe.ENGINE_REVISION}/"
with urllib.request.urlopen(raw_base + "model.pth", timeout=30) as response:
    pointer = response.read(1000).decode("ascii")
assert f"oid sha256:{entry['sha256']}" in pointer and f"size {entry['size']}" in pointer
with urllib.request.urlopen(raw_base + "hash.md5", timeout=30) as response:
    marker = response.read(100).decode("ascii").strip()
assert marker == xe.OFFICIAL_MODEL_MARKER

with tempfile.TemporaryDirectory(prefix="xtts-model-ci-", dir=Path.cwd()) as directory:
    xe.ENGINE_DIR = directory
    last = [0.0]

    def report(event):
        now = time.monotonic()
        if now - last[0] >= 10 or event.get("stage") == "verify":
            print(event, flush=True)
            last[0] = now

    # Interrupt in a separate process, then resume the same partial in this one.
    subprocess.run([sys.executable, __file__, "--interrupt", directory], check=True, timeout=180)
    partial = Path(directory) / "model.pth.part"
    saved = partial.stat().st_size
    original_open_for_resume = xe._open_url
    observed = []

    def observe_range(url, offset=0, timeout=30):
        response = original_open_for_resume(url, offset=offset, timeout=timeout)
        observed.append((url, offset, getattr(response, "status", None)))
        print("RESUME_RESPONSE", offset, getattr(response, "status", None), flush=True)
        return response

    xe._open_url = observe_range
    xe._download_one(entry, 0, report, None, 1, 1)
    assert observed and observed[0][1] == saved, observed
    assert observed[0][2] == 206, "The primary source did not support HTTP Range"
    xe._open_url = original_open_for_resume
    model = Path(directory) / "model.pth"
    assert xe.verify_engine_file(str(model), entry) == (True, "ok")
    # Diagnostic cross-check only. SHA-256, not this MD5, protects the file.
    md5 = hashlib.md5()
    with model.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            md5.update(block)
    print("MODEL_MD5", md5.hexdigest(), "VERSION_MARKER", marker, flush=True)
    assert md5.hexdigest() == "4736c072db0c929ca6be932680d0d406"
    assert md5.hexdigest() != marker
    model.replace(str(model) + ".part")
    original_open = xe._open_url
    xe._open_url = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("unexpected network")
    )
    xe._download_one(entry, 0, report, None, 1, 1)
    assert model.exists() and not os.path.exists(str(model) + ".part")

    def open_other_files(url, offset=0, timeout=30):
        if url.endswith("/model.pth"):
            raise AssertionError("verified model must not be downloaded twice")
        print("Opening", url, "offset", offset, flush=True)
        return original_open(url, offset=offset, timeout=12)

    # CI surfaces a slow/unreachable mirror promptly; production keeps retries.
    xe._MAX_RETRIES = 1
    xe._open_url = open_other_files
    result = xe.download_engine(progress_cb=report)
    assert result["ok"], result
    assert xe.engine_status(deep=True)["state"] == "ok"
    print("REAL_XTTS_MODEL_WINDOWS_OK", flush=True)
