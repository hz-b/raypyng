"""Regression test for the selected plane of a saved image-plane bundle."""

import xml.etree.ElementTree as ET

import pytest
import rayx

from test_aperture import aperture_rml


def bundle_rml(path, position):
    tree = ET.parse(aperture_rml(path, 0, 0))
    bundle = tree.find(".//object[@name='FieldStop']")
    bundle.set("name", "FocusScreen")
    bundle.set("type", "ImagePlaneBundle")
    for child in list(bundle):
        if not child.get("id").startswith("world"):
            bundle.remove(child)
    bundle.find("param[@id='worldPosition']/z").text = str(position)
    for name, value in {
        "startDistanceBundle": 900,
        "endDistanceBundle": 1100,
        "numberOfImages": 3,
        "currentPosition": position,
        "currentPositionValue": position,
        "numberOfRays": 10000,
    }.items():
        ET.SubElement(bundle, "param", id=name, enabled="T").text = str(value)
    tree.write(path, encoding="utf-8")
    return path


@pytest.mark.parametrize("position", [900, 1100])
def test_bundle_traces_at_saved_selection(tmp_path, position):
    path = bundle_rml(tmp_path / "bundle.rml", position)
    beamline = rayx.import_beamline(str(path))
    assert [(el.name, el.type) for el in beamline.elements] == [
        ("FocusScreen", rayx.ElementType.IMAGE_PLANE)
    ]
    rays = beamline.trace(sequential=True, seed=42, device_type=rayx.DeviceType.Cpu)
    events = rayx.rays_to_df(rays)
    outgoing = events[(events.object_id == 1) & (events.event_type == 2)]
    assert len(outgoing) == 1
    assert outgoing.iloc[0].optical_path_length == pytest.approx(position)


@pytest.mark.parametrize("separation, expected", [(-1e-10, 1), (-0.01, 0), (0, 1)])
def test_sequential_image_plane_can_share_previous_plane(
    tmp_path, separation, expected
):
    from copy import deepcopy

    path = bundle_rml(tmp_path / "coincident.rml", 900)
    tree = ET.parse(path)
    line = tree.find("beamline")
    detector = deepcopy(line.find("object[@name='FocusScreen']"))
    detector.set("name", "Detector")
    detector.find("param[@id='worldPosition']/z").text = str(900 + separation)
    line.append(detector)
    tree.write(path, encoding="utf-8")
    beamline = rayx.import_beamline(str(path))
    rays = beamline.trace(sequential=True, seed=42, device_type=rayx.DeviceType.Cpu)
    events = rayx.rays_to_df(rays)
    outgoing = events[(events.object_id == 2) & (events.event_type == 2)]
    assert len(outgoing) == expected
