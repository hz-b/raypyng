import logging
from types import SimpleNamespace

import pytest

from raypyng import _rayx_workers as workers

GIB = 1024**3


@pytest.fixture
def resources(monkeypatch):
    state = SimpleNamespace(available=12 * GIB, total=32 * GIB, cpu=50, swap=0, now=0)
    monkeypatch.setattr(workers.psutil, "virtual_memory", lambda: state)
    monkeypatch.setattr(workers.psutil, "cpu_percent", lambda: state.cpu)
    monkeypatch.setattr(workers, "_swap_out", lambda: state.swap)
    monkeypatch.setattr(workers, "time", SimpleNamespace(monotonic=lambda: state.now))
    return state


def test_slow_probe_is_temporary(resources):
    control = workers.RayXConcurrency(1, 10, logging.getLogger())
    resources.now = 4
    assert control.update(2, 3 * GIB, 0) == 2
    resources.cpu = 98
    resources.now = 24
    assert control.update(4, 3 * GIB, 1) == 1
    assert control.ceiling == 10
    resources.cpu = 30
    resources.now = 30
    assert control.update(0, 0, 1) == 1
    resources.now = 39
    assert control.update(0, 0, 1) == 2
    resources.now = 42
    assert control.update(0, 0, 2) == 2
    resources.now = 43
    assert control.update(1, GIB, 1) == 3


def test_variable_cost_points_with_spare_cpu_keep_growing(resources):
    control = workers.RayXConcurrency(1, 10, logging.getLogger())
    resources.now = 4
    assert control.update(2, 3 * GIB, 0) == 2
    resources.now = 32
    resources.cpu = 30.6
    resources.available = int(7.21 * GIB)
    assert control.update(4, int(3.21 * GIB), 1) == 3


def test_recover_from_one_on_stxm_resource_samples(resources):
    # Recorded after a 2 -> 1 throughput cut. The old controller logged
    # "holding" on each of these samples despite idle cores and free RAM.
    control = workers.RayXConcurrency(1, 10, logging.getLogger())
    samples = [(31.5, 10.44), (15.7, 8.12), (18.8, 7.16), (17.7, 9.24), (23.7, 10.43)]
    for target, (cpu, available) in enumerate(samples, start=2):
        resources.now += 12
        resources.cpu = cpu
        resources.available = int(available * GIB)
        assert control.update(2, int(3.21 * GIB), control.target - 1) == target


def test_background_swap_and_isolated_burst(resources):
    control = workers.RayXConcurrency(2, 4, logging.getLogger())
    resources.swap += 1000
    resources.now = 3
    assert control.update(1, GIB, 1) == 3
    resources.swap += GIB
    resources.now = 6
    assert control.update(1, GIB, 2) == 3
    resources.now = 7
    assert control.update(0, 0, 3) == 4


def test_pressure_and_recovery(resources):
    control = workers.RayXConcurrency(3, 4, logging.getLogger())
    resources.swap += GIB
    resources.now = 1
    assert control.update(0, 0, 3) == 3
    resources.swap += GIB
    resources.now = 2
    assert control.update(0, 0, 3) == 2
    resources.available = GIB
    resources.now = 4
    assert control.update(0, 0, 3) == 2
    resources.now = 6
    assert control.update(1, 4 * GIB, 2) == 1
    resources.available = 12 * GIB
    resources.now = 10
    assert control.update(0, 0, 1) == 1
    resources.now = 11
    assert control.update(0, 0, 1) == 2


def test_observed_peak_cpu_and_ceiling_limit_growth(resources):
    control = workers.RayXConcurrency(3, 4, logging.getLogger())
    resources.available = 7 * GIB
    resources.now = 5
    assert control.update(6, 4 * GIB, 2) == 3
    resources.available = 12 * GIB
    resources.cpu = 99
    resources.now = 10
    assert control.update(6, GIB, 2) == 3
    resources.now = 15
    assert control.update(6, GIB, 2) == 3
    resources.cpu = 30
    resources.now = 20
    assert control.update(6, GIB, 2) == 4
    resources.now = 25
    assert control.update(8, GIB, 3) == 4


@pytest.mark.parametrize("cpus,limit,threads,automatic,expected", [
    (12, 1, None, False, (1, 12)),
    (12, 4, None, True, (4, 3)),
    (10, 4, None, False, (4, 2)),
    (10, 10, 3, True, (3, 3)),
    (10, 2, 1, False, (2, 1)),
])
def test_cpu_budget(cpus, limit, threads, automatic, expected):
    assert workers.cpu_budget(cpus, limit, threads, automatic) == expected


@pytest.mark.parametrize("threads", [True, 0, -1, 1.5, "2", 7])
def test_invalid_cpu_budget(threads):
    with pytest.raises(ValueError, match="rayx_threads"):
        workers.cpu_budget(12, 2, threads, False)


def test_rayx_pool_isolates_openmp_environment(monkeypatch):
    import os

    monkeypatch.setenv("OMP_NUM_THREADS", "7")
    for count in (1, 2):
        with workers.RayXPool(max_workers=1, threads=count) as pool:
            assert pool.submit(os.getenv, "OMP_NUM_THREADS").result(timeout=30) == str(count)
    assert os.getenv("OMP_NUM_THREADS") == "7"


def test_mac_single_thread_pool_requires_idle_parent(monkeypatch):
    monkeypatch.setattr(workers.sys, "platform", "darwin")
    parent = SimpleNamespace(num_threads=lambda: 1)
    monkeypatch.setattr(workers.psutil, "Process", lambda: parent)
    rayx = SimpleNamespace(has_traced=lambda: False)
    assert not workers.needs_fresh_workers(rayx, 1)
    assert workers.needs_fresh_workers(rayx, 2)
    assert workers.needs_fresh_workers(SimpleNamespace(), 1)
    parent.num_threads = lambda: 3
    assert workers.needs_fresh_workers(rayx, 1)
    parent.num_threads = lambda: 1
    rayx.has_traced = lambda: True
    assert workers.needs_fresh_workers(rayx, 1)
