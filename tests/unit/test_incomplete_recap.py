import pandas as pd
import pytest

from raypyng.postprocessing import PostProcess
from raypyng.simulate import Simulate


@pytest.mark.parametrize("missing", ["repeat", "simulation"])
def test_incomplete_recap(tmp_path, missing):
    pair = ("Detector", "RawRaysOutgoing")
    scan = pd.DataFrame({"Simulation Number": [0, 1, 2], "requested": [500, 600, 700]})
    scan.to_csv(tmp_path / "looper.csv", index=False)
    for rnd in range(2):
        folder = tmp_path / f"round_{rnd}"
        folder.mkdir()
        for index, energy in enumerate(scan["requested"]):
            (folder / f"{index}_input.rml").touch()
            if index == 1 and (missing == "simulation" or rnd == 1):
                continue
            result = folder / f"{index}_Detector_analyzed_rays_RawRaysOutgoing.dat"
            pd.DataFrame({"PhotonEnergy": [energy], "metric": [index + rnd]}).to_csv(
                result, index=False
            )
    PostProcess().cleanup(str(tmp_path), 2, [pair])
    sim = Simulate.__new__(Simulate)
    sim.sim_path = str(tmp_path)
    sim._exports_list = [pair]
    sim._create_results_dataframe()
    recap = pd.read_csv(tmp_path / "Detector_RawRaysOutgoing.csv").set_index("Simulation Number")
    assert recap.loc[2, "PhotonEnergy"] == 700
    assert recap.loc[2, "metric"] == 2.5
    assert recap.loc[2, "Contributing repeats"] == 2
    if missing == "simulation":
        assert recap.loc[1, "Contributing repeats"] == 0
        assert pd.isna(recap.loc[1, "PhotonEnergy"])
    else:
        assert recap.loc[1, "Contributing repeats"] == 1
        assert recap.loc[1, "PhotonEnergy"] == 600
        assert recap.loc[1, "metric"] == 1


def test_cleanup_handles_quoted_text_missing_metrics_and_reordered_columns(tmp_path):
    pair = ("Detector", "RawRaysOutgoing")
    pd.DataFrame({"Simulation Number": [3, 5]}).to_csv(tmp_path / "looper.csv", index=False)
    for rnd in range(2):
        folder = tmp_path / f"round_{rnd}"
        folder.mkdir()
        for index in (3, 5):
            frame = pd.DataFrame(
                {"description": ["detector, A"], "metric": [index + rnd], "unknown": [float("nan")]}
            )
            if index == 5:
                frame = frame[["unknown", "metric", "description"]]
            frame.to_csv(
                folder / f"{index}_Detector_analyzed_rays_RawRaysOutgoing.dat", index=False
            )
    PostProcess().cleanup(str(tmp_path), 2, [pair])
    result = pd.read_csv(tmp_path / "Detector_RawRaysOutgoing.csv").set_index("Simulation Number")
    assert result["description"].to_dict() == {3: "detector, A", 5: "detector, A"}
    assert result["metric"].to_dict() == {3: 3.5, 5: 5.5}
    assert result["unknown"].isna().all()
