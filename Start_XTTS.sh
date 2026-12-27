#!/bin/sh
# Source checkout launcher for Linux/macOS. Does not install system packages.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
cd "$ROOT"
PYTHON=${XTTS_PYTHON:-python3.11}
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    printf '%s\n' 'Python 3.11 not found. Install Python 3.11 with pip and tkinter, or set XTTS_PYTHON.' >&2
    exit 1
fi
if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
    printf '%s\n' 'XTTS Studio source setup requires Python 3.11.' >&2
    exit 1
fi
if ! "$PYTHON" -c 'import tkinter'; then
    printf '%s\n' 'Python tkinter is missing. Install the tkinter package for this Python installation.' >&2
    exit 1
fi
if ! "$PYTHON" -m pip --version >/dev/null 2>&1; then
    printf '%s\n' 'Python pip is missing. Install pip for Python 3.11.' >&2
    exit 1
fi
if [ ! -x "$ROOT/ffmpeg/bin/ffmpeg" ] || [ ! -x "$ROOT/ffmpeg/bin/ffprobe" ]; then
    if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
        printf '%s\n' 'Warning: FFmpeg/ffprobe not found. Some audio features will not work until installed.' >&2
    fi
fi
exec "$PYTHON" -u "$ROOT/gui.py" "$@"
