import ast
from pathlib import Path
from unittest.mock import MagicMock


def test_progress_timer_is_stopped_before_root_destroyed():
    tree = ast.parse(Path("gui.py").read_text(encoding="utf-8"))
    function = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_destroy_progress_window"
    )
    namespace = {}
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            "gui.py",
            "exec",
        ),
        namespace,
    )
    parent = MagicMock()
    root, progress = MagicMock(), MagicMock()
    parent.attach_mock(progress.stop, "stop")
    parent.attach_mock(root.destroy, "destroy")
    namespace[function.name](root, progress)
    assert [entry[0] for entry in parent.mock_calls] == ["stop", "destroy"]


def test_progress_timer_still_destroys_root_if_stop_fails():
    tree = ast.parse(Path("gui.py").read_text(encoding="utf-8"))
    function = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_destroy_progress_window"
    )
    namespace = {}
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            "gui.py",
            "exec",
        ),
        namespace,
    )
    root, progress = MagicMock(), MagicMock()
    progress.stop.side_effect = RuntimeError("already stopped")
    try:
        namespace[function.name](root, progress)
    except RuntimeError:
        pass
    root.destroy.assert_called_once()


def test_stdio_handles_non_encodable_progress_text():
    import io

    tree = ast.parse(Path("gui.py").read_text(encoding="utf-8"))
    function = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_configure_stdio"
    )
    output = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    fake_sys = type("FakeSys", (), {"stdout": output, "stderr": None})()
    namespace = {"sys": fake_sys}
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            "gui.py",
            "exec",
        ),
        namespace,
    )
    namespace[function.name]()
    print("Установка 🛠", file=output)
    output.flush()
    assert b"\\u" in output.buffer.getvalue()


def test_real_ttk_timer_is_cancelled_before_destroy_on_windows():
    import os
    import pytest

    if os.name != "nt":
        pytest.skip("requires Windows Tk desktop")
    import tkinter as tk
    from tkinter import ttk

    tree = ast.parse(Path("gui.py").read_text(encoding="utf-8"))
    function = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "_destroy_progress_window"
    )
    namespace = {}
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])),
            "gui.py",
            "exec",
        ),
        namespace,
    )
    root = tk.Tk()
    bar = ttk.Progressbar(root, mode="indeterminate")
    bar.pack()
    bar.start(10)
    assert root.tk.call("after", "info")

    class TrackingRoot:
        def destroy(self):
            assert not root.tk.call("after", "info")
            root.destroy()

    namespace[function.name](TrackingRoot(), bar)
