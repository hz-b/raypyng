"""Portable geometry references and fixed-seed CPU regressions. No Ray-UI runtime."""
import gzip
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import rayx


def frames(root):
    result = {}
    for obj in root.findall(".//object"):
        params = {p.get("id"): p for p in obj.iter("param")}
        result[obj.get("name")] = [
            [float(params[key].findtext(axis)) for axis in "xyz"]
            for key in ("worldPosition", "worldXdirection", "worldYdirection", "worldZdirection")
        ]
    return result


DATA = Path(__file__).parent / "res" / "cdr.json.gz"
with gzip.open(DATA, "rt") as stream:
    CASES = json.load(stream)["cases"]


@pytest.mark.parametrize("index", CASES)
def test_development_geometry(index, tmp_path):
    case = CASES[index]
    path = tmp_path / "input.rml"
    path.write_text(case["rml"])
    resolved = rayx.resolve_rml(str(path))
    assert path.read_text() == case["rml"]
    actual = frames(ET.fromstring(resolved))
    assert actual.keys() == case["frames"].keys()
    for name, expected in case["frames"].items():
        np.testing.assert_allclose(actual[name][0], expected[0], atol=1e-5, rtol=0, err_msg=name)
        np.testing.assert_allclose(actual[name][1:], expected[1:], atol=1e-8, rtol=0, err_msg=name)
    path.write_text(resolved)
    assert frames(ET.fromstring(rayx.resolve_rml(str(path)))) == actual


def fixture_path(tmp_path, index, rays=2048):
    path = tmp_path / (index + ".rml")
    tree = ET.fromstring(CASES[index]["rml"])
    tree.find(".//param[@id='numberRays']").text = str(rays)
    ET.ElementTree(tree).write(path, encoding="utf-8")
    return path


def trace(bl, threads=1, **kwargs):
    return rayx.rays_to_df(bl.trace(sequential=True, seed=8152, threads=threads,
                                    device_type=rayx.DeviceType.Cpu, **kwargs))


@pytest.mark.parametrize("index", ["001", "073", "088"])
def test_seeded_cpu_reference(index, tmp_path):
    path = fixture_path(tmp_path, index)
    path.write_text(rayx.resolve_rml(str(path)))
    bl = rayx.import_beamline(str(path))
    df = trace(bl)
    golden = CASES[index]["trace"][rayx.get_info()["material_priority"]]
    assert len(df) == golden["events"]
    for field, values in golden["fields"].items():
        np.testing.assert_allclose(np.abs(df[field].to_numpy()).sum(), values, rtol=1e-10, atol=1e-10)
    for count in (1, 2):
        other = trace(bl, threads=count)
        for col in df:
            np.testing.assert_allclose(df[col], other[col], rtol=1e-12, atol=1e-12, err_msg=col)


@pytest.mark.parametrize("index,energies", [("001", (500, 3500)), ("073", (300, 2200)), ("088", (10000, 30000))])
def test_live_scan(index, energies, tmp_path):
    path = fixture_path(tmp_path, index, 256)
    original = path.read_bytes()
    bl = rayx.import_beamline(str(path))
    assert bl.geometry_mode == "legacy"
    source = bl.sources[0]
    downstream = bl.elements[-1]
    for energy in (*energies, energies[0]):
        bl.set_photon_energy(energy)
        assert bl.geometry_dirty
        result = trace(bl)
        assert source.energy == energy
        assert not bl.geometry_dirty
        assert downstream is bl.elements[-1]
        root = ET.fromstring(original)
        root.find(".//param[@id='photonEnergy']").text = str(energy)
        other = tmp_path / "fresh.rml"
        ET.ElementTree(root).write(other, encoding="utf-8")
        other.write_text(rayx.resolve_rml(str(other)))
        assert frames(ET.fromstring(bl.to_rml())) == frames(ET.parse(other))
        np.testing.assert_allclose(result, trace(rayx.import_beamline(str(other))))
        bl.set_photon_energy(energy)
        assert not bl.geometry_dirty
    assert path.read_bytes() == original
    source.energy = energies[-1]
    assert bl.geometry_dirty
    bl.update_geometry()
    assert source.energy == energies[-1]


def test_manual_and_failed_update(tmp_path):
    path = fixture_path(tmp_path, "001")
    manual = rayx.import_beamline(str(path), geometry="manual")
    with pytest.raises(ValueError):
        manual.set_photon_energy(1200)
    bl = rayx.import_beamline(str(path), geometry="auto")
    mirror = bl["M2"]
    z = mirror.position.z
    bl.set_parameter("PG", "cFactor", 1)
    with pytest.raises(ValueError):
        trace(bl)
    assert bl.geometry_dirty and mirror.position.z == z
    bl.set_parameter("PG", "cFactor", 3)
    bl.update_geometry()
    assert mirror.position.z != z
    assert not bl.geometry_dirty


