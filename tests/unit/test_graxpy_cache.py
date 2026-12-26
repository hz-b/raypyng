from concurrent.futures import ProcessPoolExecutor
from time import sleep
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from raypyng import _graxpy_cache as cache
from raypyng import graxpy_efficiency as efficiency


def _worker(directory):
    def solve():
        with (directory / "calls").open("a") as out:
            out.write("solve\n")
        sleep(0.1)
        return {"efficiency_p": 0.3}

    with patch.object(cache, "cache_directory", return_value=directory):
        return cache.get_or_solve(("same",), solve)


def test_same_input_across_processes(tmp_path):
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_worker, [tmp_path] * 6))
    assert results == [{"efficiency_p": 0.3}] * 6
    assert (tmp_path / "calls").read_text() == "solve\n"


def test_reuse_invalidation_and_bypass(tmp_path, monkeypatch):
    grax = SimpleNamespace(NeviereOptions=True, __file__=tmp_path / "__init__.py")
    grax.__file__.touch()
    for folder in ("henke_tables", "optical_tables_data"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "data").write_text("a")
    monkeypatch.setattr(cache, "cache_directory", lambda: tmp_path / "cache")
    monkeypatch.setattr(efficiency, "_require_graxpy", lambda: grax)
    monkeypatch.setattr(efficiency, "graxpy_version", lambda: "1")
    calls = []

    def solve(*args):
        calls.append(args)
        return {"efficiency_p": 0.5, "index": len(calls)}

    monkeypatch.setattr(efficiency, "_solve", solve)

    def point(name="PG", energy=100, **kw):
        return efficiency._compute(
            "point.rml", [dict(name=name, energy_ev=energy)], **kw
        )[name]["index"]

    assert point() == point("other") == 1
    assert point(graxpy_cache=False) == 2
    assert point(graxpy_cache=False) == 3
    assert point() == 1
    assert point(energy=200) == 4
    assert point(fourier_orders=14) == 5
    (tmp_path / "henke_tables/data").write_text("b")
    assert point() == 6
    monkeypatch.setattr(efficiency, "graxpy_version", lambda: "2")
    assert point() == 7
    monkeypatch.setattr(efficiency, "_VLS_POSITIONS", 13)
    assert point() == 8


def test_corrupt_and_unavailable_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "cache_directory", lambda: tmp_path)
    assert cache.get_or_solve("key", lambda: {"efficiency_p": 0.2})
    path = next(tmp_path.rglob("*.json"))
    path.write_text(path.read_text().replace("0.2", "0.9"))
    assert (
        cache.get_or_solve("key", lambda: {"efficiency_p": 0.4})["efficiency_p"] == 0.4
    )
    path.write_text("{")
    assert (
        cache.get_or_solve("key", lambda: {"efficiency_p": 0.6})["efficiency_p"] == 0.6
    )
    monkeypatch.setattr(cache, "cache_directory", lambda: path)
    assert (
        cache.get_or_solve("key", lambda: {"efficiency_p": 0.8})["efficiency_p"] == 0.8
    )


def test_solver_failure_is_not_retried_or_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "cache_directory", lambda: tmp_path)
    calls = []

    def fail():
        calls.append(1)
        raise OSError("solver failure")

    with pytest.raises(OSError, match="solver failure"):
        cache.get_or_solve("key", fail)
    assert calls == [1]
    assert not list(tmp_path.rglob("*.json"))
