"""Tests for symmetric, straight-through crystal frames saved by Ray-UI."""

from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from raypyng.crystal import resolve_straight_crystal_pair
from raypyng.rayx_runner import _separate_crystal_monitors
from raypyng.rml import RMLFile

FIXTURES = Path(__file__).parents[1] / "manual_tests/parity/fixtures"


def vector(element, key):
    param = getattr(element, key)
    return np.array([float(getattr(param, axis).cdata) for axis in "xyz"])


def test_matname_symmetric_pair_restores_forward_exit_and_is_idempotent():
    rml = RMLFile(str(next(FIXTURES.rglob("matname_dcm_Si111.rml"))))
    first, second = rml.beamline.CR1, rml.beamline.CR2
    downstream = rml.beamline.M3
    # Match the saved 2 keV symmetric reference before importing the pair.
    for el in (first, second):
        el.grazingIncAngle.cdata = "81.34454855691951"
    entry = vector(first, "worldZdirection")
    old_offset = vector(downstream, "worldPosition") - vector(second, "worldPosition")
    assert resolve_straight_crystal_pair(rml)
    normals = [vector(el, "worldYdirection") for el in (first, second)]
    reflected = entry - 2 * (entry @ normals[0]) * normals[0]
    exit_direction = reflected - 2 * (reflected @ normals[1]) * normals[1]
    between = vector(second, "worldPosition") - vector(first, "worldPosition")
    np.testing.assert_allclose(between, float(second.distancePreceding.cdata) * reflected)
    np.testing.assert_allclose(exit_direction, entry, atol=1e-12)
    np.testing.assert_allclose(
        vector(downstream, "worldPosition") - vector(second, "worldPosition"),
        old_offset,
    )
    assert np.degrees(np.arcsin(abs(entry @ normals[0]))) == pytest.approx(81.34454855691951)
    assert not resolve_straight_crystal_pair(rml)


@pytest.mark.parametrize(
    "filename",
    [
        "AI-XPRESS_Si111_1st_hutch.rml",
        "AI-XPRESS_Si111_2nd_hutch.rml",
        "AI-XPRESS_Si311_1st_hutch.rml",
        "AI-XPRESS_Si311_2nd_hutch.rml",
    ],
)
def test_si6_coincident_bundle_keeps_its_sampling_plane(filename):
    path = str(next(FIXTURES.rglob(filename)))
    reference = RMLFile(path)
    rml = RMLFile(path)
    bundle = rml.beamline.ImagePlaneBundle
    before = vector(bundle, "worldPosition"), vector(bundle, "worldZdirection")
    first, second = rml.beamline.CR1, rml.beamline.CR2
    for crystal in (first, second):
        crystal.grazingIncAngle.cdata = str(float(crystal.grazingIncAngle.cdata) + 2.0)
    assert resolve_straight_crystal_pair(rml, reference)
    normal = vector(first, "worldYdirection")
    incoming = before[1]
    np.testing.assert_allclose(vector(bundle, "worldPosition"), before[0])
    np.testing.assert_allclose(vector(bundle, "worldZdirection"), incoming)
    assert np.degrees(np.arcsin(abs(incoming @ normal))) == pytest.approx(
        float(first.grazingIncAngle.cdata)
    )
    reflected = incoming - 2 * (incoming @ normal) * normal
    np.testing.assert_allclose(
        vector(second, "worldPosition") - vector(first, "worldPosition"),
        float(second.distancePreceding.cdata) * reflected,
    )


def test_matname_reference_recovers_partially_updated_native_frames():
    path = str(next(FIXTURES.rglob("matname_dcm_Si111.rml")))
    reference = RMLFile(path)
    prepared = RMLFile(path)
    expected = RMLFile(path)
    for rml in (prepared, expected):
        for el in (rml.beamline.CR1, rml.beamline.CR2):
            el.grazingIncAngle.cdata = "30.90262710535248"
    first = prepared.beamline.CR1
    angle = np.deg2rad(7.263675338590307)
    y = vector(first, "worldYdirection")
    z = vector(first, "worldZdirection")
    for key, values in (
        ("worldYdirection", y * np.cos(angle) - z * np.sin(angle)),
        ("worldZdirection", z * np.cos(angle) + y * np.sin(angle)),
    ):
        for axis, value in zip("xyz", values, strict=True):
            getattr(getattr(first, key), axis).cdata = str(value)
    prepared.beamline.CR2.worldYdirection.z.cdata = "-0.1"
    prepared.beamline.M3.worldPosition.y.cdata = "501"
    assert resolve_straight_crystal_pair(expected)
    assert resolve_straight_crystal_pair(prepared, reference)
    assert not resolve_straight_crystal_pair(prepared, reference)
    for name in ("CR1", "CR2", "M3", "DetectorAtFocus"):
        for key in ("worldPosition", "worldYdirection", "worldZdirection"):
            np.testing.assert_allclose(
                vector(getattr(prepared.beamline, name), key),
                vector(getattr(expected.beamline, name), key),
            )


@pytest.mark.parametrize("shift_mm", [0.0, 1.0])
def test_only_coincident_bundle_is_exported_from_a_trace_prefix(tmp_path, shift_mm):
    template = next(FIXTURES.rglob("AI-XPRESS_Si111_1st_hutch.rml"))
    tree = ET.parse(template)
    monitor = tree.find(".//object[@type='ImagePlaneBundle']")
    z = monitor.find("param[@id='worldPosition']/z")
    z.text = str(float(z.text) - shift_mm)
    path = tmp_path / "beamline.rml"
    tree.write(path)
    prefixes = _separate_crystal_monitors(path)
    physical = ET.parse(path)
    assert physical.find(".//object[@name='CR1']") is not None
    if shift_mm:
        assert not prefixes
        assert physical.find(".//object[@type='ImagePlaneBundle']") is not None
    else:
        assert physical.find(".//object[@type='ImagePlaneBundle']") is None
        prefix = ET.fromstring(prefixes["ImagePlaneBundle"])
        assert prefix.find(".//object[@type='ImagePlaneBundle']") is not None
        assert prefix.find(".//object[@name='CR1']") is None


def test_passive_bundle_matches_prefix_without_changing_detector(tmp_path, monkeypatch):
    from raypyng.rayx_runner import RayXAPI
    import pandas as pd

    rayx = pytest.importorskip("rayx")
    if not getattr(rayx, "passive_monitors", False):
        pytest.skip("Needs native passive monitors")
    tree = ET.parse(next(FIXTURES.rglob("AI-XPRESS_Si111_1st_hutch.rml")))
    tree.find(".//param[@id='numberRays']").text = "4096"
    path = tmp_path / "passive.rml"
    tree.write(path, encoding="utf-8")
    path.write_text(rayx.resolve_rml(str(path)))
    targets = ["ImagePlaneBundle", "CR1", "CR2", "DetectorAtFocus"]
    def collect(passive):
        monkeypatch.setattr(rayx, "passive_monitors", passive)
        api = RayXAPI(seed=105, threads=1)
        api.load(str(path))
        assert bool(api._monitor_prefixes) != passive
        api.trace(record_objects=targets)
        return [api.outgoing(name) for name in targets]
    for old, new in zip(collect(False), collect(True), strict=True):
        assert len(old) > 0
        pd.testing.assert_frame_equal(old, new, check_exact=True)
