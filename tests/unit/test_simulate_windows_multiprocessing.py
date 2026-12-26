from __future__ import annotations

import multiprocessing
import sys
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

import pytest

import raypyng.simulate as simulate_module
from raypyng.simulate import Simulate

_RML = str(Path(__file__).parent.parent / "data" / "rml" / "dipole.rml")


@pytest.fixture
def sim():
    return Simulate(_RML, hide=False)


def test_select_process_pool_context_windows(sim, monkeypatch: pytest.MonkeyPatch):
    expected = object()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        multiprocessing,
        "get_context",
        lambda name: expected if name == "spawn" else None,
    )

    assert sim._select_process_pool_context() is expected


def test_select_process_pool_context_darwin(sim, monkeypatch: pytest.MonkeyPatch):
    expected = object()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        multiprocessing,
        "get_context",
        lambda name: expected if name == "fork" else None,
    )

    assert sim._select_process_pool_context() is expected


def test_select_process_pool_context_linux_uses_default(sim, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "platform", "linux")

    assert sim._select_process_pool_context() is None


def test_validate_windows_multiprocessing_runtime_requires_script_file(
    sim, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "__main__", SimpleNamespace())
    monkeypatch.setattr(
        multiprocessing,
        "current_process",
        lambda: SimpleNamespace(name="MainProcess"),
    )

    with pytest.raises(RuntimeError, match="if __name__ == '__main__':"):
        sim._validate_windows_multiprocessing_runtime(2)


def test_validate_windows_multiprocessing_runtime_rejects_worker_reimport(
    sim, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "__main__", SimpleNamespace(__file__="driver.py"))
    monkeypatch.setattr(
        multiprocessing,
        "current_process",
        lambda: SimpleNamespace(name="SpawnProcess-1"),
    )

    with pytest.raises(RuntimeError, match="if __name__ == '__main__':"):
        sim._validate_windows_multiprocessing_runtime(2)


def test_validate_windows_multiprocessing_runtime_allows_single_worker(
    sim, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "__main__", SimpleNamespace())

    sim._validate_windows_multiprocessing_runtime(1)


def test_shutdown_executor_force_cancel_terminates_worker_processes(
    sim, monkeypatch: pytest.MonkeyPatch
):
    sim.logger = SimpleNamespace(info=lambda *args, **kwargs: None)
    sim._executor_has_unfinished_futures = True

    terminated = []

    class FakeWorker:
        def __init__(self, pid):
            self.pid = pid

        def children(self, recursive=True):
            return []

    class FakeProc:
        def __init__(self, pid):
            self.pid = pid

        def is_alive(self):
            return True

        def terminate(self):
            terminated.append(self.pid)

    class FakeExecutor:
        def __init__(self):
            self._processes = {1: FakeProc(101), 2: FakeProc(202)}
            self.shutdown_calls = []

        def shutdown(self, wait, cancel_futures):
            self.shutdown_calls.append((wait, cancel_futures))

    monkeypatch.setattr(simulate_module.psutil, "Process", lambda pid: FakeWorker(pid))
    monkeypatch.setattr(sim, "cleanup_child_processes", lambda: terminated.append("cleanup"))

    executor = FakeExecutor()
    sim._shutdown_executor(executor, rerun_missing=False)

    assert 101 in terminated
    assert 202 in terminated
    assert "cleanup" in terminated
    assert executor.shutdown_calls == [(False, True)]


def test_wait_for_simulation_batch_surfaces_worker_exception_without_index_error(
    sim, monkeypatch: pytest.MonkeyPatch
):
    failure = AttributeError("'RayUIRunner' object has no attribute '_hide'")
    future = Future()
    future.set_exception(failure)

    class FakeExecutor:
        def submit(self, func, sim_params):
            return future

    class FakeProgressBar:
        total = 1
        n = 0

        def set_postfix_str(self, *_args, **_kwargs):
            return None

        def update(self, value):
            self.n += value

    sim._engine = "ray-ui"
    sim._batch_number = 0
    sim._simulation_timeout = 20.0
    sim._workers = 2
    sim._simulations_duration_total = 0.0
    sim.logger = SimpleNamespace(info=lambda *args, **kwargs: None, warning=lambda *args, **kwargs: None)

    monkeypatch.setattr(simulate_module, "wait", lambda pending, timeout, return_when: (set(pending), set()))

    with pytest.raises(AttributeError, match="_hide"):
        sim._wait_for_simulation_batch(
            simulations_durations=[],
            simulation_params_batch=[(("dummy.rml", False, False, False, None, False, None, None, False, 15, 0.1, 0.1), [["Dipole", "RawRaysOutgoing", "round_0", "0"]])],
            executor=FakeExecutor(),
            pbar=FakeProgressBar(),
        )


