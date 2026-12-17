"""RML 2.0 support: parameter chapters, groups, motion and central numberRays."""

from __future__ import annotations

import os
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(1, str(SRC_DIR))

if "raypyng" not in sys.modules:
    package = types.ModuleType("raypyng")
    package.__path__ = [str(SRC_DIR / "raypyng")]
    sys.modules["raypyng"] = package

if "raypyng.runner" not in sys.modules:
    runner = types.ModuleType("raypyng.runner")

    class _DummyRunner:
        def __init__(self, *args, **kwargs):
            self._path = None

    class _DummyAPI:
        pass

    runner.RayUIRunner = _DummyRunner
    runner.RayUIAPI = _DummyAPI
    sys.modules["raypyng.runner"] = runner

from raypyng.rml import AmbiguousParameterError, GroupElement, RMLFile  # noqa: E402

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "rml"
RML2 = DATA_DIR / "rml2_group.rml"
RML1 = DATA_DIR / "dipole.rml"


def _canonical(element):
    return (
        element.tag,
        tuple(sorted(element.attrib.items())),
        (element.text or "").strip(),
        tuple(_canonical(child) for child in element),
    )


def test_version_and_objects_in_trace_order():
    rml = RMLFile(str(RML2))
    assert rml.version == "2.0"
    names = [oe.attributes().original()["name"] for oe in rml.beamline.objects()]
    assert names == ["Dipole", "Toroid", "Plane Mirror", "Plane Grating", "ImagePlane"]
    assert [g["name"] for g in rml.beamline.groups()] == ["PGM"]


def test_motion_node_does_not_break_name_lookup():
    beamline = RMLFile(str(RML2)).beamline
    assert beamline.Dipole["type"] == "Dipole"
    assert "Toroid" in dir(beamline)
    assert not hasattr(beamline, "DoesNotExist")


def test_parameters_are_found_in_chapters():
    beamline = RMLFile(str(RML2)).beamline
    assert beamline.Toroid.grazingIncAngle.cdata == "4"
    assert beamline.Toroid.reflectivityType.cdata == "0"
    assert beamline.Dipole.photonEnergy.cdata == "1000"
    assert "grazingIncAngle" in dir(beamline.Toroid)
    assert [p["id"] for p in beamline.Toroid.parameters()] == [
        "distancePreceding",
        "grazingIncAngle",
        "alignmentError",
        "worldPosition",
        "reflectivityType",
        "slopeError",
    ]


def test_paths_skip_chapters_and_groups():
    beamline = RMLFile(str(RML2)).beamline
    assert beamline.Toroid.grazingIncAngle.get_full_path() == "lab.beamline.Toroid.grazingIncAngle"
    mirror = beamline.PlaneMirror
    assert mirror.grazingIncAngle.get_full_path() == "lab.beamline.PlaneMirror.grazingIncAngle"
    assert beamline.PGM.anchorPosition.get_full_path() == "lab.beamline.PGM.anchorPosition"


def test_group_members_and_own_parameters():
    beamline = RMLFile(str(RML2)).beamline
    group = beamline.PGM
    assert isinstance(group, GroupElement)
    assert group.PlaneGrating.lineDensity.cdata == "1200"
    assert group.anchorPosition.z.cdata == "10000"
    assert beamline.PlaneGrating is group.PlaneGrating
    assert [m["name"] for m in group.members()] == ["PlaneMirror", "PlaneGrating"]


def test_number_rays_is_central_alias_for_sources():
    rml = RMLFile(str(RML2))
    central = rml.number_rays()
    assert central.get_full_path() == "lab.tracing.numberRays"
    assert rml.beamline.Dipole.numberRays is central
    assert [s["name"] for s in rml.sources()] == ["Dipole"]
    assert not hasattr(rml.beamline.Toroid, "numberRays")

    rml.beamline.Dipole.numberRays.cdata = "5"
    root = ET.fromstring(rml.xml())
    assert root.find("tracing/param[@id='numberRays']").text == "5"
    assert root.find(".//object[@name='Dipole']//param[@id='numberRays']") is None


def test_number_rays_falls_back_to_source_in_rml1():
    rml = RMLFile(str(RML1))
    assert rml.tracing is None
    assert rml.number_rays().get_full_path() == "lab.beamline.Dipole.numberRays"
    assert rml.number_rays() is rml.beamline.Dipole.numberRays


def test_tracing_wins_over_source_local_number_rays(tmp_path):
    text = RML2.read_text().replace(
        '<param id="photonEnergy" unit="eV" enabled="T">1000</param>',
        '<param id="photonEnergy" unit="eV" enabled="T">1000</param>\n'
        '        <param id="numberRays">7</param>',
    )
    path = tmp_path / "both.rml"
    path.write_text(text)
    rml = RMLFile(str(path))
    assert rml.beamline.Dipole.numberRays.cdata == "20000"
    assert rml.number_rays().cdata == "20000"


def test_parameter_in_two_chapters_is_ambiguous(tmp_path):
    text = RML2.read_text().replace(
        '<param id="slopeError" comment="No" enabled="T">1</param>\n'
        "      </opticalSurfaceProperties>\n    </object>\n    <group",
        '<param id="slopeError" comment="No" enabled="T">1</param>\n'
        '        <param id="grazingIncAngle" enabled="T">5</param>\n'
        "      </opticalSurfaceProperties>\n    </object>\n    <group",
    )
    path = tmp_path / "ambiguous.rml"
    path.write_text(text)
    rml = RMLFile(str(path))
    with pytest.raises(AmbiguousParameterError):
        _ = rml.beamline.Toroid.grazingIncAngle


def test_round_trip_preserves_document():
    rml = RMLFile(str(RML2))
    assert _canonical(ET.fromstring(rml.xml())) == _canonical(ET.parse(RML2).getroot())


def test_world_parameters_are_readouts():
    beamline = RMLFile(str(RML2)).beamline
    assert beamline.Toroid.worldPosition.is_readout()
    assert beamline.PGM.worldMechanicalPosition.is_readout()
    assert not beamline.Toroid.grazingIncAngle.is_readout()


def _sim():
    from raypyng.simulate import Simulate

    return Simulate(str(RML2), hide=True)


def test_simulate_toggles_reach_group_members():
    sim = _sim()
    sim.reflectivity(True)
    sim.slope_errors(True)
    sim.alignment_errors(True)
    for name in ("Toroid", "PlaneMirror", "PlaneGrating"):
        oe = getattr(sim.rml.beamline, name)
        assert oe.reflectivity_enabled
        assert oe.slope_error_enabled
        assert oe.alignment_error_enabled


def test_simulate_rejects_readout_scan():
    sim = _sim()
    with pytest.raises(ValueError, match="readout"):
        sim.params = [{sim.rml.beamline.Toroid.worldPosition: [1, 2]}]


def test_simulate_param_files_use_flat_names(tmp_path):
    sim = _sim()
    beamline = sim.rml.beamline
    sim.params = [
        {beamline.PlaneGrating.lineDensity: [1200, 600]},
        {beamline.Dipole.numberRays: [100]},
    ]
    sim._save_parameters_to_file(str(tmp_path))
    names = sorted(os.listdir(tmp_path))
    assert names == [
        "input_param_PlaneGrating_lineDensity.dat",
        "input_param_tracing_numberRays.dat",
    ]
