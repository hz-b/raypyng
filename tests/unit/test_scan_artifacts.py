import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from raypyng import rayx_runner, simulate


@pytest.mark.parametrize("remove_raw", [False, True])
@pytest.mark.parametrize("native", [False, True])
def test_shared_scan_artifacts(tmp_path, monkeypatch, remove_raw, native):
    """Run both point workers and scan finalization with synthetic ray traces."""
    rayx = SimpleNamespace(
        get_info=lambda: {"version": "test"},
        list_devices=lambda device: [],
        DeviceType=SimpleNamespace(Cpu=0),
    )
    monkeypatch.setitem(sys.modules, "rayx", rayx)
    monkeypatch.setattr(rayx_runner, "_require_rayx", lambda **kw: rayx)
    monkeypatch.setattr(rayx_runner, "_resolve_rayx_rml", lambda path: None)
    monkeypatch.setattr(
        simulate, "RayUIRunner", lambda **kw: SimpleNamespace(kill=lambda: None)
    )

    def outgoing(self, element, dataset=None):
        return pd.DataFrame(
            {
                f"{element}_{key}": [value]
                for key, value in dict(
                    OX=0, OY=0, DX=0, DY=0, DZ=1, EN=500, W=1
                ).items()
            }
        )

    monkeypatch.setattr(rayx_runner.RayXAPI, "outgoing", outgoing)
    monkeypatch.setattr(rayx_runner.RayXAPI, "load", lambda self, path: None)
    monkeypatch.setattr(rayx_runner.RayXAPI, "trace", lambda self, **kw: None)

    def export(element, dataset, directory, prefix, timeout):
        path = Path(directory) / f"{prefix}{element}-{dataset}.csv"
        frame = outgoing(None, element).rename(
            columns={f"{element}_W": f"{element}_S0"}
        )
        path.write_text("sep=\t\n" + frame.to_csv(index=False, sep="\t"))

    ui = SimpleNamespace(
        _load_with_rawdata_probe=lambda path: None,
        _has_rawdata=False,
        trace=lambda **kw: None,
        save=lambda path: None,
        export=export,
    )
    monkeypatch.setattr(simulate._RayUIWorker, "start_point", lambda *args: ui)

    def execute(self, workers, force, total, pbar):
        worker = (
            simulate.run_rml_func
            if self._engine == "ray-ui"
            else simulate.run_rml_func_rayx
        )
        for index in range(self.repeat):
            for point in self._round_points(index, set(), True, True, False, pbar):
                worker(point)

    monkeypatch.setattr(simulate.Simulate, "_execute_simulations", execute)
    roots = []
    for engine in ("ray-ui", "rayx"):
        sim = simulate.Simulate(
            str(Path(__file__).parents[1] / "data/rml/dipole.rml"),
            engine=engine,
            graxpy_efficiency=False,
        )
        sim.raypyng_analysis = True
        sim.analyze = native and engine == "ray-ui"
        (tmp_path / engine).mkdir()
        sim.path = str(tmp_path / engine)
        sim.simulation_name = "scan"
        sim.repeat = 2
        sim.params = [{sim.rml.beamline.Dipole.photonEnergy: [500, 700]}]
        sim.exports = [{sim.rml.beamline.DetectorAtFocus: ["RawRaysOutgoing"]}]
        sim.run(remove_rawrays=remove_raw)
        roots.append(Path(sim.sim_path))

    def inventory(root):
        return {p.relative_to(root) for p in root.rglob("*") if p.is_file()}

    assert inventory(roots[0]) == inventory(roots[1])
    for root in roots:
        assert len(list(root.glob("round_*/*-RawRaysOutgoing.csv"))) == (
            0 if remove_raw else 4
        )
        assert (root / "raypyng_repeat_metadata.json").is_file()
    recaps = [
        pd.read_csv(root / "DetectorAtFocus_RawRaysOutgoing.csv") for root in roots
    ]
    assert recaps[0].columns.equals(recaps[1].columns)
    for recap in recaps:
        assert recap["Dipole.photonEnergy"].tolist() == [500, 700]
        assert recap["Contributing repeats"].tolist() == [2, 2]
    metadata = [
        json.loads((root / "raypyng_analysis_metadata.json").read_text())
        for root in roots
    ]
    assert metadata[0] == metadata[1]
