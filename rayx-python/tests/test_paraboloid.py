"""Regression tests for the finite aperture of a tangent-frame paraboloid."""

from copy import deepcopy
from math import cos, radians, sin
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
import rayx


FIXTURES = Path(__file__).resolve().parents[1] / "extern/rayx/Intern/rayx-core/tests/input"
GRAZING = radians(0.11)


def trace_paraboloid(path, x, y, figure=1, a11=1.0, focusing=True):
    tree = ET.parse(FIXTURES / "PointSourceHardEdge.rml")
    beamline = tree.find(".//beamline")
    source = beamline.find("object")
    for following in list(beamline)[1:]:
        beamline.remove(following)
    source.find("param[@id='numberRays']").text = "1"
    for name in ("sourceWidth", "sourceHeight", "sourceDepth", "horDiv", "verDiv", "energySpread"):
        source.find(f"param[@id='{name}']").text = "0"
    position = source.find("param[@id='worldPosition']")
    for coordinate, value in zip(position, (x, y, 0), strict=True):
        coordinate.text = str(value)
    template = ET.parse(FIXTURES / "paraboloid_matrix_IP.rml")
    mirror = deepcopy(template.find(".//object[@type='Paraboloid']"))
    beamline.append(mirror)
    p = 2 * 3630 * sin(GRAZING) ** 2
    fields = {
        "totalWidth": 50,
        "totalLength": 700,
        "armLength": 3630,
        "grazingIncAngle": 0.11,
        "parameter_P": -p if focusing else p,
        "parameter_P_type": int(focusing),
        "parameter_a11": a11,
        "reflectivityType": 0,
        "slopeError": 1,
        "alignmentError": 1,
    }
    if figure is None:
        mirror.remove(mirror.find("param[@id='figureRotation']"))
    else:
        fields["figureRotation"] = figure
    for name, value in fields.items():
        mirror.find(f"param[@id='{name}']").text = str(value)
    for name, vector in {
        "worldPosition": (0, 0, 1000),
        "worldXdirection": (1, 0, 0),
        "worldYdirection": (0, cos(GRAZING), -sin(GRAZING)),
        "worldZdirection": (0, sin(GRAZING), cos(GRAZING)),
    }.items():
        for coordinate, value in zip(mirror.find(f"param[@id='{name}']"), vector, strict=True):
            coordinate.text = str(value)
    tree.write(path, encoding="utf-8")
    rays = rayx.import_beamline(str(path)).trace(
        sequential=True, seed=42, device_type=rayx.DeviceType.Cpu
    )
    events = rayx.rays_to_df(rays)
    return events.loc[(events.object_id == 1) & (events.event_type == 2)]


@pytest.mark.parametrize("offset,hit", [(-0.9, False), (-0.45, True), (0.45, True), (0.9, False)])
def test_plane_paraboloid_checks_length_in_tangent_frame(tmp_path, offset, hit):
    hits = trace_paraboloid(tmp_path / "parabola.rml", 0.0, offset)
    assert len(hits) == int(hit)
    if hit:
        assert 200 < abs(hits.iloc[0].position_z) < 350


@pytest.mark.parametrize("focusing", [True, False])
def test_paraboloid_pole_reflects_at_configured_grazing_angle(tmp_path, focusing):
    hit, = trace_paraboloid(
        tmp_path / "parabola.rml", 0.0, 0.0, focusing=focusing
    ).itertuples()
    assert hit.position_z == pytest.approx(0, abs=1e-6)
    assert hit.direction_y == pytest.approx(sin(GRAZING), abs=1e-9)


def test_paraboloid_uses_figure_rotation_to_set_sagittal_curvature(tmp_path):
    def direction(figure, coefficient):
        hit, = trace_paraboloid(
            tmp_path / "parabola.rml", 1.0, 0.0, figure, coefficient
        ).itertuples()
        return abs(hit.direction_x)

    assert direction(1, 1.0) == pytest.approx(0, abs=1e-10)
    rotational = direction(0, 0.0)
    assert rotational > 1e-5
    custom = direction(2, 0.25)
    assert 0 < custom < rotational
    assert direction(None, 0.25) == pytest.approx(custom)
