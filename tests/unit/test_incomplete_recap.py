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


def test_repeat_metadata_reuses_totals_and_ignores_already_counted_files(tmp_path):
    import json

    pair = ("Detector", "RawRaysOutgoing")
    filename = "0_Detector_analyzed_rays_RawRaysOutgoing.dat"
    pd.DataFrame({"Simulation Number": [0]}).to_csv(tmp_path / "looper.csv", index=False)

    def write_summary(round_number, value):
        folder = tmp_path / f"round_{round_number}"
        folder.mkdir(exist_ok=True)
        pd.DataFrame({"metric": [value], "other": [float("nan")]}).to_csv(
            folder / filename, index=False
        )

    write_summary(0, 5)
    write_summary(1, 15)
    state = {"signature": "test", "rounds": 0, "totals": {}}
    processor = PostProcess()
    processor.cleanup(tmp_path, 2, [pair], repeat_state=state)
    metadata = tmp_path / "raypyng_repeat_metadata.json"
    assert state["rounds"] == 2

    # A stop after committing metadata but before unlinking can leave old files.
    write_summary(1, 1000)
    write_summary(2, 40)
    processor.cleanup(tmp_path, 3, [pair], repeat_state=json.loads(metadata.read_text()))
    recap = pd.read_csv(tmp_path / "Detector_RawRaysOutgoing.csv")
    assert recap["metric"].tolist() == [20]
    assert recap["Contributing repeats"].tolist() == [3]
    assert recap["other"].isna().all()
    assert not list(tmp_path.glob("round_*/*.dat"))
    assert len(json.loads(metadata.read_text())["totals"]) == 1


def test_repeat_metadata_rejects_different_scan(tmp_path):
    import json
    from pathlib import Path

    rml = Path(__file__).resolve().parents[1] / "data" / "rml" / "dipole.rml"
    sim = Simulate(str(rml))
    beamline = sim.rml.beamline
    sim.path = str(tmp_path)
    sim.exports = [{beamline.Dipole: ["RawRaysOutgoing"]}]
    sim.raypyng_analysis = True
    param = beamline.Dipole.photonEnergy
    sim.params = [{param: [500, 1000]}]
    sim.overwrite_rml = True
    sim._initialize_simulation_directory()
    original = sim._load_repeat_state(False)
    original["rounds"] = 2
    metadata = Path(sim.sim_path) / "raypyng_repeat_metadata.json"
    metadata.write_text(json.dumps(original), encoding="utf-8")
    sim.sp._write_value_to_param(param, 1000)
    sim.repeat = 10
    assert sim._load_repeat_state(False) == original

    sim.params = [{param: [700, 1000]}]
    with pytest.raises(ValueError, match="different setup"):
        sim._load_repeat_state(False)
    assert sim._load_repeat_state(True)["rounds"] == 0
