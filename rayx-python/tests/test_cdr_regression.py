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
