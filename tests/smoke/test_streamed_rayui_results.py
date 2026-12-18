import json
from pathlib import Path
import shutil

import numpy as np
import pandas as pd
import pytest

from raypyng.postprocessing import PostProcess
from raypyng.simulate import Simulate

pytestmark = pytest.mark.requires_ray_ui
DIPOLE = Path(__file__).resolve().parents[1] / "data" / "rml" / "dipole.rml"


def test_streamed_and_csv_results_from_same_trace(rayui_api, tmp_path):
    runner, api = rayui_api
    directory = tmp_path / "comparison with spaces"
    directory.mkdir()
    rml = directory / "dipole.rml"
    shutil.copyfile(DIPOLE, rml)
    runner.run()
    assert api._load_with_rawdata_probe(rml)
    if not api._has_rawdata:
        pytest.skip("RAY-UI executable does not advertise rawdata")
    assert api.trace(timeout=60)
    assert api.save(rml)

    postprocess = PostProcess()
    pairs = [
        ("Dipole", "RawRaysOutgoing"),
        ("DetectorAtFocus", "RawRaysIncoming"),
        ("DetectorAtFocus", "RawRaysBeam"),
    ]
    for element, dataset in pairs:
        rays = api._read_raw_array(element, dataset, 64 * 1024**2, lambda: None)
        assert rays is not None
        assert api.export(element, dataset, directory, "csv_", timeout=60)
        csv_path = directory / f"csv_{element}-{dataset}.csv"
        csv = pd.read_csv(csv_path, sep="\t", skiprows=1, comment="#")
        assert len(csv) == len(rays)
        np.testing.assert_array_equal(rays["RN"], csv[f"{element}_RN"])
        for field in ("EN", "OX", "OY", "DX", "DY", "DZ"):
            np.testing.assert_allclose(rays[field], csv[f"{element}_{field}"], rtol=2e-6, atol=1e-10)

        postprocess.postprocess_RawRays(element, dataset, directory, "csv_", rml, suffix=dataset)
        postprocess._postprocess_ray_data(
            element, dataset, directory, "stream_", rml, suffix=dataset, raw_array=rays
        )
        expected = pd.read_csv(directory / f"csv_{element}_analyzed_rays_{dataset}.dat")
        streamed = pd.read_csv(directory / f"stream_{element}_analyzed_rays_{dataset}.dat")
        pd.testing.assert_frame_equal(streamed, expected, rtol=2e-5, atol=1e-9)

    for mode in ("csv", "stream"):
        root = directory / mode
        for repeat in range(2):
            round_path = root / f"round_{repeat}"
            round_path.mkdir(parents=True)
            for element, dataset in pairs:
                suffix = f"{element}_analyzed_rays_{dataset}.dat"
                shutil.copyfile(directory / f"{mode}_{suffix}", round_path / f"0_{suffix}")
        (root / "looper.csv").write_text("Simulation Number\n0\n", encoding="utf-8")
        postprocess.cleanup(root, repeat=2, export_pairs=pairs)

    for element, dataset in pairs:
        filename = f"{element}_{dataset}.csv"
        pd.testing.assert_frame_equal(
            pd.read_csv(directory / "stream" / filename),
            pd.read_csv(directory / "csv" / filename),
            rtol=2e-5,
            atol=1e-9,
        )

    assert api._read_raw_array("Dipole", "RawRaysOutgoing", 0, lambda: None) is None
    empty = api._read_raw_array("Dipole", "RawRaysIncoming", 4096, lambda: None)
    assert empty is not None and len(empty) == 0


def test_loadstream_resolves_relative_rml_resource(rayui_api, tmp_path):
    runner, api = rayui_api
    runner.run()
    assert api._load_with_rawdata_probe(DIPOLE)
    if not api._has_rawdata:
        pytest.skip("This test requires the RAY-UI streaming commands")
    base = tmp_path / "RML base directory"
    resource = base / "assets" / "profile.txt"
    resource.parent.mkdir(parents=True)
    resource.write_text("0 0\n1 0\n", encoding="utf-8")
    xml = DIPOLE.read_text(encoding="utf-8").replace(
        'id="profileFile" relative="" enabled="F"></param>',
        'id="profileFile" relative="assets/profile.txt" enabled="F">assets/profile.txt</param>',
        1,
    )
    assert api.loadstream(xml, base_path=base, timeout=30)
    params = api.getparam("M1", "profileFile")
    value = next(param.removeprefix("value=") for param in params if param.startswith("value="))
    assert Path(value).samefile(resource)


