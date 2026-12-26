import json
from pathlib import Path

import pandas as pd
import pytest

from raypyng.simulate import Simulate


@pytest.mark.requires_ray_ui
def test_raypyng_scan_artifacts(rayui_path, tmp_path):
    pytest.importorskip("rayx")
    roots = []
    for engine in ("ray-ui", "rayx"):
        directory = tmp_path / engine
        directory.mkdir()
        sim = Simulate(
            str(Path(__file__).parents[2] / "examples/rml/dipole_beamline.rml"),
            engine=engine,
            ray_path=rayui_path,
            hide=True,
            graxpy_efficiency=False,
        )
        sim.path = str(directory)
        sim.simulation_name = "scan"
        sim.analyze = False
        sim.raypyng_analysis = True
        beamline = sim.rml.beamline
        sim.params = [
            {beamline.Dipole.photonEnergy: [500, 700]},
            {beamline.Dipole.numberRays: 1000},
        ]
        sim.exports = [
            {beamline.Dipole: ["RawRaysOutgoing"]},
            {beamline.DetectorAtFocus: ["RawRaysOutgoing"]},
        ]
        sim.run()
        roots.append(Path(sim.sim_path))

    for root in roots:
        assert (root / "raypyng_repeat_metadata.json").is_file()
        assert (root / "input_param_Dipole_photonEnergy.dat").is_file()
        assert len(list(root.glob("round_0/*.rml"))) == 2
        for element in ("Dipole", "DetectorAtFocus"):
            for index in range(2):
                assert (
                    root / f"round_0/{index}_{element}-RawRaysOutgoing.csv"
                ).is_file()

    for name in (
        "looper.csv",
        "Dipole_RawRaysOutgoing.csv",
        "DetectorAtFocus_RawRaysOutgoing.csv",
    ):
        left, right = [pd.read_csv(root / name) for root in roots]
        assert left.columns.equals(right.columns)
        assert (
            left["Simulation Number"].tolist()
            == right["Simulation Number"].tolist()
            == [0, 1]
        )
    left, right = [
        json.loads((root / "raypyng_analysis_metadata.json").read_text())
        for root in roots
    ]
    assert left == right
