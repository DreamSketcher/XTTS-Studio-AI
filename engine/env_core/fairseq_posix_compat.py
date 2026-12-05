"""Narrow compatibility fix for unmodified fairseq 0.12.2 under Python 3.11.

The original POSIX release contains dataclass instances as defaults, rejected
by Python 3.11. Only the two exact upstream source files are accepted; this
never modifies Python's dataclasses globally or arbitrary installed code.
"""

import hashlib
import os
import tempfile
from pathlib import Path

_CONFIG_NAMES = (
    "CommonConfig",
    "CommonEvalConfig",
    "DistributedTrainingConfig",
    "DatasetConfig",
    "OptimizationConfig",
    "CheckpointConfig",
    "FairseqBMUFConfig",
    "GenerationConfig",
    "EvalLMConfig",
    "InteractiveConfig",
    "EMAConfig",
)
_TRANSFORMER_NAMES = ("EncDecBaseConfig", "DecoderConfig")


def _pairs(names):
    return tuple(
        (f"= {name}()".encode(), f"= field(default_factory={name})".encode()) for name in names
    )


# SHA-256 values refer to the two files from the PyPI fairseq-0.12.2 source
# release and the exact result of the transformations, respectively.
_PATCHES = {
    "dataclass/configs.py": (
        "3bad79013565db4477ed859ce9778397588c9efaeb7eaaecee1911cc7409dde2",
        "9215fade9365eb5b86d669bd2dce0be950a00fd5d2870c6da1e7f38ab253e788",
        _pairs(_CONFIG_NAMES),
    ),
    "models/transformer/transformer_config.py": (
        "2a8c6eab00c3ac2d03896970ef13c68bf5b0ce454d756dfa04f7211b22fcb0be",
        "c61dba2f0d04c1b76a37e5d326d8e85fc090667808fed9adc5c0c20d94b385a7",
        _pairs(_TRANSFORMER_NAMES)
        + ((b"field(default=QuantNoiseConfig())", b"field(default_factory=QuantNoiseConfig)"),),
    ),
}


def patch_fairseq(site_packages):
    """Patch a staged install, failing closed on unexpected bytes or symlinks."""
    root = Path(site_packages) / "fairseq"
    pending = []
    for relative, (original_hash, patched_hash, replacements) in _PATCHES.items():
        path = root / relative
        components = [
            root,
            *[root / parent for parent in reversed(Path(relative).parents) if str(parent) != "."],
            path,
        ]
        if any(node.is_symlink() for node in components):
            raise RuntimeError(f"Небезопасная символьная ссылка fairseq: {path}")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest == patched_hash:
            continue
        if digest != original_hash:
            raise RuntimeError(f"Неизвестная версия fairseq: {path}; SHA-256 {digest}")
        for old, new in replacements:
            if data.count(old) != 1:
                raise RuntimeError(f"Неожиданный исходный код fairseq: {path}")
            data = data.replace(old, new, 1)
        if hashlib.sha256(data).hexdigest() != patched_hash:
            raise RuntimeError(f"Неожиданный результат исправления fairseq: {path}")
        pending.append((path, data))
    for path, data in pending:
        fd, name = tempfile.mkstemp(prefix=".fairseq-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    return len(pending)
