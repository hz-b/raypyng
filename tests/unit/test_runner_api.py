from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from raypyng import config
from raypyng.errors import RayPyError, TimeoutError
import raypyng.runner as runner_module
from raypyng.runner import RayUIAPI
from raypyng.runner import RayUIRunner


class FakeRunner:
    def __init__(self, lines=(), payload=b""):
        self.isrunning = True
        self.lines = iter(lines)
        self.payload = payload
        self.writes = []
        self._process = SimpleNamespace(
            stdin=SimpleNamespace(write=self._write_bytes, flush=lambda: None)
        )
        self._auto_flush = True

    def _write(self, cmd):
        self.writes.append(cmd)

    def _write_bytes(self, payload):
        self.writes.append(payload)

    def _readline_with_timeout(self, timeout=None):
        return next(self.lines, None)

    def _readexactly_with_timeout(self, size, timeout=None):
        data = self.payload[:size]
        self.payload = self.payload[size:]
        return data


def test_runner_accepts_windows_executable_without_x_bit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    exe_path = tmp_path / "rayui.exe"
    exe_path.write_text("", encoding="utf8")

    monkeypatch.setattr(config, "opsys", "Windows")
    monkeypatch.setattr(runner_module.os, "access", lambda *_args: False)

    runner = RayUIRunner(ray_path=str(tmp_path), ray_binary="rayui.exe")

    assert runner._full_path == str(exe_path)


def test_runner_detects_windows_install_dir(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "opsys", "Windows")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\tester\AppData\Local")
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    monkeypatch.setenv("ProgramFiles(x86)", r"C:\Program Files (x86)")
    monkeypatch.setattr(runner_module.os.path, "expanduser", lambda path: path)

    existing_dirs = {
        r"C:\Users\tester\AppData\Local\Programs\RAY-UI",
    }
    existing_files = {
        r"C:\Users\tester\AppData\Local\Programs\RAY-UI\rayui.exe",
    }

    def normalize(path):
        return path.replace("/", "\\")

    monkeypatch.setattr(runner_module.os.path, "isdir", lambda path: normalize(path) in existing_dirs)
    monkeypatch.setattr(runner_module.os.path, "isfile", lambda path: normalize(path) in existing_files)
    monkeypatch.setattr(runner_module.os, "access", lambda *_args: True)

    runner = object.__new__(RayUIRunner)
    runner._platform = "Windows"
    runner._binary = "rayui.exe"

    detected = runner._RayUIRunner__detect_ray_path()

    assert detected.replace("/", "\\") == r"C:\Users\tester\AppData\Local\Programs\RAY-UI"


