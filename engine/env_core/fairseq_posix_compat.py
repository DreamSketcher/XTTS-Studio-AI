"""Narrow compatibility fix for unmodified fairseq 0.12.2 under Python 3.11.

The original POSIX release contains dataclass instances as defaults, rejected
by Python 3.11. Only the exact upstream source files are accepted; this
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


# SHA-256 values refer to files from the PyPI fairseq-0.12.2 source
# release and the exact result of the transformations, respectively.
_PATCHES = {
    "dataclass/configs.py": (
        "3bad79013565db4477ed859ce9778397588c9efaeb7eaaecee1911cc7409dde2",
        "9a8dd3bb76891db4ebc42fad1fe02fce412605135873eb695604242efde12bce",
        _pairs(_CONFIG_NAMES) + ((b"metadata={help:", b'metadata={"help":'),),
    ),
    "dataclass/initialize.py": (
        "35bb8e50614902ad385e467fba4e251c7c5203fbd34398c1974a416c4ddc72d8",
        "49163cc129e6c792080ab3b50096cf711edd7eb5d86c5e86c20a66dc2a26be02",
        (
            (
                b"import logging\n",
                b"import logging\nfrom dataclasses import MISSING as DATACLASS_MISSING\n",
            ),
            (
                b"        v = FairseqConfig.__dataclass_fields__[k].default\n",
                b"        config_field = FairseqConfig.__dataclass_fields__[k]\n"
                b"        v = config_field.default\n"
                b"        if v is DATACLASS_MISSING and config_field.default_factory is not DATACLASS_MISSING:\n"
                b"            v = config_field.default_factory()\n",
            ),
        ),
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
