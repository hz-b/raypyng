"""Compare native scalar beam analysis with RayPyNG on the very same traced rays."""

from pathlib import Path

import pandas as pd
import pytest

from raypyng import Simulate
from raypyng.postprocessing import PostProcess

pytestmark = pytest.mark.requires_ray_ui

STAGES = ("IntermediateFocus", "DetectorAtFocus")
QMAP = (
    Path(__file__).resolve().parent
    / "fixtures/beamlines/si3-qmap/rml/QMAP.rml"
)


@pytest.fixture(scope="module")
def summaries(rayui_path, tmp_path_factory):
    sim = Simulate(str(QMAP), hide=True, ray_path=rayui_path)
    sim.path = str(tmp_path_factory.mktemp("postprocessing"))
    sim.simulation_name = "postprocessing_parity"
    beamline = sim.rml.beamline
    # Widen the exit slit and disable coating losses to populate both histograms.
    sim.reflectivity(False)
    sim.params = [{beamline.UE65.numberRays: 100000}, {beamline.ExitSlit.openingHeight: 1.0}]
    sim.exports = [
        {getattr(beamline, stage): ["RawRaysOutgoing", "ScalarBeamProperties"]}
        for stage in STAGES
    ]
    sim.analyze = True
    sim.run(multiprocessing=1)
    directory = Path(sim.sim_path) / "round_0"
    (rml,) = directory.glob("*.rml")
    results = {}
    for stage in STAGES:
        PostProcess().postprocess_RawRays(stage, "RawRaysOutgoing", directory, "0_", str(rml))
        native = pd.read_csv(
            directory / f"0_{stage}-ScalarBeamProperties.csv", sep="\t", skiprows=[0, 2]
        ).iloc[0]
        python = pd.read_csv(directory / f"0_{stage}_analyzed_rays.dat").iloc[0]
        results[stage] = native, python
    return results


# Counts share the same ray population. Widths depend on histogram binning
# and are checked against a 5% agreement target. Keep each metric visible.
@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    ("metric", "native_field", "rel_tol"),
    [
        ("NumberRaysSurvived", "outgoing_NO", 0),
        ("PercentageRaysSurvived", "outgoing_R", 1e-6),
        ("Bandwidth", "energyH_width", 0.05),
        ("HorizontalFocusFWHM", "intensityH_width_X", 0.05),
        ("VerticalFocusFWHM", "intensityH_width_Y", 0.05),
        ("HorizontalDivergenceFWHM", "phi_width", 0.05),
        ("VerticalDivergenceFWHM", "psi_width", 0.05),
    ],
)
def test_scalar_parity(summaries, stage, metric, native_field, rel_tol):
    native, python = summaries[stage]
    expected = native[f"{stage}_{native_field}"]
    assert expected > 0
    assert python[metric] == pytest.approx(expected, rel=rel_tol, abs=0)
