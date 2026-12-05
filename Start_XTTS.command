#!/bin/sh
# macOS Finder entry point. Install Python and FFmpeg separately; no silent downloads.
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec "$ROOT/Start_XTTS.sh" "$@"
