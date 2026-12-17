"""Regression smoke test for the parallel-batch idle timeout.

Reproduces the shape of the failure that killed the SI5 run: many simulations,
`RawRaysIncoming` exports, raypyng-side analysis, and multiprocessing.  The
original bug was a *ratio* -- the idle window (seeded at 20 s) was far shorter
than a simulation (~490 s), so the pool was always torn down before any future
could return.  Shrinking the window is equivalent to lengthening the simulation
and vastly cheaper, so this test drives `_simulation_timeout` down instead of
driving the ray count up.

Scale matters here.  At this size the post-timeout grace period alone is enough
to let the run finish, so "it completed" proves nothing on its own -- the test
also asserts that the on-disk progress check is what kept the batch alive.
Removing that check makes this test fail.

Reproducing the original end-to-end failure needs simulations longer than the
whole 20 s + 60 s grace + 10 s fallback budget, i.e. minutes each; that lives in
tests/manual_tests/heavy_multiprocessing_repro.py rather than here.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from raypyng.simulate import Simulate

pytestmark = pytest.mark.requires_ray_ui

_RML = Path(__file__).resolve().parents[1] / "data" / "rml" / "dipole.rml"

# ~10 s per simulation on a dev machine: comfortably longer than the 5 s batch
# poll, so the idle check really does fire while RAY-UI is still exporting.
# (Timings are strongly non-linear: 100k rays ~4.6 s, 500k ~26 s.)
NRAYS = 200000
N_SIMULATIONS = 4


def test_batch_survives_an_idle_window_shorter_than_a_simulation(
    rayui_path, tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    sim = Simulate(str(_RML), hide=True, ray_path=rayui_path)
    sim.path = str(tmp_path)

    beamline = sim.rml.beamline
    sim.params = [
        {beamline.Dipole.photonEnergy: np.linspace(200, 2000, N_SIMULATIONS)},
        {beamline.ExitSlit.totalHeight: np.array([0.1])},
        {beamline.Dipole.numberRays: NRAYS},
    ]
    sim.simulation_name = "heavy_multiprocessing"
    sim.repeat = 1
    sim.analyze = False
    sim.raypyng_analysis = True
    sim.exports = [{beamline.ExitSlit: ["RawRaysIncoming"]}]

    # The crux: an idle window far shorter than a simulation takes.  Only the
    # on-disk progress check can keep this batch alive.
    sim._simulation_timeout = 1.0

    # Simulate._init_logging uses logging.basicConfig, which is a no-op once pytest
    # has installed its own handlers -- so capture the records instead of the file.
    with caplog.at_level(logging.INFO, logger="raypyng.simulate"):
        sim.run(multiprocessing=2, force=True, remove_rawrays=True)

    base_dir = Path(sim.sim_path)
    merged = base_dir / "ExitSlit_RawRaysIncoming.csv"
    assert merged.is_file(), "merged analysis output was never produced"

    res = pd.read_csv(merged)
    assert len(res) == N_SIMULATIONS, f"expected {N_SIMULATIONS} rows, got {len(res)}"

    # Values must be real, not the NaN fallback postprocess_RawRays writes when
    # its analysis raises -- that failure mode is otherwise silent.
    assert res["NumberRaysSurvived"].notna().all()
    assert (res["NumberRaysSurvived"] > 0).all()
    assert res["PhotonEnergy"].notna().all()

    # Completing is necessary but not sufficient: a long-enough grace period would
    # also let this pass.  Assert the on-disk progress check is what kept the batch
    # alive, so this test actually guards the mechanism it is named for.
    assert "still growing" in caplog.text, (
        "idle window was exceeded but the progress check never engaged -- "
        "either the batch never stalled (raise NRAYS) or the check regressed"
    )
    assert "Giving up" not in caplog.text
