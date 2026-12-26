"""Full SX700 comparison with one RML 2.0.0-capable RAY-UI installation.

Set RAYUI_PATH to the installation directory (on macOS, the directory
containing Ray-UI.app). Each trace runs in a fresh background process.
"""

from io import BytesIO
from pathlib import Path
from shutil import copyfile

import numpy as np
import pytest

from raypyng import RMLFile
from raypyng.runner import RayUIAPI, RayUIRunner

pytestmark = pytest.mark.requires_ray_ui

SX700 = Path(__file__).parents[1] / "data/rml/rml200/sx700-canonical.rml"
ELEMENTS = ["Dipole", "Toroid", "Plane Mirror", "Plane Grating", "Cylinder", "Slit"]
FIELDS = tuple("RN RS RO OX OY OZ DX DY DZ EN PL S0 S1 S2 S3".split())


def _trace(rayui_path, path):
    try:
        runner = RayUIRunner(ray_path=rayui_path)
    except FileNotFoundError as exc:
        pytest.skip(f"RAY-UI executable missing: {exc}")
    runner.run()
    try:
        api = RayUIAPI(runner)
        assert api.load(str(path))
        assert api.beamline_elements() == ELEMENTS
        assert api.trace(analyze=True)
        results = {}
        for element in ELEMENTS:
            scalars = api.results(element)
            assert scalars and all("=" in entry for entry in scalars), element
            raw = api.rawdata(element, "RawRaysOutgoing")
            rays = np.load(BytesIO(raw), allow_pickle=False)
            assert rays.dtype.names == FIELDS, element
            assert rays.ndim == 1 and rays.size > 0, element
            results[element] = scalars, rays
        assert results["Dipole"][1].size == 20_000
        assert results["Slit"][1].size < 20_000
        return results
    finally:
        runner.kill()


def _compare(reference, actual, label):
    for element in ELEMENTS:
        context = f"{label}: {element}"
        expected_scalars, expected = reference[element]
        scalars, rays = actual[element]
        assert rays.shape == expected.shape, context
        assert rays.dtype == expected.dtype, context
        # Include signed zeros and NaN payloads in the bitwise comparison.
        for field in FIELDS:
            np.testing.assert_array_equal(
                rays[field].view("<u8"),
                expected[field].view("<u8"),
                err_msg=f"{context}, {field} (float64 bits)",
            )
        assert sorted(scalars) == sorted(expected_scalars), context


def test_sx700_roundtrip(rayui_path, tmp_path):
    original = tmp_path / "original.rml"
    copyfile(SX700, original)
    rewritten = tmp_path / "roundtrip.rml"
    RMLFile(original).write(rewritten)
    reference = _trace(rayui_path, original)
    rewritten_results = _trace(rayui_path, rewritten)
    _compare(reference, _trace(rayui_path, original), "original repeatability")
    _compare(reference, rewritten_results, "RML 2.0.0 roundtrip")
