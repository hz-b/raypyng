"""Tests for symmetric, straight-through crystal frames saved by Ray-UI."""

from pathlib import Path

import numpy as np
import pytest

from raypyng.crystal import resolve_straight_crystal_pair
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
    np.testing.assert_allclose(
        between, float(second.distancePreceding.cdata) * reflected
    )
    np.testing.assert_allclose(exit_direction, entry, atol=1e-12)
    np.testing.assert_allclose(
        vector(downstream, "worldPosition") - vector(second, "worldPosition"),
        old_offset,
    )
    assert np.degrees(np.arcsin(abs(entry @ normals[0]))) == pytest.approx(
        81.34454855691951
    )
    assert not resolve_straight_crystal_pair(rml)


def test_si6_monitor_case_preserves_the_native_rml():
    rml = RMLFile(str(next(FIXTURES.rglob("AI-XPRESS_Si111_1st_hutch.rml"))))
    before = rml.xml()
    assert not resolve_straight_crystal_pair(rml)
    assert rml.xml() == before


def test_matname_reference_recovers_partially_updated_native_frames():
    path = str(next(FIXTURES.rglob("matname_dcm_Si111.rml")))
    reference = RMLFile(path)
    prepared = RMLFile(path)
    expected = RMLFile(path)
    for rml in (prepared, expected):
        for el in (rml.beamline.CR1, rml.beamline.CR2):
            el.grazingIncAngle.cdata = "81.34454855691951"
    prepared.beamline.CR2.worldYdirection.z.cdata = "-0.1"
    prepared.beamline.M3.worldPosition.y.cdata = "501"
    assert resolve_straight_crystal_pair(expected)
    assert resolve_straight_crystal_pair(prepared, reference)
    for name in ("CR1", "CR2", "M3", "DetectorAtFocus"):
        for key in ("worldPosition", "worldYdirection", "worldZdirection"):
            np.testing.assert_allclose(
                vector(getattr(prepared.beamline, name), key),
                vector(getattr(expected.beamline, name), key),
            )
