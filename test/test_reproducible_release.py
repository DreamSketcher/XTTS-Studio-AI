import base64
import json
from pathlib import Path

import pytest

pytest.importorskip("cryptography", reason="release signing test dependency is not installed")
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from engine import update_signing
from tools.build_reproducible_release import build


def test_same_tree_produces_identical_archive(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("print('ok')\n", encoding="utf-8")
    from engine.release_hashing import release_sha256_file

    digest = release_sha256_file(source / "app.py", "app.py")
    manifest = tmp_path / "version.json"
    manifest.write_text(
        json.dumps({"version": "1.0.0", "files": ["app.py"], "sha256": {"app.py": digest}}),
        encoding="utf-8",
    )
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    monkeypatch.setattr(update_signing, "UPDATE_MANIFEST_PUBLIC_KEY_PEM", public)
    signature = tmp_path / "version.json.sig"
    signature.write_bytes(
        base64.b64encode(
            private.sign(update_signing.canonical_manifest_bytes(manifest.read_bytes()))
        )
    )

    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"
    assert build(source, manifest, signature, first) == build(source, manifest, signature, second)
    assert first.read_bytes() == second.read_bytes()


def test_update_archive_contains_only_manifest_payload_not_runtime(tmp_path, monkeypatch):
    import zipfile

    source = tmp_path / "source"
    source.mkdir()
    (source / "gui.py").write_text("print('hello')\n", encoding="utf-8")
    runtime = source / "python" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "python.exe").write_bytes(b"runtime fixture")
    from engine.release_hashing import release_sha256_file

    manifest = tmp_path / "version.json"
    manifest.write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "files": ["gui.py"],
                "sha256": {"gui.py": release_sha256_file(source / "gui.py", "gui.py")},
            }
        ),
        encoding="utf-8",
    )
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    monkeypatch.setattr(update_signing, "UPDATE_MANIFEST_PUBLIC_KEY_PEM", public)
    signature = tmp_path / "version.json.sig"
    signature.write_bytes(
        base64.b64encode(
            private.sign(update_signing.canonical_manifest_bytes(manifest.read_bytes()))
        )
    )
    archive = tmp_path / "XTTS-Studio-update.zip"
    build(source, manifest, signature, archive)
    with zipfile.ZipFile(archive) as zipped:
        assert "gui.py" in zipped.namelist()
        assert "python/runtime/python.exe" not in zipped.namelist()


def test_release_metadata_signs_update_url_and_archive_digest(tmp_path, monkeypatch):
    import hashlib
    from tools.inject_archive_metadata import DEFAULT_ARCHIVE_URL, inject

    monkeypatch.chdir(tmp_path)
    payload = tmp_path / "gui.py"
    payload.write_text("print('ok')\n", encoding="utf-8")
    archive = tmp_path / "XTTS-Studio-update.zip"
    archive.write_bytes(b"test archive")
    manifest = tmp_path / "version.json"
    manifest.write_text(json.dumps({"version": "1.0.0", "files": ["gui.py"]}))
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    monkeypatch.setattr(update_signing, "UPDATE_MANIFEST_PUBLIC_KEY_PEM", public)
    signature = tmp_path / "version.json.sig"
    checksums = tmp_path / "checksums.txt"
    inject(archive, manifest, signature, checksums, DEFAULT_ARCHIVE_URL, pem)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["archive_url"] == DEFAULT_ARCHIVE_URL
    assert data["archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert "XTTS-Studio-update.zip" in checksums.read_text(encoding="utf-8")
    update_signing.verify_manifest_signature(manifest.read_bytes(), signature.read_bytes())
