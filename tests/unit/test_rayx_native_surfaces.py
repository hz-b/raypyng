"""Numerical references from independent Ray-UI development energy edits."""

from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest

rayx = pytest.importorskip("rayx")
FIXTURES = Path(__file__).parents[1] / "manual_tests/parity/fixtures/beamlines"


def param(root, name, key):
    return root.find(f".//object[@name='{name}']//param[@id='{key}']")


def test_si2_refreshes_auto_dimensions_only(tmp_path):
    source = FIXTURES / "si2-delixirs/rml/delixirs_500_XPCS_M1toroid_vls2_ML.rml"
    resolved = ET.fromstring(rayx.resolve_rml(str(source)))
    for name, key, expected in [
        ("M1", "longRadius", 1804272.132706039),
        ("M1", "shortRadius", 286.231672216423),
        ("KB_hor", "longHalfAxisA", 8360.0),
        ("KB_hor", "shortHalfAxisB", 27.67961861855936),
    ]:
        assert float(param(resolved, name, key).text) == pytest.approx(
            expected, rel=1e-10
        )
    tree = ET.parse(source)
    for name, key in [("M1", "longRadius"), ("KB_hor", "shortHalfAxisB")]:
        p = param(tree, name, key)
        p.set("auto", "F")
        p.text = "1234.5"
    path = tmp_path / "manual.rml"
    tree.write(path)
    manual = ET.fromstring(rayx.resolve_rml(str(path)))
    assert param(manual, "M1", "longRadius").text == "1234.5"
    assert param(manual, "KB_hor", "shortHalfAxisB").text == "1234.5"


@pytest.mark.parametrize(
    "energy,x,z,dx",
    [
        (300, 81.0414108330633, 22200.44879093225, 0.08076550774130724),
        (1000, 90.06517947644052, 22199.399284769705, 0.05058676257356553),
        (2200, 93.63495913779916, 22199.060238050864, 0.038660810190355825),
    ],
)
def test_si5_inclined_premirror(tmp_path, energy, x, z, dx):
    tree = ET.parse(
        FIXTURES / "si5-csi/simulations/cdr_vls_refocus/rml/refocused_horizontal.rml"
    )
    param(tree, "SU", "photonEnergy").text = str(energy)
    path = tmp_path / "energy.rml"
    tree.write(path)
    doc = ET.fromstring(rayx.resolve_rml(str(path)))
    pos = param(doc, "M2_Premirror", "worldPosition")
    np.testing.assert_allclose(
        [float(pos.find(k).text) for k in "xyz"], [x, 0, z], atol=1e-6, rtol=0
    )
    direction = param(doc, "M2_Premirror", "worldZdirection")
    assert float(direction.find("x").text) == pytest.approx(dx, abs=1e-9)
