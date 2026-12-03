"""Rebuild the Windows x64 launcher with `pip install ziglang==0.13.0`."""

import argparse
import os
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(output):
    output = Path(output).resolve()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ziglang",
            "cc",
            "-target",
            "x86_64-windows-gnu",
            "-O2",
            "-s",
            "-municode",
            "-Wl,--subsystem,windows",
            str(ROOT / "launcher" / "launcher.c"),
            "-o",
            str(output),
            "-luser32",
            "-lkernel32",
        ],
        cwd=ROOT,
        check=True,
    )
    # COFF build time is otherwise non-deterministic. This executable is unsigned;
    # release authenticity is established through the signed update manifest.
    with output.open("r+b") as binary:
        binary.seek(0x3C)
        offset = struct.unpack("<I", binary.read(4))[0]
        binary.seek(offset)
        if binary.read(4) != b"PE\0\0":
            raise ValueError("not a PE executable")
        binary.seek(offset + 8)
        binary.write(b"\0" * 4)
    return os.fspath(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=ROOT / "XTTS Studio.exe", type=Path)
    build(parser.parse_args().output)
