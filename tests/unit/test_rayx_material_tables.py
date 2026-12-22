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
