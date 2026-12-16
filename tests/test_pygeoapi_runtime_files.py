"""The pygeoapi runtime files are replaced atomically (BDMS-1612).

Every gunicorn worker rewrites /tmp/pygeoapi/pygeoapi-config.yml and the
OpenAPI file at startup and reads them back. With a truncate-then-write, a
worker could read an empty file, fail to boot (``'NoneType' object has no
attribute 'get'``), and take the whole server down with it.
"""

import stat
import threading

import pytest

from core.pygeoapi import _write_atomic

CONTENT = "server:\n  url: http://example.invalid\n" + "# padding\n" * 5000


def test_readers_never_see_a_partial_file(tmp_path):
    path = tmp_path / "pygeoapi-config.yml"
    _write_atomic(path, CONTENT, 0o600)
    stop = threading.Event()
    bad_reads = []

    def writer():
        while not stop.is_set():
            _write_atomic(path, CONTENT, 0o600)

    def reader():
        for _ in range(3000):
            text = path.read_text(encoding="utf-8")
            if text != CONTENT:
                bad_reads.append(len(text))

    threads = [threading.Thread(target=writer) for _ in range(2)]
    for t in threads:
        t.start()
    try:
        reader()
    finally:
        stop.set()
        for t in threads:
            t.join()

    assert not bad_reads, f"{len(bad_reads)} partial reads, sizes {bad_reads[:5]}"


def test_sets_mode_and_leaves_no_temporary_files(tmp_path):
    path = tmp_path / "pygeoapi-config.yml"
    path.write_text("old", encoding="utf-8")

    _write_atomic(path, "new", 0o600)

    assert path.read_text(encoding="utf-8") == "new"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["pygeoapi-config.yml"]


def test_failed_replace_keeps_old_file_and_removes_temporary(tmp_path, monkeypatch):
    path = tmp_path / "pygeoapi-config.yml"
    path.write_text("old", encoding="utf-8")

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("core.pygeoapi.os.replace", fail_replace)
    with pytest.raises(OSError, match="disk full"):
        _write_atomic(path, "new", 0o600)

    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["pygeoapi-config.yml"]


def test_failed_write_keeps_old_file_and_removes_temporary(tmp_path):
    path = tmp_path / "pygeoapi-config.yml"
    path.write_text("old", encoding="utf-8")

    with pytest.raises(TypeError):
        _write_atomic(path, b"not text", 0o600)  # type: ignore[arg-type]

    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["pygeoapi-config.yml"]
