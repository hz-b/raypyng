"""Numerical checks for the standalone PGM tuning command."""

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location("pgm_tune", ROOT / "tools/pgm_tune.py")
tune = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tune)
FIXTURE = ROOT / "tests/manual_tests/parity/fixtures/beamlines/si2-delixirs/rml/delixirs_1200.rml"


def test_identify_by_position_and_type():
    root = ET.parse(FIXTURE).getroot()
    for i, obj in enumerate(root.findall(".//object")):
        obj.set("name", str(i))
    objects, m1, pg, m3, slit = tune.layout(root)
    assert (m1, pg, m3, slit) == (1, 3, 4, 6)
    assert tune.vertical_radius(objects[m1]) == "shortRadius"
    assert tune.vertical_radius(objects[m3]) == "radius"
    objects[5].set("type", "Cylinder")
    with pytest.raises(ValueError, match="Expected one"):
        tune.layout(root)
    assert tune.layout(root, m3="4")[3] == 4


def test_equal_screen_sizes_can_conceal_opposite_slopes():
    positions = np.array([[0, -2, 0], [0, 2, 0]])
    directions = np.array([[0, 1, 1], [0, -1, 1]])
    near, far = tune.screens(positions, directions, np.eye(3), np.eye(3), (1, 3))
    assert np.std(near) == np.std(far)
    assert np.std((far - near) / 2) == pytest.approx(1)


def test_scan_and_half_maximum():
    def point(x):
        return dict(x=x, rms=np.hypot(1, x - 5.03), accepted=1000)

    best, _ = tune.scan(point, 5, 0.1, "rms")
    assert best["x"] == pytest.approx(5.03)
    with pytest.raises(ValueError, match="boundary"):
        tune.scan(point, 3, 0.1, "rms")
    assert tune.response_width([-2, 0, 1], [0, 1, 0]) == pytest.approx(1.5)
    with pytest.raises(ValueError, match="bracket"):
        tune.response_width([-2, 0, 1], [0, 1, 0.8])


def test_native_delixirs(tmp_path):
    rayx = pytest.importorskip("rayx")
    if not getattr(rayx, "selective_recording", False):
        pytest.skip("Needs the native RayX build")
    source = tmp_path / "input.rml"
    source.write_bytes(FIXTURE.read_bytes())
    args = SimpleNamespace(rml=source, m1=None, m3=None, slit=None, seed=42, rays=3000,
                           threads=1, energy=1000, cff=2.25)
    study = tune.Study(args, tmp_path)
    nominal = study.trace(study.angle, study.radius)
    assert 5 < nominal["sigma_um"] < 20
    assert study.trace(study.angle, study.radius * 1.03)["sigma_um"] > nominal["sigma_um"]
    assert tune.field(study.m1, "shortRadius").get("auto") == "F"
    assert study.trace(study.angle, study.radius, real_slit=True)["transmitted"] < nominal["accepted"]
    assert source.read_bytes() == FIXTURE.read_bytes()