def test_runner_windows_hide_sets_hidden_creation_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    exe_path = tmp_path / "rayui.exe"
    exe_path.write_text("", encoding="utf8")

    monkeypatch.setattr(config, "opsys", "Windows")
    monkeypatch.setattr(runner_module.os, "access", lambda *_args: True)
    monkeypatch.setattr(
        runner_module.subprocess,
        "STARTUPINFO",
        type("STARTUPINFO", (), {"__init__": lambda self: setattr(self, "dwFlags", 0)}),
        raising=False,
    )
    monkeypatch.setattr(runner_module.subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    monkeypatch.setattr(runner_module.subprocess, "SW_HIDE", 0, raising=False)
    monkeypatch.setattr(runner_module.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)

    runner = RayUIRunner(ray_path=str(tmp_path), ray_binary="rayui.exe", hide=True)

    assert runner._hide == []
    create_no_window = getattr(runner_module.subprocess, "CREATE_NO_WINDOW", 0)
    assert runner._creationflags & create_no_window == create_no_window
    assert runner._startupinfo is not None


def test_runner_linux_hide_uses_xvfb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    exe_path = tmp_path / "rayui.sh"
    exe_path.write_text("", encoding="utf8")

    monkeypatch.setattr(config, "opsys", "Linux")
    monkeypatch.setattr(runner_module.os, "access", lambda *_args: True)
    monkeypatch.setattr(runner_module.shutil, "which", lambda name: "/usr/bin/xvfb-run")

    runner = RayUIRunner(ray_path=str(tmp_path), ray_binary="rayui.sh", hide=True)

    assert runner._hide == ["/usr/bin/xvfb-run", "--auto-servernum", "--server-num=3000"]


def test_runner_macos_hide_does_not_wrap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    exe_path = tmp_path / "Ray-UI"
    exe_path.write_text("", encoding="utf8")

    monkeypatch.setattr(config, "opsys", "Darwin")
    monkeypatch.setattr(runner_module.os, "access", lambda *_args: True)

    runner = RayUIRunner(ray_path=str(tmp_path), ray_binary="Ray-UI", hide=True)

    assert runner._hide == []


def test_runner_readline_and_readexactly_use_shared_buffer():
    runner = object.__new__(RayUIRunner)
    runner._process = SimpleNamespace()
    runner._verbose = False
    runner._stdout_buffer = bytearray(b"trace success\n1234")
    runner._stdout_eof = False
    runner._stdout_condition = __import__("threading").Condition()

    assert runner._readline_with_timeout(timeout=0.01) == "trace success"
    assert runner._readexactly_with_timeout(4, timeout=0.01) == b"1234"


def test_api_export_transcript_with_intermediate_path_succeeds():
    api = RayUIAPI(
        FakeRunner(
            [
                "export",
                "export path: C:\\temp\\raypyng_raw_export_probe",
                "export success",
            ]
        )
    )

    assert api.export("Dipole", "RawRaysOutgoing", r"C:\temp\out", "single_") is True


def test_api_export_failed_reply_returns_false():
    api = RayUIAPI(FakeRunner(["export", "export failed (path does not exist)"]))

    assert api.export("Dipole", "RawRaysOutgoing", r"C:\temp\out", "single_") is False


def _timing_out_api(runner=None):
    """RayUIAPI whose export ack always times out, with fast fallback polling."""
    api = RayUIAPI(runner if runner is not None else FakeRunner())
    api._export_poll_interval = 0.0
    api._export_stable_polls = 3
    api._export_min_wait = 0.05
    return api


def _raise_timeout(*_args, **_kwargs):
    raise TimeoutError("ack timeout")


def test_api_export_incoming_accepts_written_file_when_ack_times_out(tmp_path, monkeypatch):
    raw = tmp_path / "0_ExitSlit-RawRaysIncoming.csv"
    raw.write_text("raw export", encoding="utf-8")
    api = _timing_out_api()

    monkeypatch.setattr(api, "_cmd_io", _raise_timeout)

    assert api.export("ExitSlit", "RawRaysIncoming", str(tmp_path), "0_") is True


def test_api_export_incoming_waits_until_file_stops_growing(tmp_path, monkeypatch):
    """A file that still grows is not complete, however long it already is.

    RAY-UI creates the CSV and then streams rays into it; accepting it on
    existence alone hands a truncated file to postprocessing.
    """
    import time as _time

    raw = tmp_path / "0_ExitSlit-RawRaysIncoming.csv"
    raw.write_bytes(b"start")
    api = _timing_out_api()
    monkeypatch.setattr(api, "_cmd_io", _raise_timeout)

    polls = {"n": 0}

    def grow_then_settle(_duration):
        # Simulate RAY-UI still writing for the first few polls.
        polls["n"] += 1
        if polls["n"] <= 6:
            with open(raw, "ab") as fh:
                fh.write(b"more rays\n")

    monkeypatch.setattr(_time, "sleep", grow_then_settle)

    assert api.export("ExitSlit", "RawRaysIncoming", str(tmp_path), "0_") is True
    # It must have kept polling past the growth phase rather than returning at once.
    assert polls["n"] > 6


def test_api_export_incoming_growth_pushes_the_deadline(tmp_path, monkeypatch):
    """Sustained growth must extend the wait, not expire it.

    _export_min_wait is tiny here, so a deadline that ignored growth would fire
    long before the file settles.
    """
    import time as _time

    raw = tmp_path / "0_ExitSlit-RawRaysIncoming.csv"
    raw.write_bytes(b"start")
    api = _timing_out_api()
    monkeypatch.setattr(api, "_cmd_io", _raise_timeout)

    polls = {"n": 0}

    def grow_a_long_time(_duration):
        polls["n"] += 1
        if polls["n"] <= 40:
            with open(raw, "ab") as fh:
                fh.write(b"more rays\n")

    monkeypatch.setattr(_time, "sleep", grow_a_long_time)

    assert api.export("ExitSlit", "RawRaysIncoming", str(tmp_path), "0_") is True
    assert polls["n"] > 40


def test_api_export_incoming_rejects_empty_file(tmp_path, monkeypatch):
    """A created-but-empty export is never accepted as complete."""
    (tmp_path / "0_ExitSlit-RawRaysIncoming.csv").write_bytes(b"")
    api = _timing_out_api()
    monkeypatch.setattr(api, "_cmd_io", _raise_timeout)
    monkeypatch.setattr(runner_module.time, "sleep", lambda _d: None)

    with pytest.raises(TimeoutError):
        api.export("ExitSlit", "RawRaysIncoming", str(tmp_path), "0_")


def test_api_export_drains_late_ack_already_buffered(tmp_path, monkeypatch):
    """If the ack landed while we were polling, consume it instead of deferring."""
    (tmp_path / "0_ExitSlit-RawRaysIncoming.csv").write_text("rays", encoding="utf-8")
    runner = FakeRunner(["export", "export success"])
    api = _timing_out_api(runner)
    monkeypatch.setattr(api, "_cmd_io", _raise_timeout)
    monkeypatch.setattr(runner_module.time, "sleep", lambda _d: None)

    assert api.export("ExitSlit", "RawRaysIncoming", str(tmp_path), "0_") is True
    # Consumed now, so nothing is left to confuse a later command.
    assert api._stale_replies.get("export", 0) == 0
    assert next(runner.lines, None) is None


def test_api_second_export_does_not_consume_the_stale_ack(tmp_path, monkeypatch):
    """A late ack must not be mistaken for the next export's reply.

    _wait_for_cmd_io skips lines until one equals the command name, then returns
    on the first status line -- so without stale-reply tracking the second export
    returns success having never actually run.
    """
    (tmp_path / "0_ExitSlit-RawRaysIncoming.csv").write_text("rays", encoding="utf-8")

    class GatedRunner(FakeRunner):
        """Withholds output until released, so the ack arrives after the drain."""

        released = False

        def _readline_with_timeout(self, timeout=None):
            if not self.released:
                return None
            return next(self.lines, None)

    # The first export's reply arrives only later, followed by the second's own.
    runner = GatedRunner(["export", "export success", "export", "export success"])
    api = _timing_out_api(runner)
    api._export_drain_timeout = 0.01
    monkeypatch.setattr(runner_module.time, "sleep", lambda _d: None)

    # First export: ack times out, file is on disk, reply still in flight.
    monkeypatch.setattr(api, "_cmd_io", _raise_timeout)
    assert api.export("ExitSlit", "RawRaysIncoming", str(tmp_path), "0_") is True
    monkeypatch.undo()
    assert api._stale_replies.get("export") == 1

    # RAY-UI finally emits the first export's reply, then the second export's.
    runner.released = True

    # Second export runs for real and must wait for its OWN terminal line.
    assert api.export("Detector", "RawRaysOutgoing", str(tmp_path), "0_") is True
    assert next(runner.lines, None) is None, "stale reply was consumed as the real one"
    assert api._stale_replies.get("export", 0) == 0


def test_api_trace_preserves_elapsed_lines_and_marks_simulation_done():
    seen = []
    api = RayUIAPI(FakeRunner(["trace", "elapsedMs=120,elapsed=00s", "trace success"]))

    assert api.trace(analyze=False, cbNewLine=seen.append) is True
    assert seen == ["elapsedMs=120,elapsed=00s"]
    assert api._simulation_done is True


def test_api_results_parses_multi_line_success():
    api = RayUIAPI(FakeRunner(["results", "value=1,unit=mm", "results success"]))

    assert api.results("Detector") == ["value=1", "unit=mm"]


def test_api_loadstream_writes_command_and_bytes():
    runner = FakeRunner(["loadstream", "loadstream success"])
    api = RayUIAPI(runner)

    assert api.loadstream("<xml />", base_path=r"C:\tmp\base") is True
    assert runner.writes[0] == 'loadstream 7 --base "C:\\\\tmp\\\\base"'
    assert runner.writes[1] == b"<xml />"


def test_api_rawdata_reads_binary_payload():
    payload = b"0123456789"
    api = RayUIAPI(FakeRunner(["rawdata", "rawdata success", "10"], payload=payload))

    assert api.rawdata("Detector", "RawRaysOutgoing") == payload


def test_api_single_reply_commands_quote_paths_and_values():
    runner = FakeRunner(["getconfig", "foo"])
    api = RayUIAPI(runner)

    assert api.getconfig("key with space") == "foo"
    assert runner.writes[0] == 'getconfig "key with space"'


def test_api_export_command_quotes_all_arguments():
    runner = FakeRunner(["export", "export success"])
    api = RayUIAPI(runner)

    api.export("Dipole,DetectorAtFocus", "RawRaysOutgoing", r"C:\temp dir\out", "0 prefix")

    assert (
        runner.writes[0]
        == 'export "Dipole,DetectorAtFocus" "RawRaysOutgoing" "C:\\\\temp dir\\\\out" "0 prefix"'
    )


def test_api_getparam_failed_reply_raises():
    api = RayUIAPI(FakeRunner(["getparam", "getparam failed: missing value"]))

    with pytest.raises(RayPyError, match="getparam"):
        api.getparam("Dipole", "photonEnergy")


@pytest.mark.skipif(runner_module.os.name == "nt", reason="POSIX symlink alias")
def test_api_export_path_with_spaces_uses_space_free_alias(tmp_path: Path):
    # RAY-UI splits export arguments on whitespace, ignoring quotes; a path like
    # ".../Application Support/..." must reach it without spaces.
    export_dir = tmp_path / "Application Support" / "round_0"
    export_dir.mkdir(parents=True)
    runner = FakeRunner(["export", "export success"])
    runner._platform = "Darwin"
    api = RayUIAPI(runner)

    assert api.export("DetectorAtFocus", "RawRaysOutgoing", str(export_dir), "0_")

    sent = runner.writes[0].split('"')[5]
    assert not any(ch.isspace() for ch in sent)
    assert Path(sent).resolve() == export_dir.resolve()


def test_raw_array_drains_oversized_payload_and_reads_next_response(monkeypatch):
    import io

    import numpy as np

    monkeypatch.setattr(runner_module, "_PAYLOAD_CHUNK", 128)
    expected = np.zeros(13, dtype=[(name, "<f8") for name in ("EN", "OX", "OY", "DX", "DY", "DZ")])
    expected["EN"] = 500
    buffer = io.BytesIO()
    np.save(buffer, expected, allow_pickle=False)
    payload = buffer.getvalue()
    framing = ["rawdata", "rawdata success", str(len(payload))]
    runner = FakeRunner(framing * 2, payload * 2)
    api = RayUIAPI(runner)
    updates = []

    assert api._read_raw_array("Detector", "RawRaysBeam", 128, lambda: updates.append(1)) is None
    assert len(updates) == (len(payload) + 127) // 128
    actual = api._read_raw_array("Detector", "RawRaysBeam", 4096, lambda: None)
    np.testing.assert_array_equal(actual, expected)


@pytest.mark.parametrize("size", ["0", "-1", "invalid"])
def test_rawdata_rejects_bad_frame_length(size):
    api = RayUIAPI(FakeRunner(["rawdata", "rawdata success", size]))
    with pytest.raises(RayPyError, match="invalid payload size"):
        api._read_raw_array("Detector", "RawRaysOutgoing", 512, lambda: None)


def test_rawdata_rejects_truncated_frame():
    api = RayUIAPI(FakeRunner(["rawdata", "rawdata success", "5"], b"abc"))
    with pytest.raises(TimeoutError, match="ended early"):
        api._read_raw_array("Detector", "RawRaysOutgoing", 512, lambda: None)


def test_rawdata_probe_can_fall_back_to_legacy_load():
    runner = FakeRunner(
        ["Unknown background command: help", "load", "load success", "load", "load success"]
    )
    api = RayUIAPI(runner)
    assert api._load_with_rawdata_probe("one.rml")
    assert api._has_rawdata is False
    assert api._load_with_rawdata_probe("two.rml")
    assert runner.writes == ["help rawdata", 'load "one.rml"', 'load "two.rml"']


def test_stdout_backpressure_and_binary_data_with_concurrent_stderr(monkeypatch, capfd):
    monkeypatch.setattr(runner_module, "_STDOUT_LIMIT", 8192)
    python = Path(sys.executable)
    runner = RayUIRunner(ray_path=str(python.parent), ray_binary=python.name, background=False)
    runner._options = [
        "-c",
        "import sys; sys.stderr.write('diagnostic\\n'); "
        "sys.stdout.buffer.write(b'rawdata success\\n' + bytes(range(256)) * 256)",
    ]
    try:
        runner.run()
        assert runner._readline_with_timeout(timeout=10) == "rawdata success"
        assert runner._readexactly_with_timeout(65536, timeout=10) == bytes(range(256)) * 256
    finally:
        runner.kill()
    assert "diagnostic" in capfd.readouterr().err
