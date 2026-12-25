"""Exercise the installed package without relying on the checkout's import path."""

import subprocess
import sys
from pathlib import Path


def test_installed_package_traces_on_cpu(tmp_path):
    beamline = Path(__file__).parent / "res" / "test.rml"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from pathlib import Path
import numpy as np
import rayx

assert rayx.list_devices(rayx.DeviceType.Cpu)
package_dir = Path(rayx.get_info()["cpp_module"]).parent
assert (package_dir / "share" / "RAYX" / "Data" / "nff").is_dir()
beamline = rayx.import_beamline(sys.argv[1])
rays = beamline.trace(device_type=rayx.DeviceType.Cpu, seed=rayx.FIXED_SEED)
df = rayx.rays_to_df(rays)
assert len(df) > 0
assert np.isfinite(df["energy"]).all()
""",
            str(beamline.resolve()),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_installed_cpu_thread_control(tmp_path):
    beamline = Path(__file__).parent / "res" / "test.rml"
    result = subprocess.run(
        [
            sys.executable, "-c", """
import sys
import pandas as pd
import rayx
import pytest

beam = rayx.import_beamline(sys.argv[1])
def trace(count):
    return rayx.rays_to_df(beam.trace(
        sequential=True, device_type=rayx.DeviceType.Cpu, seed=42, threads=count
    ))

with pytest.raises(ValueError):
    trace(0)
reference = trace(1)
if any(d["type"] == "CpuParallel" for d in rayx.list_devices()):
    for threads in (2, 4, 1):
        pd.testing.assert_frame_equal(trace(threads), reference, check_exact=True)
else:
    with pytest.raises(ValueError, match="OpenMP"):
        trace(2)
""", str(beamline.resolve()),
        ],
        cwd=tmp_path, capture_output=True, text=True, timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
