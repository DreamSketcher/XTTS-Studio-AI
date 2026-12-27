import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from engine.resumable_download import DownloadControl, download_verified


@pytest.fixture
def server():
    data = bytes(range(256)) * 5000
    state = {"mode": "range", "requests": [], "cut": False, "data": data}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            data = state["data"]
            header = self.headers.get("Range")
            state["requests"].append(header)
            offset = int(header[6:-1]) if header and state["mode"] != "ignore" else 0
            if header and state["mode"] != "ignore":
                self.send_response(206)
                start = offset + 1 if state["mode"] == "bad-range" else offset
                self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(data) - offset))
            self.end_headers()
            if state["cut"]:
                self.wfile.write(data[offset : offset + 270000])
                self.wfile.flush()
                self.close_connection = True
            else:
                try:
                    self.wfile.write(data[offset:])
                except (BrokenPipeError, ConnectionResetError):
                    pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/file", data, state
    httpd.shutdown()
    thread.join()
    httpd.server_close()


def run(url, data, path, **kwargs):
    return download_verified(url, path, len(data), hashlib.sha256(data).hexdigest(), **kwargs)


def test_http_interruption_then_range_resume(server, tmp_path):
    url, data, state = server
    part = tmp_path / "file.part"
    state["cut"] = True
    with pytest.raises((EOFError, OSError)):
        run(url, data, part)
    offset = part.stat().st_size
    assert 0 < offset < len(data)
    state["cut"] = False
    run(url, data, part)
    assert state["requests"][-1] == f"bytes={offset}-"
    assert part.read_bytes() == data


def test_server_ignoring_range_restarts_instead_of_appending(server, tmp_path):
    url, data, state = server
    part = tmp_path / "file.part"
    part.write_bytes(b"not the original prefix")
    state["mode"] = "ignore"
    run(url, data, part)
    assert part.read_bytes() == data


def test_bad_range_is_rejected_without_touching_partial(server, tmp_path):
    url, data, state = server
    part = tmp_path / "file.part"
    part.write_bytes(data[:100])
    state["mode"] = "bad-range"
    with pytest.raises(RuntimeError, match="Content-Range"):
        run(url, data, part)
    assert part.read_bytes() == data[:100]


def test_wrong_digest_is_deleted_and_complete_file_is_not_executed(server, tmp_path):
    url, data, _ = server
    part = tmp_path / "file.part"
    part.write_bytes(data)
    with pytest.raises(RuntimeError, match="SHA-256"):
        download_verified(url, part, len(data), "0" * 64)
    assert not part.exists()


def test_pause_then_cancel_unblocks_worker_and_keeps_partial(server, tmp_path):
    url, data, _ = server
    part = tmp_path / "file.part"
    control = DownloadControl()
    paused = threading.Event()
    errors = []

    def progress(current, total):
        control.pause()
        paused.set()

    def worker():
        try:
            run(url, data, part, control=control, progress_cb=progress)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    assert paused.wait(5)
    control.cancel()
    thread.join(5)
    assert not thread.is_alive()
    assert isinstance(errors[0], InterruptedError)
    assert 0 < part.stat().st_size < len(data)
    run(url, data, part)
    assert part.read_bytes() == data


def test_pause_then_resume_checkpoint():
    control = DownloadControl()
    control.pause()
    done = threading.Event()
    thread = threading.Thread(target=lambda: (control.checkpoint(), done.set()))
    thread.start()
    assert not done.wait(0.05)
    control.resume()
    assert done.wait(1)
    thread.join()


def test_ignored_range_can_fall_back_without_destroying_old_partial(server, tmp_path):
    from engine.resumable_download import RangeNotSupported

    url, data, state = server
    part = tmp_path / "file.part"
    part.write_bytes(data[:100])
    state["mode"] = "ignore"
    with pytest.raises(RangeNotSupported):
        run(url, data, part, restart_if_range_ignored=False)
    assert part.read_bytes() == data[:100]


def test_ignored_range_replays_prefix_and_preserves_it_on_mismatch(server, tmp_path):
    url, data, state = server
    part = tmp_path / "file.part"
    state["mode"] = "ignore"
    part.write_bytes(data[:200000])
    replay = []
    run(
        url,
        data,
        part,
        replay_if_range_ignored=True,
        replay_cb=lambda done, total: replay.append((done, total)),
    )
    assert replay[-1] == (200000, 200000)
    assert part.read_bytes() == data
    part.write_bytes(b"bad prefix")
    with pytest.raises(RuntimeError, match="отличается"):
        run(url, data, part, replay_if_range_ignored=True)
    assert part.read_bytes() == b"bad prefix"


def test_invalid_partial_can_be_preserved(server, tmp_path):
    url, data, _ = server
    part = tmp_path / "file.part"
    part.write_bytes(data)
    with pytest.raises(RuntimeError, match="сохранён"):
        download_verified(url, part, len(data), "0" * 64, preserve_invalid=True)
    assert part.read_bytes() == data
