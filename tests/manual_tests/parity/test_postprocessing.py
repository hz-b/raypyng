"""Compare native scalar beam analysis with RayPyNG on the very same traced rays."""

import os
from pathlib import Path

import pandas as pd
import pytest

from raypyng import Simulate
from raypyng.postprocessing import PostProcess
from raypyng.runner import RayUIAPI, RayUIRunner

pytestmark = pytest.mark.requires_ray_ui

BEAMLINES = Path(__file__).resolve().parent / "fixtures/beamlines"
RMLS = sorted(BEAMLINES.rglob("*.rml"))


def analyze_binary(sim, params, stages):
    directory = Path(sim.path)
    rml = directory / "point.rml"
    for entry in params:
        for param, value in entry.items():
            param.cdata = str(value)
    sim.rml.write(rml)
    runner = RayUIRunner(ray_path=sim.ray_path, hide=True)
    api = RayUIAPI(runner)
    runner.run()
    try:
        assert api._load_with_rawdata_probe(rml) and api._has_rawdata
        assert api.trace(analyze=True)
        assert api.save(rml)
        for stage in stages:
            assert api.export(stage, "ScalarBeamProperties", directory, "0_")
            rays = api._read_raw_array(stage, "RawRaysOutgoing", 64 * 1024**2, lambda: None)
            assert rays is not None, f"Missing binary ray array at {stage}"
            PostProcess()._postprocess_ray_data(
                stage, "RawRaysOutgoing", directory, "0_", str(rml), raw_array=rays
            )
    finally:
        try:
            api.quit()
        finally:
            runner.kill()
    return directory


@pytest.fixture(scope="module", params=RMLS, ids=lambda path: path.stem)
def summaries(request, rayui_path, tmp_path_factory):
    sim = Simulate(str(request.param), hide=True, ray_path=rayui_path)
    sim.path = str(tmp_path_factory.mktemp("postprocessing"))
    sim.simulation_name = "postprocessing_parity"
    beamline = sim.rml.beamline
    # Widen the exit slit and disable coating losses to populate both histograms.
    sim.reflectivity(False)
    objects = {element["name"]: element for element in beamline.objects()}
    params = [{sim.rml.sources()[0].numberRays: 100000}]
    if "ExitSlit" in objects:
        params.append({objects["ExitSlit"].openingHeight: 1.0})
    sim.params = params
    # Prefer the intermediate image plane. Several beamlines use the exit slit
    # as the only intermediate observation plane.
    intermediate = next(
        (
            name
            for name, element in objects.items()
            if name != "DetectorAtFocus" and element["type"].startswith("ImagePlane")
        ),
        "ExitSlit",
    )
    stages = (intermediate, "DetectorAtFocus")
    if os.environ.get("RAYPYNG_PARITY_BINARY") == "1":
        directory = analyze_binary(sim, params, stages)
    else:
        sim.exports = [
            {objects[stage]: ["RawRaysOutgoing", "ScalarBeamProperties"]} for stage in stages
        ]
        sim.analyze = True
        sim.run(multiprocessing=1)
        directory = Path(sim.sim_path) / "round_0"
        (rml,) = directory.glob("*.rml")
        for stage in stages:
            PostProcess().postprocess_RawRays(stage, "RawRaysOutgoing", directory, "0_", str(rml))
    results = {}
    for stage in stages:
        native = pd.read_csv(
            directory / f"0_{stage}-ScalarBeamProperties.csv", sep="\t", skiprows=[0, 2]
        ).iloc[0]
        python = pd.read_csv(directory / f"0_{stage}_analyzed_rays.dat").iloc[0]
        results[stage] = native, python
    return stages, results


# Allow for decimal serialization of native rays and histogram scalars.
@pytest.mark.parametrize("index", [0, 1], ids=["intermediate", "detector"])
@pytest.mark.parametrize(
    ("metric", "native_field", "rel_tol"),
    [
        ("NumberRaysSurvived", "outgoing_NO", 0),
        ("PercentageRaysSurvived", "outgoing_R", 1e-6),
        ("Bandwidth", "energyH_width", 1e-6),
        ("HorizontalFocusFWHM", "intensityH_width_X", 1e-6),
        ("VerticalFocusFWHM", "intensityH_width_Y", 1e-6),
        ("HorizontalDivergenceFWHM", "phi_width", 1e-6),
        ("VerticalDivergenceFWHM", "psi_width", 1e-6),
    ],
)
def test_scalar_parity(summaries, index, metric, native_field, rel_tol):
    stages, results = summaries
    stage = stages[index]
    native, python = results[stage]
    expected = native[f"{stage}_{native_field}"]
    assert expected > 0, f"Empty or degenerate native {native_field} at {stage}"
    assert python[metric] == pytest.approx(expected, rel=rel_tol, abs=0)