def test_parallel_streamed_sweep_resume_and_csv_mode(rayui_api, rayui_path, tmp_path, monkeypatch):
    runner, api = rayui_api
    runner.run()
    assert api._load_with_rawdata_probe(DIPOLE)
    if not api._has_rawdata:
        pytest.skip("RAY-UI executable does not advertise rawdata")
    api.quit()
    runner.kill()

    path = tmp_path / "sweep with spaces"
    path.mkdir()
    sim = Simulate(str(DIPOLE), hide=True, ray_path=rayui_path)
    sim.path = str(path)
    sim.simulation_name = "streamed"
    beamline = sim.rml.beamline
    sim.params = [
        {beamline.Dipole.photonEnergy: [500, 1000]},
        {beamline.Dipole.numberRays: 5000},
    ]
    sim.repeat = 2
    sim.analyze = False
    sim.raypyng_analysis = True
    sim.exports = [
        {beamline.Dipole: ["RawRaysOutgoing"]},
        {beamline.ExitSlit: ["RawRaysIncoming"]},
    ]
    def interrupt_before_aggregation(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as interrupted:
        interrupted.setattr(PostProcess, "cleanup", interrupt_before_aggregation)
        with pytest.raises(KeyboardInterrupt):
            sim.run(multiprocessing=2, force=True, remove_rawrays=True)
    output = Path(sim.sim_path)
    (output / "round_0" / "0_Dipole_analyzed_rays_RawRaysOutgoing.dat").unlink()

    cleanup = PostProcess.cleanup
    complete_point = output / "round_0" / "1_Dipole_analyzed_rays_RawRaysOutgoing.dat"
    original_mtime = complete_point.stat().st_mtime_ns

    def verify_resume(self, *args, **kwargs):
        assert complete_point.stat().st_mtime_ns == original_mtime
        return cleanup(self, *args, **kwargs)

    with monkeypatch.context() as resumed:
        resumed.setattr(PostProcess, "cleanup", verify_resume)
        sim.run(multiprocessing=2, remove_rawrays=True)
    assert not list(output.glob("round_*/*-RawRays*.csv"))
    for name in ("Dipole_RawRaysOutgoing.csv", "ExitSlit_RawRaysIncoming.csv"):
        assert len(pd.read_csv(output / name)) == 2

    sim.run(multiprocessing=2, force=True, remove_rawrays=False)
    assert len(list(output.glob("round_*/*-RawRays*.csv"))) == 8


def test_extend_completed_sweep_after_removing_round_folders(rayui_path, tmp_path):
    def make_sim(repeats):
        sim = Simulate(str(DIPOLE), hide=True, ray_path=rayui_path)
        sim.path = str(tmp_path)
        sim.simulation_name = "extend"
        beamline = sim.rml.beamline
        sim.params = [
            {beamline.Dipole.photonEnergy: [500, 1000]},
            {beamline.Dipole.numberRays: 5000},
        ]
        sim.repeat = repeats
        sim.analyze = False
        sim.raypyng_analysis = True
        sim.exports = [{beamline.Dipole: ["RawRaysOutgoing"]}]
        return sim

    first = make_sim(2)
    first.run(multiprocessing=2, remove_rawrays=True, remove_round_folders=True)
    root = Path(first.sim_path)
    assert not list(root.glob("round_*"))
    metadata = root / "raypyng_repeat_metadata.json"
    first_state = json.loads(metadata.read_text())
    assert first_state["rounds"] == 2
    assert not list(root.rglob("*_analyzed_rays_*.dat"))

    extended = make_sim(4)
    extended.run(multiprocessing=2, remove_rawrays=True, remove_round_folders=True)
    state = json.loads(metadata.read_text())
    assert state["rounds"] == 4
    assert set(state["totals"]) == set(first_state["totals"])
    assert {Path(path).parent.name for path in extended.sim_list_path} == {"round_2", "round_3"}
    assert not list(root.rglob("*_analyzed_rays_*.dat"))
    recap = pd.read_csv(root / "Dipole_RawRaysOutgoing.csv")
    assert recap["Contributing repeats"].tolist() == [4, 4]
