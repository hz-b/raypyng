"""Finite ellipsoid mirrors occupy only the branch through the design point."""

from math import cos, radians, sin, sqrt
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
import rayx


FIXTURES = (
    Path(__file__).resolve().parents[1] / "extern/rayx/Intern/rayx-core/tests/input"
)


def trace_ellipsoid(path, entrance, exit_arm, grazing, far, figure):
    tree = ET.parse(FIXTURES / "PointSourceHardEdge.rml")
    beamline = tree.find(".//beamline")
    source = beamline.find("object")
    for following in list(beamline)[1:]:
        beamline.remove(following)
    source.find("param[@id='numberRays']").text = "1"
    for key in (
        "sourceWidth",
        "sourceHeight",
        "sourceDepth",
        "horDiv",
        "verDiv",
        "energySpread",
    ):
        source.find(f"param[@id='{key}']").text = "0"

    mirror = ET.parse(FIXTURES / "Ellipsoid.rml").find(".//object[@type='Ellipsoid']")
    beamline.append(mirror)
    angle = radians(grazing)
    for key, value in {
        "entranceArmLength": entrance,
        "exitArmLength": exit_arm,
        "designGrazingIncAngle": grazing,
        "grazingIncAngle": grazing,
        "longHalfAxisA": (entrance + exit_arm) / 2,
        "shortHalfAxisB": sqrt(entrance * exit_arm) * sin(angle),
        "figureRotation": figure,
        "reflectivityType": 0,
    }.items():
        mirror.find(f"param[@id='{key}']").text = str(value)

    # At z=0 the two roots project to the same point in the rectangular
    # aperture. Find the second one independently from the focal distances.
    y = 0.0
    if far:
        lo, hi = 0.0, 3 * max(entrance, exit_arm) * sin(angle)
        for _ in range(60):
            y = (lo + hi) / 2
            distance = sum(
                sqrt((y - arm * sin(angle)) ** 2 + (arm * cos(angle)) ** 2)
                for arm in (entrance, exit_arm)
            )
            if distance < entrance + exit_arm:
                lo = y
            else:
                hi = y
    # Aim from inside the ellipse at the chosen root, keeping the source on +Z.
    tilt = -angle if far else angle
    for key, vector in {
        "worldPosition": (0, -y * cos(tilt), 500 + y * sin(tilt)),
        "worldXdirection": (1, 0, 0),
        "worldYdirection": (0, cos(tilt), -sin(tilt)),
        "worldZdirection": (0, sin(tilt), cos(tilt)),
    }.items():
        for coordinate, value in zip(
            mirror.find(f"param[@id='{key}']"), vector, strict=True
        ):
            coordinate.text = str(value)
    tree.write(path, encoding="utf-8")
    rays = rayx.import_beamline(str(path)).trace(
        sequential=True, seed=42, device_type=rayx.DeviceType.Cpu
    )
    events = rayx.rays_to_df(rays)
    return events[(events.object_id == 1) & (events.event_type == 2)]


@pytest.mark.parametrize(
    "entrance,exit_arm,grazing,figure", [(1000, 1000, 5, 0), (9500, 600, 0.75, 1)]
)
@pytest.mark.parametrize("far", [False, True])
def test_ellipsoid_design_branch(tmp_path, entrance, exit_arm, grazing, figure, far):
    hits = trace_ellipsoid(
        tmp_path / "mirror.rml", entrance, exit_arm, grazing, far, figure
    )
    if far:
        assert hits.empty
    else:
        assert len(hits) == 1
        assert hits.position_y.iloc[0] == pytest.approx(0, abs=1e-8)
