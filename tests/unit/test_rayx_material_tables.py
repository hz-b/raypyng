"""Compile the optional local engine to check the native table regressions."""
from pathlib import Path
import shutil
import subprocess
import sys

import numpy as np
import pytest


def test_local_rayx_material_tables(tmp_path):
    root = Path(__file__).parents[2]
    engine = root / 'rayx-python/extern/rayx'
    if not shutil.which('clang++') or not (engine / 'Intern/rayx-core/src').is_dir():
        pytest.skip('Requires clang++ and the optional populated RayX checkout')
    # A clang++ executable can be present without compatible standard headers.
    probe = subprocess.run(
        ['clang++', '-std=c++23', '-x', 'c++', '-fsyntax-only', '-'],
        input='#include <vector>\n', text=True, capture_output=True,
    )
    if probe.returncode:
        pytest.skip(f'C++23 standard library unavailable: {probe.stderr[:500]}')
    subprocess.run([sys.executable, str(root / 'tests/manual_tests/rayx_comparison/diagnose_optics.py'),
                    '--engine-root', str(engine), '--output', str(tmp_path)], check=True)
    rows = [line.split(',') for line in (tmp_path / 'current.csv').read_text().splitlines()]
    counts = [row for row in rows if row[0] == 'nff-rows']
    assert len(counts) == 3
    assert all(int(row[3]) > 400 for row in counts)
    first = next(row for row in rows if row[0] == 'molecule-first-row')
    assert float(first[1]) > 30
    for energy in ['200', '1500', '2200']:
        actual = next(row for row in rows if row[:2] == ['molecule-current', energy])
        expected = next(row for row in rows if row[:2] == ['molecule-correct', energy])
        np.testing.assert_allclose(np.array(actual[2:], dtype=float), np.array(expected[2:], dtype=float), rtol=1e-10)

    # Only the overlap region changes. At 20 eV Palik must still win,
    # and at 2200 eV the Pt Palik table has already ended.
    def platinum(path):
        result = {}
        for line in path.read_text().splitlines():
            if line.startswith("platinum,"):
                _, energy, n, k = line.split(",")
                result[float(energy)] = complex(float(n), float(k))
        return result

    palik = platinum(tmp_path / "current.csv")
    henke = platinum(tmp_path / "henke.csv")
    assert palik[20] == henke[20]
    assert palik[2200] == henke[2200]
    assert palik[650] != henke[650]
    angle = np.deg2rad(2.00416)
    normal = np.sqrt(henke[650] ** 2 - np.cos(angle) ** 2)
    amplitude = (np.sin(angle) - normal) / (np.sin(angle) + normal)
    attenuation = np.exp(-2 * (2 * np.pi * 650 / 1239.84 * 0.3) ** 2 * np.sin(angle) * normal)
    assert abs(amplitude * attenuation) ** 2 == pytest.approx(0.63596, abs=0.001)
