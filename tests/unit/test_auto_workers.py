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


def test_rayx_worker_budget(monkeypatch):
    from pathlib import Path

    sim = simulate.Simulate(str(Path(__file__).parents[1] / "data/rml/dipole.rml"),
                            engine="rayx", rayx_prepare="direct")
    monkeypatch.setattr(simulate.psutil, "Process", lambda: SimpleNamespace(cpu_affinity=lambda: range(8)))
    ram = SimpleNamespace(available=5 * 1024**3)
    monkeypatch.setattr(simulate.psutil, "virtual_memory", lambda: ram)
    source = sim.rml.sources()[0]
    sim.params = [{source.numberRays: list(range(1, 17))}]
    resolve = sim._resolve_multiprocessing_workers
    assert resolve("auto") == resolve("optimized") == 8
    sim.rayx_prepare = "native"
    assert resolve("auto") == resolve("max") == 8
    sim.params = [{source.photonEnergy: list(range(100, 116)),
                   source.numberRays: [1] * 15 + [10_000_000]}]
    assert resolve("max") == 1
    assert resolve(7) == 7
    sim.params = [{source.numberRays: [10]}]
    sim.repeat = 3
    assert resolve("optimized") == 3
