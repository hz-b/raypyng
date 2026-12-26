"""Regression tests for the positive and negative RAY-UI aperture."""

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
import rayx


POINT_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "extern/rayx/Intern/rayx-core/tests/input/PointSourceHardEdge.rml"
)

# Relative ray coordinates 0.001 mm to either side of each edge.
EDGE_CASES = [
    (0, 0, True),
    (-1.001, 0, False),
    (-0.999, 0, True),
    (0.999, 0, True),
    (1.001, 0, False),
    (0, -2.501, False),
    (0, -2.499, True),
    (0, 2.499, True),
    (0, 2.501, False),
]


def aperture_rml(path, x, y, mask=0, *, native=False):
    tree = ET.parse(POINT_SOURCE)
    beamline = tree.find(".//beamline")
    source = beamline.find("object")
    params = {p.get("id"): p for p in source.findall("param")}
    params["numberRays"].text = "1"
    for name in (
        "sourceWidth",
        "sourceHeight",
        "sourceDepth",
        "horDiv",
        "verDiv",
        "energySpread",
    ):
        params[name].text = "0"
    aperture = ET.SubElement(beamline, "object", name="FieldStop", type="Aperture")
    for name, value in {
        "geometricalShape": 0,
        "maskType": mask,
        "totalWidth": 2,
        "totalHeight": 5,
        "distancePreceding": 1000,
        "azimuthalAngle": 0,
        "alignmentError": 1,
    }.items():
        ET.SubElement(aperture, "param", id=name, enabled="T").text = str(value)
    for name, vector in {
        "worldPosition": (0, 0, 1000) if native else (-x, -y, 1000),
        "worldXdirection": (1, 0, 0),
        "worldYdirection": (0, 1, 0),
        "worldZdirection": (0, 0, 1),
    }.items():
        param = ET.SubElement(aperture, "param", id=name)
        for axis, value in zip("xyz", vector, strict=True):
            ET.SubElement(param, axis).text = str(value)
    if native:
        # Ray-UI derives worldPosition from the native placement parameters.
        aperture.find("param[@id='alignmentError']").text = "0"
        ET.SubElement(
            aperture, "param", id="translationXerror", enabled="T"
        ).text = str(-x)
        ET.SubElement(
            aperture, "param", id="translationYerror", enabled="T"
        ).text = str(-y)
    tree.write(path, encoding="utf-8")
    return path


@pytest.mark.parametrize("mask", [0, 1])
@pytest.mark.parametrize("x,y,passes", EDGE_CASES)
def test_aperture_edges(tmp_path, x, y, passes, mask):
    passes = passes != bool(mask)
    path = aperture_rml(tmp_path / "aperture.rml", x, y, mask=mask)
    beamline = rayx.import_beamline(str(path))
    assert [(el.name, el.type) for el in beamline.elements] == [
        ("FieldStop", rayx.ElementType.APERTURE)
    ]
    rays = beamline.trace(sequential=True, seed=42, device_type=rayx.DeviceType.Cpu)
    events = rayx.rays_to_df(rays)
    outgoing = events[(events.object_id == 1) & (events.event_type == 2)]
    assert len(outgoing) == int(passes)
    if passes:
        assert outgoing.iloc[0].energy == pytest.approx(120.97)
