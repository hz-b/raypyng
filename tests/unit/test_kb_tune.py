"""Numerical, geometry and native integration tests for Harmony X."""

import csv
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from raypyng.simulate import Simulate
from raypyng.kb_tune import DoubleKB, broaden, flux_estimate, mirror_na, value

RML = (
    Path(__file__).parents[1]
    / "manual_tests/parity/fixtures/beamlines/si1-harmony-x/rml/harmonyx_1200_nano.rml"
)


def test_projected_mirror_pupil():
    angle = 0.4
    expected = 10 * np.sin(np.deg2rad(angle)) / (2 * 1200)
    assert mirror_na(14000, 1200, 10, angle) == pytest.approx(expected, rel=1e-4)
    assert mirror_na(14120, 600, 600, angle) == pytest.approx(0.00416, rel=0.002)
    with pytest.raises(ValueError):
        mirror_na(5000, 200, 600, angle)


def test_point_source_width_and_flux():
    assert broaden(np.zeros(20), np.ones(20), 100) == pytest.approx(100, abs=0.1)
    assert flux_estimate(np.ones(100), 100, 1e11) == pytest.approx((1e11, 1e11))
    flux, low = flux_estimate(np.ones(25), 100, 1e11)
    assert 0 < low < flux == 2.5e10


def native():
    if not hasattr(pytest.importorskip("rayx"), "resolve_rml"):
        pytest.skip("Needs native RayX")


def test_fixed_path_and_upstream(tmp_path):
    native()
    d = DoubleKB(RML, tmp_path)
    d.layout(1500, 400, 0.9, 1.25)
    for a, b in zip(
        d.original.findall("./beamline/object")[:4],
        d.root.findall("./beamline/object")[:4],
        strict=True,
    ):
        assert ET.tostring(a) == ET.tostring(b)
    assert d.budget + value(d.aperture, "distancePreceding") == pytest.approx(d.path_length)
    assert value(d.m[2], "entranceArmLength") == pytest.approx(13200)
    assert value(d.aperture, "totalHeight") == pytest.approx(0.00125)


def test_native_study(tmp_path, monkeypatch):
    native()
    monkeypatch.setattr(DoubleKB, "calibrate", lambda self, energies, source_flux: {1000: 3e14})
    sim = Simulate(str(RML), engine="rayx")
    before = sim.rml.xml()
    result = sim.tune_double_kb(
        tmp_path,
        source_flux=None,
        energies=[1000],
        rays=150000,
        verify=200000,
        aperture_distances=[1000],
        openings=[1, 1.25],
        threads=2,
        min_sample_distance=400,
    )
    assert sim.rml.xml() == before
    assert result.exists() and (tmp_path / "focus.png").exists()
    with (tmp_path / "energy.csv").open() as f:
        a, b = csv.DictReader(f)
    assert "KB_ver" in result.read_text(encoding="utf-8")
    assert (tmp_path / "positions.png").is_file()
    assert (tmp_path / "traces.zip").is_file()
    assert abs(float(b["waist_offset_mm"])) < 0.5
    with (tmp_path / "positions.csv").open() as f:
        for point in csv.DictReader(f):
            assert abs(float(point["waist_offset_mm"])) < abs(float(point["initial_offset_mm"]))
    assert float(b["flux_low"]) > 1e10
    assert float(b["vertical_limit_nm"]) < float(a["vertical_limit_nm"])
    for row in (a, b):
        for key in ("file", "mono_file"):
            assert (tmp_path / row[key]).exists()


def test_spectral_resolution():
    from raypyng.kb_tune import resolution

    offsets = np.linspace(-0.5, 0.5, 10001)
    weights = np.exp(-0.5 * (offsets / 0.05) ** 2)
    result = resolution(1000, offsets, weights)
    assert result["bandwidth_eV"] == pytest.approx(0.11774, rel=0.03)
    assert result["resolving_power"] == pytest.approx(8493, rel=0.03)


def test_aperture_distance_bounds(tmp_path):
    native()
    d = DoubleKB(RML, tmp_path)
    for minimum in (500, 1000, 1500):
        grid = d.aperture_grid(100, minimum, None)
        assert all(min(points) == minimum for points in grid.values())
    assert all(points == [500] for points in d.aperture_grid(100, 500, [500]).values())
    assert all(min(points) == 175 for points in d.aperture_grid(100, 0, None).values())
    with pytest.raises(ValueError, match="No aperture position"):
        d.aperture_grid(100, 15000, None)


def test_sample_distance_bounds(tmp_path):
    native()
    d = DoubleKB(RML, tmp_path)
    assert set(d.aperture_grid(100, 1000, None)) == {600}
    assert set(d.aperture_grid(100, 1000, None, 500)) == {500, 600}
    assert set(d.aperture_grid(100, 1000, None, 750)) == {750}
    assert min(d.aperture_grid(100, 1000, None, 0)) == 400
    for invalid in (-1, np.nan, np.inf):
        with pytest.raises(ValueError, match="min_sample_distance"):
            d.aperture_grid(100, 1000, None, invalid)
    with pytest.raises(ValueError, match="No aperture position"):
        d.aperture_grid(100, 1000, None, d.path_length)


def test_default_rejects_short_explicit_position(tmp_path):
    native()
    sim = Simulate(str(RML), engine="rayx")
    with pytest.raises(ValueError, match="at least 1000 mm"):
        sim.tune_double_kb(tmp_path, source_flux=None, aperture_distances=[999, 1100])


def test_joint_flux_includes_edges_and_matches_direct_masks():
    from raypyng.kb_tune import aperture_flux_grid

    x = np.array([0.1, 0.4, 0.8, 1.0, 3.0])
    y = np.array([0.6, 0.3, 0.8, 1.2, 0.3])
    w = np.array([0.9, 0.5, 0.1, 0.7, 0.4])
    widths, heights = [0.4, 0.8, 1.2], [0.3, 0.8]
    flux, lower, count = aperture_flux_grid(x, y, w, 20, 2e11, widths, heights)
    for i, width in enumerate(widths):
        for j, height in enumerate(heights):
            passed = w[(x <= width) & (y <= height)]
            assert count[i, j] == len(passed)
            assert (flux[i, j], lower[i, j]) == pytest.approx(flux_estimate(passed, 20, 2e11))


def test_joint_grid_rejects_an_opening_that_fails_at_one_energy():
    from raypyng.kb_tune import joint_scores

    x = np.linspace(0.01, 1, 100)
    sample = (x, x, x, x, np.ones_like(x))
    limits = {"horizontal_limit_nm": 10, "vertical_limit_nm": 10}
    samples = [(sample, limits, f) for f in (5e10, 1.5e10, 5e10)]
    _, low, score = joint_scores(samples, [0.5, 1], [1], 100, 1e10)
    assert low[0, 0] < 1e10 < low[1, 0]
    assert np.isnan(score[0, 0])
    assert np.isfinite(score[1, 0])
