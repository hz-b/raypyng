from types import SimpleNamespace

from raypyng import simulate


def test_auto_uses_allowed_cpus_with_startup_headroom(monkeypatch):
    monkeypatch.setattr(simulate.os, "cpu_count", lambda: 32)
    monkeypatch.setattr(simulate.psutil, "Process", lambda: SimpleNamespace(cpu_affinity=lambda: list(range(16))))
    monkeypatch.setattr(
        simulate.psutil,
        "virtual_memory",
        lambda: SimpleNamespace(available=100 * 1024**3),
    )

    assert simulate.Simulate._resolve_multiprocessing_workers(None, "auto") == 12
    assert simulate.Simulate._resolve_multiprocessing_workers(None, "max") == 16


def test_auto_falls_back_when_affinity_is_unavailable(monkeypatch):
    monkeypatch.setattr(simulate.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(simulate.psutil, "Process", lambda: SimpleNamespace())
    monkeypatch.setattr(
        simulate.psutil,
        "virtual_memory",
        lambda: SimpleNamespace(available=100 * 1024**3),
    )

    assert simulate.Simulate._resolve_multiprocessing_workers(None, "auto") == 6