@pytest.mark.parametrize("size", [31, 32, 33, 2048])
def test_selective_recording_matches_full(size, tmp_path):
    bl = rayx.import_beamline(str(fixture_path(tmp_path, "001", size)), geometry="auto")
    df = trace(bl)
    end = bl.elements[-1].name
    indices = [0, len(bl.elements)]
    expected = df.loc[df.object_id.isin(indices)].reset_index(drop=True)
    selected = trace(bl, record_objects=[end, bl.sources[0].name])
    assert selected.equals(expected)
    attrs = ["energy", "path_id", "path_event_id", "object_id"]
    subset = trace(bl, record_objects=[end], record_attributes=attrs)
    expected = expected.loc[expected.object_id != 0, attrs].reset_index(drop=True)
    assert subset[attrs].equals(expected)
    with pytest.raises(ValueError):
        trace(bl, record_objects=["missing"])
    with pytest.raises(ValueError):
        trace(bl, record_attributes=["missing"])


with gzip.open(DATA.with_name("mounts.json.gz"), "rt") as stream:
    VARIANTS = json.load(stream)


@pytest.mark.parametrize("index", VARIANTS)
def test_development_mounts(index, tmp_path):
    case = VARIANTS[index]
    path = tmp_path / "input.rml"
    path.write_text(case["rml"])
    root = ET.fromstring(rayx.resolve_rml(str(path)))
    actual = frames(root)
    for name, expected in case["frames"].items():
        np.testing.assert_allclose(actual[name][0], expected[0], atol=1e-5, rtol=0, err_msg=name)
        np.testing.assert_allclose(actual[name][1:], expected[1:], atol=1e-8, rtol=0, err_msg=name)
    for crystal in root.findall(".//object[@type='Crystal']"):
        for key, expected in case["crystal"].items():
            value = float(crystal.findtext(f".//param[@id='{key}']"))
            tolerance = 3e-6 if key.startswith("structureFactor") else 1e-10
            assert value == pytest.approx(expected, abs=tolerance)


def test_nested_group_preserves_hierarchy_and_updates(tmp_path):
    path = fixture_path(tmp_path, "001", 64)
    t = ET.parse(path)
    line = t.find("beamline")
    objects = list(line)
    nested = ET.SubElement(ET.SubElement(line, "group"), "group")
    for obj in objects:
        line.remove(obj)
        nested.append(obj)
    t.write(path, encoding="utf-8")
    bl = rayx.import_beamline(str(path), geometry="auto")
    bl.set_photon_energy(500)
    result = ET.fromstring(bl.to_rml())
    assert result.find("beamline/group/group/object") is not None
    np.testing.assert_allclose(frames(result)["PG"], CASES["000"]["frames"]["PG"], atol=1e-8, rtol=0)


@pytest.mark.parametrize("index", ["type2", "type3", "type4", "type5", "type6", "type7", "gradient", "offset"])
def test_crystal_variants_import_and_trace(index, tmp_path):
    path = tmp_path / "crystal.rml"
    path.write_text(VARIANTS[index]["rml"])
    bl = rayx.import_beamline(str(path), geometry="auto")
    rays = trace(bl, record_objects=["Dipole", "CR1"])
    assert (rays.event_type == 1).sum() == 500
    assert np.isfinite(rays.energy).all()


def test_development_chapters_and_shared_ray_count(tmp_path):
    path = fixture_path(tmp_path, "001", 500)
    root = ET.parse(path).getroot()
    root.find("version").text = "2.0"
    tracing = ET.Element("tracing")
    root.insert(1, tracing)
    source = root.find(".//object")
    count = source.find("param[@id='numberRays']")
    source.remove(count)
    tracing.append(count)
    for obj in root.iter("object"):
        props = ET.SubElement(obj, "opticalSourceProperties" if obj is source else "opticalSurfaceProperties")
        for param in obj.findall("param"):
            obj.remove(param)
            props.append(param)
    ET.ElementTree(root).write(path)
    bl = rayx.import_beamline(str(path), geometry="auto")
    assert bl.sources[0].numberOfRays == 500
    with pytest.raises(ValueError):
        bl.set_parameter(source.get("name"), "numberRays", 1.5)
    bl.set_parameter(source.get("name"), "numberRays", 77)
    bl.set_photon_energy(1200)
    saved = ET.fromstring(bl.to_rml())
    assert saved.find("tracing/param").text == "77"
    assert saved.find(".//opticalSourceProperties/param[@id='photonEnergy']").text == "1200"
    assert bl.sources[0].numberOfRays == 77
    assert len(trace(bl)) >= 77
