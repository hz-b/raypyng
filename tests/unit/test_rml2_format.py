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
    assert (
        beamline.Toroid.grazingIncAngle.get_full_path()
        == "lab.beamline.Toroid.grazingIncAngle"
    )
    mirror = beamline.PlaneMirror
    assert (
        mirror.grazingIncAngle.get_full_path()
        == "lab.beamline.PlaneMirror.grazingIncAngle"
    )
    assert (
        beamline.PGM.anchorPosition.get_full_path() == "lab.beamline.PGM.anchorPosition"
    )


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


# Unmodified RAY-UI b882a34c (beamrelativepose/rml200) and rml-format
# 63ec8cc (bindings/rml-xml/examples) files, kept local for offline CI.
RML200 = DATA_DIR / "rml200"


@pytest.mark.parametrize(
    "filename",
    [
        "sx700-canonical.rml",
        "source-point.rml",
        "source-dipole.rml",
        "optical-vls-grating.rml",
        "optical-lens-component.rml",
    ],
)
def test_real_200_roundtrip(filename, tmp_path):
    source = RML200 / filename
    rml = RMLFile(source)
    assert rml.version == "2.0.0"
    out = tmp_path / filename
    rml.write(out)
    assert _canonical(ET.parse(source).getroot()) == _canonical(
        ET.fromstring(RMLFile(out).xml())
    )


def test_sx700_edits(tmp_path):
    source = RML200 / "sx700-canonical.rml"
    rml = RMLFile(source)
    expected = ET.parse(source).getroot()
    b = rml.beamline
    assert b.PGM.PlaneGrating is b.PlaneGrating
    assert b.Dipole.numberRays is rml.number_rays()
    for param, value in [
        (b.Dipole.photonEnergy, "120"),
        (b.Toroid.grazingIncAngle, "5"),
        (b.PGM.anchorAzimuth, "170"),
        (b.PGM.PlaneGrating.lineDensity, "1100"),
    ]:
        param.cdata = value
        expected.find(f".//param[@id='{param['id']}']").text = value
    rml.set_number_rays(6789)
    expected.find("tracing/param").text = "6789"
    out = tmp_path / source.name
    rml.write(out)
    assert _canonical(ET.fromstring(RMLFile(out).xml())) == _canonical(expected)


@pytest.mark.parametrize(
    "name,ref", [("source-point", "synthetic-point"), ("source-dipole", "dipole")]
)
def test_typed_source(name, ref):
    rml = RMLFile(RML200 / (name + ".rml"))
    assert rml.sources() == rml.beamline.objects()
    assert rml.sources()[0].numberRays is rml.number_rays()
    assert rml.tracing.sourceRef.cdata == ref


@pytest.mark.parametrize(
    "name,model,path",
    [
        ("source-dipole", "sourceModel", "emission/spectralSelection/photonEnergy"),
        ("optical-vls-grating", "opticalModel", "design/designEnergy"),
    ],
)
def test_model_edit(name, model, path, tmp_path):
    def parameter(doc):
        return getattr(doc.beamline.objects()[0], model).parameter(path)

    rml = RMLFile(RML200 / (name + ".rml"))
    parameter(rml).cdata = "345"
    out = tmp_path / "edit.rml"
    rml.write(out)
    assert parameter(RMLFile(out)).cdata == "345"


def test_component_surfaces(tmp_path):
    rml = RMLFile(RML200 / "optical-lens-component.rml")
    assert rml.beamline is None and rml.number_rays() is None
    model = rml.component.objects()[0].opticalModel
    with pytest.raises(AmbiguousParameterError):
        model.parameter("geometry/opticalSurface/radius")
    # Change only the spelling: the design fixes both radii.
    model.surface("exit").parameter("radius").cdata = "50.0"
    out = tmp_path / "lens.rml"
    rml.write(out)
    model = RMLFile(out).component.objects()[0].opticalModel
    assert model.surface("entrance").parameter("radius").cdata == "50"
    assert model.surface("exit").parameter("radius").cdata == "50.0"


@pytest.mark.parametrize("bad", ["-1", "1.5", "2147483648", "NaN", "inf", "abc"])
def test_bad_count_preserves_file(bad, tmp_path):
    rml = RMLFile(RML200 / "source-point.rml")
    out = tmp_path / "source.rml"
    rml.write(out)
    before = out.read_bytes()
    rml.number_rays().cdata = bad
    with pytest.raises(ValueError, match="numberRays"):
        rml.write(out)
    assert out.read_bytes() == before


def test_count_limits_and_legacy():
    for source in [RML1, RML200 / "source-point.rml"]:
        rml = RMLFile(source)
        for count in (0, 2147483647):
            rml.set_number_rays(count)
            assert rml.number_rays().cdata == str(count)
        with pytest.raises(ValueError):
            rml.set_number_rays(-1)


@pytest.mark.parametrize("field", ["numberRays", "unknown"])
def test_invalid_tracing_read(field, tmp_path):
    path = tmp_path / "invalid.rml"
    path.write_text(
        (RML200 / "source-point.rml").read_text().replace("sourceRef", field)
    )
    with pytest.raises(ValueError, match="tracing"):
        RMLFile(path)
