"""Rebuild version.json payload from the current project tree.

Only application/runtime payload is included. Tests, developer tools, GitHub
workflows, user data, models, caches, and self-generated release metadata are
excluded.
"""

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "json" / "version.json"

ROOT_FILES = {
    ".gitattributes",
    ".pre-commit-config.yaml",
    "XTTS_DIAG.bat",
    "Start_XTTS.bat",
    "bootstrap_runtime.ps1",
    "XTTS Studio.exe",
    "generate_version_manifest.py",
    "gui.py",
    "i18n.py",
    "icon.ico",
    "images/xtts-icon.png",
    "pyproject.toml",
    "requirements.txt",
    "update_manifest_public.pem",
}
# Documentation lives under docs/ after the structure refactor. Keep the old
# root names for a transition period so a mixed tree still rebuilds cleanly.
DOCS_ROOT_LEGACY = {
    "DOCUMENTATION.EN.md",
    "DOCUMENTATION.RU.md",
    "PRIVACY.md",
    "SECURITY.md",
    "SECURITY_BASELINE.md",
    "demo_video_storyboard_template.html",
}
SELF_GENERATED = {
    "version.json",
    "version.json.sig",
    "json/version.json",
    "json/version.json.sig",
    "checksums.txt",
}
# User-specific runtime state must never be distributed as application payload.
USER_DATA = {"json/cpml_consent.json"}


def git_paths() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def included(relative: str) -> bool:
    path = relative.replace("\\", "/")
    if path in SELF_GENERATED or path in USER_DATA:
        return False
    if path in ROOT_FILES or path in DOCS_ROOT_LEGACY:
        return True
    if path.startswith("docs/") and not path.endswith("/"):
        return True
    if path.startswith("engine/") and path.endswith(".py"):
        return True
    if path.startswith("json/") and path.endswith(".json"):
        return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if current payload files are missing from the manifest",
    )
    args = parser.parse_args()
    if not MANIFEST.is_file():
        raise SystemExit(f"Missing {MANIFEST}")
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    old = list(data.get("files", []))
    files = sorted(
        path for path in git_paths() if included(path) and (ROOT / Path(*path.split("/"))).is_file()
    )
    if args.check:
        missing = sorted(set(files) - set(old))
        if missing:
            raise SystemExit("Файлы отсутствуют в подписываемом манифесте: " + ", ".join(missing))
        print("Все файлы payload присутствуют в манифесте.")
        return
    data["files"] = files
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    added = sorted(set(files) - set(old))
    removed = sorted(set(old) - set(files))
    print("Список полностью пересобран по текущему состоянию проекта.")
    print(f"Файлов в списке: {len(files)}")
    if added:
        print("Добавлены:")
        for path in added:
            print(f"  + {path}")
    if removed:
        print("Убраны:")
        for path in removed:
            print(f"  - {path}")
    if not added and not removed:
        print("Изменений нет — список совпадает с прошлым запуском.")


if __name__ == "__main__":
    main()
