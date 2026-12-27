"""Fail-closed, narrowly scoped fairseq compatibility patch."""

import hashlib

import pytest

from engine.env_core import fairseq_posix_compat as compat


def digest(data):
    return hashlib.sha256(data).hexdigest()


def test_patch_is_verified_and_idempotent(tmp_path, monkeypatch):
    original = b"class Fake:\n    value: Foo = Foo()\n"
    patched = b"class Fake:\n    value: Foo = field(default_factory=Foo)\n"
    path = tmp_path / "fairseq" / "example.py"
    path.parent.mkdir()
    path.write_bytes(original)
    monkeypatch.setattr(
        compat,
        "_PATCHES",
        {
            "example.py": (
                digest(original),
                digest(patched),
                ((b"= Foo()", b"= field(default_factory=Foo)"),),
            )
        },
    )
    assert compat.patch_fairseq(tmp_path) == 1
    assert path.read_bytes() == patched
    assert compat.patch_fairseq(tmp_path) == 0


def test_unknown_file_fails_before_modifying_anything(tmp_path, monkeypatch):
    root = tmp_path / "fairseq"
    root.mkdir()
    (root / "first.py").write_bytes(b"old")
    (root / "second.py").write_bytes(b"unexpected")
    spec = (digest(b"old"), digest(b"new"), ((b"old", b"new"),))
    monkeypatch.setattr(compat, "_PATCHES", {"first.py": spec, "second.py": spec})
    with pytest.raises(RuntimeError, match="Неизвестная версия"):
        compat.patch_fairseq(tmp_path)
    assert (root / "first.py").read_bytes() == b"old"
    assert (root / "second.py").read_bytes() == b"unexpected"


def test_rejects_symlink(tmp_path, monkeypatch):
    root = tmp_path / "fairseq"
    root.mkdir()
    other = tmp_path / "other.py"
    other.write_bytes(b"old")
    try:
        (root / "first.py").symlink_to(other)
    except OSError:
        pytest.skip("symlinks unavailable")
    spec = (digest(b"old"), digest(b"new"), ((b"old", b"new"),))
    monkeypatch.setattr(compat, "_PATCHES", {"first.py": spec})
    with pytest.raises(RuntimeError, match="ссылка"):
        compat.patch_fairseq(tmp_path)
    assert other.read_bytes() == b"old"


def test_real_fairseq_metadata_key_does_not_depend_on_site_builtin():
    _, _, replacements = compat._PATCHES["dataclass/configs.py"]
    assert (b"metadata={help:", b'metadata={"help":') in replacements
    # `help` is installed by site; isolated Python starts with -S.
    source = b'entry = dict(metadata={help: "description"})'
    for old, new in replacements:
        source = source.replace(old, new)
    namespace = {"__builtins__": {"dict": dict}}
    exec(source, namespace)
    assert namespace["entry"]["metadata"] == {"help": "description"}
