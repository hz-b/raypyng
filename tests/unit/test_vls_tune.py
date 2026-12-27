"""Integration checks with the two CSI orientations."""

import csv
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from raypyng.simulate import Simulate
from raypyng.pgm_tune import value

FIXTURES = (
    Path(__file__).parents[2]
    / "tests/manual_tests/parity/fixtures/beamlines"
    / "si5-csi/simulations/cdr_vls_refocus/rml"
)


@pytest.mark.parametrize("axis", ["horizontal", "vertical"])
def test_vls_recovers_defocus(axis, tmp_path):
    rayx = pytest.importorskip("rayx")
    if not getattr(rayx, "selective_recording", False):
        pytest.skip("Needs native RayX")
    sim = Simulate(str(FIXTURES / f"refocused_{axis}.rml"), engine="rayx")
    before = sim.rml.xml()
    report = sim.tune_vls(tmp_path, cff=1.62, rays=4000, verify=8000, threads=2)
    assert before == sim.rml.xml()
    assert axis in report.read_text(encoding="utf-8")
    with (tmp_path / "validation.csv").open() as f:
        nominal, operation, design = csv.DictReader(f)
    metric = axis + "_um"
    assert abs(float(operation["cff"]) - 1.6) < 0.003
    assert operation["vlsParameter1"] == nominal["vlsParameter1"]
    assert design["cff"] == nominal["cff"]
    assert float(operation[metric]) < float(nominal[metric])
    assert float(design[metric]) < float(nominal[metric])
    for path in (tmp_path / "simulations").glob("*.rml"):
        source = ET.parse(path).find("./beamline/object")
        assert value(source, "energySpread") == 0
    for name in ("focus.png", "vls.png", "focus-validation.csv", "simulations/index.csv"):
        assert (tmp_path / name).stat().st_size