def test_wait_for_simulation_batch_updates_progress_when_late_artifact_appears(
    sim, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    class FakeFuture:
        def cancel(self):
            return True

    class FakeExecutor:
        def submit(self, func, sim_params):
            return FakeFuture()

    class FakeProgressBar:
        total = 2
        n = 0

        def __init__(self):
            self.updates = []

        def set_postfix_str(self, *_args, **_kwargs):
            return None

        def update(self, value):
            self.n += value
            self.updates.append(self.n)

    progress = FakeProgressBar()
    log_messages = []
    sim._engine = "ray-ui"
    sim._batch_number = 0
    sim._simulation_timeout = 20.0
    sim._workers = 1
    sim._simulations_duration_total = 0.0
    sim.logger = SimpleNamespace(
        info=lambda *args, **kwargs: log_messages.append(args[0] % args[1:] if args[1:] else args[0]),
        warning=lambda *args, **kwargs: None,
    )

    # The future times out; the first artifact appears during fallback polling,
    # while the second one remains missing and is left for the retry pass.
    monotonic_values = iter([0.0, 21.0, 21.0, 21.0, 21.0, 32.0])
    fallback_clock = [1000.0]

    def monotonic():
        try:
            return next(monotonic_values)
        except StopIteration:
            fallback_clock[0] += 11.0
            return fallback_clock[0]

    monkeypatch.setattr(
        simulate_module.time,
        "monotonic",
        monotonic,
    )
    monkeypatch.setattr(simulate_module.time, "time", lambda: 102.0)
    monkeypatch.setattr(simulate_module.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        simulate_module,
        "wait",
        lambda pending, timeout, return_when: (set(), set(pending)),
    )
    monkeypatch.setattr(sim, "_is_simulation_missing", lambda *_args: True)
    artifact_states = iter([False, False, True, False])
    monkeypatch.setattr(sim, "_sim_output_is_fresh", lambda *_args: next(artifact_states, False))

    params = ("dummy.rml", False, False, False, None, False, None, None, False, 15, 0.1, 0.1)
    sim._wait_for_simulation_batch(
        simulations_durations=[],
        simulation_params_batch=[
            (params, [["Dipole", "RawRaysOutgoing", "round_0", "0"]]),
            (params, [["Dipole", "RawRaysOutgoing", "round_0", "1"]]),
        ],
        executor=FakeExecutor(),
        pbar=progress,
    )

    assert progress.updates == [1, 2]
    assert "Still waiting for 2 sim(s) to finish." not in capsys.readouterr().out
    assert any("Still waiting for 2 sim(s) to finish." in message for message in log_messages)
    assert any("updating progress" in message for message in log_messages)


def test_round_progress_fingerprint_without_sim_path(sim):
    """No simulation directory yet → empty fingerprint rather than an exception."""
    sim.sim_path = None
    assert sim._round_progress_fingerprint(0) == {}


def test_round_progress_fingerprint_reports_size_and_mtime(sim, tmp_path):
    round_dir = tmp_path / "round_0"
    round_dir.mkdir()
    (round_dir / "0_ExitSlit-RawRaysIncoming.csv").write_bytes(b"12345")
    (round_dir / "sub").mkdir()  # directories are ignored
    sim.sim_path = str(tmp_path)

    fingerprint = sim._round_progress_fingerprint(0)

    assert set(fingerprint) == {"0_ExitSlit-RawRaysIncoming.csv"}
    size, mtime = fingerprint["0_ExitSlit-RawRaysIncoming.csv"]
    assert size == 5
    assert isinstance(mtime, float)

    # Growth must change the fingerprint -- that is the whole progress signal.
    (round_dir / "0_ExitSlit-RawRaysIncoming.csv").write_bytes(b"1234567890")
    assert sim._round_progress_fingerprint(0) != fingerprint


def test_wait_for_simulation_batch_resets_idle_clock_while_output_grows(sim, monkeypatch):
    """A batch whose files are still growing must not be torn down.

    This is the regression for the original failure: the idle window fired while
    RAY-UI was still writing, killing the pool before any future could return.
    "Idle" has to mean no on-disk progress, not merely no completed future.
    """

    class FakeFuture:
        def cancel(self):
            return True

    class FakeExecutor:
        def submit(self, func, sim_params):
            return FakeFuture()

    class FakeProgressBar:
        total = 1
        n = 0

        def set_postfix_str(self, *_args, **_kwargs):
            return None

        def update(self, value):
            self.n += value

    log_messages = []
    sim._engine = "ray-ui"
    sim._batch_number = 0
    sim._simulation_timeout = 20.0
    sim._workers = 1
    sim._simulations_duration_total = 0.0

    def record(*args, **_kwargs):
        log_messages.append(args[0] % args[1:] if args[1:] else args[0])

    sim.logger = SimpleNamespace(info=record, warning=record)

    # Always past the idle window, so only the on-disk check can keep us alive.
    clock = {"t": 0.0}

    def monotonic():
        clock["t"] += 30.0
        return clock["t"]

    monkeypatch.setattr(simulate_module.time, "monotonic", monotonic)
    monkeypatch.setattr(simulate_module.time, "time", lambda: 100.0)
    monkeypatch.setattr(simulate_module.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        simulate_module,
        "wait",
        lambda pending, timeout, return_when: (set(), set(pending)),
    )
    monkeypatch.setattr(sim, "_is_simulation_missing", lambda *_args: False)

    # Two polls show the export growing; the third shows it settled.
    snapshots = iter([{"f": (1, 1.0)}, {"f": (2, 2.0)}, {"f": (3, 3.0)}])
    monkeypatch.setattr(
        sim,
        "_round_progress_fingerprint",
        lambda _round: next(snapshots, {"f": (3, 3.0)}),
    )

    params = ("dummy.rml", False, False, False, None, False, None, None, False, 15, 0.1, 0.1)
    sim._wait_for_simulation_batch(
        simulations_durations=[],
        simulation_params_batch=[(params, [["Dipole", "RawRaysIncoming", "round_0", "0"]])],
        executor=FakeExecutor(),
        pbar=FakeProgressBar(),
    )

    grew = [m for m in log_messages if "still growing" in m]
    assert len(grew) == 2, f"expected two idle-clock resets, got {grew}"
    assert any("no on-disk progress" in m for m in log_messages)


class _RetryProgressBar:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def test_final_check_starts_retry_without_premature_terminal_success(sim, monkeypatch, capsys):
    sim.repeat = 1
    sim.simulations_checked = False
    sim.logger = SimpleNamespace(info=lambda *args, **kwargs: None, warning=lambda *args, **kwargs: None)
    old_pbar = _RetryProgressBar()
    created = []

    def create_pbar(total, description, leave=True):
        created.append((total, description, leave))
        return _RetryProgressBar()

    monkeypatch.setattr(sim, "_initialize_progress_bar", create_pbar)
    monkeypatch.setattr(sim, "_missing_simulations_for_round", lambda _round: [7, 8])

    rerun, retry_pbar = sim._final_check_on_simulations_and_shutdown(old_pbar)

    assert rerun is True
    assert isinstance(retry_pbar, _RetryProgressBar)
    assert old_pbar.closed is True
    assert created == [(2, "Retrying Missing Simulations", False)]
    output = capsys.readouterr().out
    assert "Final check" not in output
    assert "Retry complete" not in output


def test_final_check_reports_one_retry_success_message(sim, monkeypatch, capsys):
    sim.repeat = 1
    sim.simulations_checked = True
    sim.logger = SimpleNamespace(info=lambda *args, **kwargs: None, warning=lambda *args, **kwargs: None)
    monkeypatch.setattr(sim, "_missing_simulations_for_round", lambda _round: [])

    rerun, pbar = sim._final_check_on_simulations_and_shutdown(_RetryProgressBar())

    assert rerun is False
    assert isinstance(pbar, _RetryProgressBar)
    assert capsys.readouterr().out.count("Retry complete: all simulations finished successfully.") == 1


def test_final_check_reports_one_retry_failure_message(sim, monkeypatch, capsys):
    sim.repeat = 1
    sim.simulations_checked = True
    sim.logger = SimpleNamespace(info=lambda *args, **kwargs: None, warning=lambda *args, **kwargs: None)
    monkeypatch.setattr(sim, "_missing_simulations_for_round", lambda _round: [7])

    with pytest.raises(RuntimeError, match="round 0, simulation 7"):
        sim._final_check_on_simulations_and_shutdown(_RetryProgressBar())

    assert "Simulation completed successfully." not in capsys.readouterr().out


def test_cleanup_uses_pool_registry_and_checks_pid_reuse(sim, tmp_path, monkeypatch):
    terminated = []

    class FakeProcess:
        def __init__(self, pid):
            self.pid = pid

        def create_time(self):
            return 100

        def is_running(self):
            return self.pid not in terminated

        def terminate(self):
            terminated.append(self.pid)

        def wait(self, timeout):
            return None

    # 11 belongs to the pool. 22 has since been reused; 33 is another run.
    (tmp_path / "worker.json").write_text("[[11, 100], [22, 50]]")
    monkeypatch.setattr(simulate_module.psutil, "Process", FakeProcess)
    sim._collect_registered_processes(tmp_path)
    sim.cleanup_child_processes()
    assert terminated == [11]


def test_refill_starts_new_points_while_a_slow_point_is_pending(sim, monkeypatch):
    submitted = []
    sizes = []

    def submit(func, point):
        future = Future()
        future.set_result((1.0, point[0][0]))
        submitted.append(future)
        return future

    def complete_one(pending, **kwargs):
        sizes.append(len(pending))
        # Simulate the first point taking longer than the six other points.
        done = next((f for f in submitted[1:] if f in pending), submitted[0])
        return {done}, pending - {done}

    sim._simulations_duration_total = 0
    sim._workers = 2
    sim._batch_number = 0
    sim.logger = SimpleNamespace(info=lambda *args: None)
    monkeypatch.setattr(simulate_module, "wait", complete_one)
    monkeypatch.setattr(sim, "_update_progress_bar", lambda *args: None)
    points = [((str(i),), []) for i in range(7)]
    durations = []
    sim._wait_for_simulation_batch(
        durations, points[:2], SimpleNamespace(submit=submit), None, iter(points[2:])
    )
    assert sizes == [2] * 6 + [1]
    assert len(durations) == len(submitted) == 7


def test_stalled_pool_is_retired_before_more_work_is_submitted(sim, monkeypatch):
    sim.batch_size = 1
    sim.logger = SimpleNamespace(info=lambda *args: None)
    events = []
    pool_ids = iter(range(3))
    monkeypatch.setattr(simulate_module, "ProcessPoolExecutor", lambda **kwargs: next(pool_ids))
    monkeypatch.setattr(sim, "_missing_simulations_for_round", lambda rnd: [0, 1])
    monkeypatch.setattr(sim, "_round_points", lambda *args: iter([0, 1]))
    monkeypatch.setattr(sim, "_final_check_on_simulations_and_shutdown", lambda bar: (False, bar))

    def submit(durations, batch, executor, pbar, more_points, progress_directory):
        events.append(("submit", executor, batch))
        sim._executor_has_unfinished_futures = executor == 0

    def shutdown(executor, rerun_missing):
        events.append(("shutdown", executor, sim._executor_has_unfinished_futures))

    monkeypatch.setattr(sim, "_wait_for_simulation_batch", submit)
    monkeypatch.setattr(sim, "_shutdown_executor", shutdown)
    sim._execute_simulations(1, False, 2, None)
    assert events == [
        ("submit", 0, [0]),
        ("shutdown", 0, True),
        ("submit", 1, [1]),
        ("shutdown", 1, False),
    ]


def test_named_worker_counts(sim, monkeypatch):
    monkeypatch.setattr(simulate_module, "_allowed_cpus", lambda: 8)
    monkeypatch.setattr(
        simulate_module.psutil, "virtual_memory", lambda: SimpleNamespace(available=6 * 1024**3)
    )
    for mode in ("auto", "optimized"):
        assert sim._resolve_multiprocessing_workers(mode) == 4
    assert sim._resolve_multiprocessing_workers("rayui") == 1
    sim._engine = "rayx"
    with pytest.raises(ValueError, match="ray-ui engine"):
        sim._resolve_multiprocessing_workers("rayui")


def test_auto_batches_span_rounds_and_count_skipped_points(sim, monkeypatch):
    sim._worker_mode = "auto"
    sim.batch_size = 3
    sim.repeat = 2
    sim.logger = SimpleNamespace(info=lambda *args: None)
    batches = []
    monkeypatch.setattr(simulate_module, "ProcessPoolExecutor", lambda **kwargs: object())
    monkeypatch.setattr(sim, "_missing_simulations_for_round", lambda rnd: [0])
    monkeypatch.setattr(sim, "_round_points", lambda rnd, *args: iter([(rnd, 0), None]))
    monkeypatch.setattr(sim, "_final_check_on_simulations_and_shutdown", lambda bar: (False, bar))
    monkeypatch.setattr(sim, "_shutdown_executor", lambda *args: None)

    def record(durations, batch, executor, pbar, more_points, progress_directory):
        assert tuple(more_points) == ()
        batches.append(batch)

    monkeypatch.setattr(sim, "_wait_for_simulation_batch", record)
    sim._execute_simulations(1, False, 4, None)
    assert batches == [[(0, 0), (1, 0)]]


def test_native_looper_status_uses_subcommand():
    from raypyng.runner import RayUIAPI

    assert RayUIAPI._parse_status_line("looper", "looper run success") == "success"
    assert RayUIAPI._parse_status_line("looper", "looper run failed: missing worker") == "failed"
    assert RayUIAPI._parse_status_line("looper", "looper run: Running scans 1-3 / 3") is None


def test_rayx_optimized_refills_across_repeats(sim, monkeypatch):
    sim._engine = "rayx"
    sim._worker_mode = "optimized"
    sim.batch_size = 2
    sim.repeat = 3
    sim.logger = SimpleNamespace(info=lambda *args: None)
    batches = []
    monkeypatch.setattr(simulate_module, "ProcessPoolExecutor", lambda **kwargs: object())
    monkeypatch.setattr(sim, "_missing_simulations_for_round", lambda rnd: [0])
    monkeypatch.setattr(sim, "_round_points", lambda rnd, *args: iter([rnd]))
    monkeypatch.setattr(sim, "_final_check_on_simulations_and_shutdown", lambda bar: (False, bar))
    monkeypatch.setattr(sim, "_shutdown_executor", lambda *args: None)

    def record(durations, batch, executor, pbar, more_points, progress_directory):
        batches.append((batch, list(more_points)))

    monkeypatch.setattr(sim, "_wait_for_simulation_batch", record)
    sim._execute_simulations(2, False, 3, None)
    assert batches == [([0, 1], [2])]


def test_rayx_adaptive_window_drains_and_refills(sim, monkeypatch):
    sizes = []
    submitted = []
    limits = iter([3, 1, 1, 2, 2, 2, 2])

    def submit(func, point):
        assert func is simulate_module._measured_rayx_point
        submitted.append(point)
        future = Future()
        future.set_result((1.0, point[0][0], 1024))
        return future

    def complete_one(pending, **kwargs):
        sizes.append(len(pending))
        done = {next(iter(pending))}
        return done, pending - done

    sim._engine = "rayx"
    sim._rayx_control = SimpleNamespace(update=lambda *args: next(limits))
    sim._simulations_duration_total = 0
    sim._workers = 2
    sim._batch_number = 0
    sim.logger = SimpleNamespace(info=lambda *args: None)
    monkeypatch.setattr(simulate_module, "wait", complete_one)
    monkeypatch.setattr(sim, "_update_progress_bar", lambda *args: None)
    points = [((str(i),), []) for i in range(7)]
    sim._wait_for_simulation_batch(
        [], points[:2], SimpleNamespace(submit=submit), None, iter(points[2:])
    )
    assert sizes == [2, 3, 2, 1, 2, 2, 1]
    assert submitted == points
