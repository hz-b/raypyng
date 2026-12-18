import csv
import io
import json
import logging
import os
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from raypyng.simulate import Simulate
from raypyng.postprocessing import PostProcess, _PointAnalysis, _write_summary_json

RML = Path(__file__).resolve().parents[1] / "data" / "rml" / "dipole.rml"
DATASET = "RawRaysOutgoing"
PAIR_NAMES = ("Dipole", "DetectorAtFocus")
PAIRS = [(element, DATASET) for element in PAIR_NAMES]


@pytest.mark.parametrize("size", [0, 99, 100, 1700])
def test_shared_inputs_match_individual_analysis(tmp_path, size):
    rng = np.random.default_rng(42)
    fields = ("EN", "OX", "OY", "DX", "DY", "DZ")
    rays = np.empty(size, dtype=[(name, "<f8") for name in fields])
    for name in fields:
        rays[name] = rng.normal(0, 0.1, size)
    rays["EN"] += 1000
    rays["DZ"] += 1
    undulator = pd.DataFrame(
        {
            "Energy1[eV]": [2000, np.nan, 500, 1000],
            "Photons1": [5e12, 1, 2e12, 3e12],
            "Energy3[eV]": [1500, 2000, 2250, 2500],
            "Photons3": [2e12, 3e12, 5e12, 4e12],
        }
    )
    efficiency = pd.DataFrame({"Energy[eV]": [1100, 900], "Efficiency": [0.2, 0.4]})
    override = pd.DataFrame({"Energy[eV]": [900, 1100], "Efficiency": [0.8, 0.4]})
    corrections = {PAIRS[1]: override}
    baseline = PostProcess()
    shared = PostProcess()
    shared._reuse_lookup_tables(undulator, efficiency)
    exports = [(*pair, tmp_path, "0_") for pair in PAIRS]
    for pair in PAIRS:
        baseline._postprocess_ray_data(
            *pair,
            tmp_path,
            "baseline_",
            RML,
            suffix=DATASET,
            raw_array=rays,
            undulator_table=undulator,
            efficiency=corrections.get(pair, efficiency),
        )

    with patch.object(
        shared, "_extract_source_properties", wraps=shared._extract_source_properties
    ) as parse:
        point = _PointAnalysis(shared, RML, undulator, efficiency)
        for export in exports:
            point.analyze(export, corrections, False, rays)
        point.publish(exports)
        assert parse.call_count == 1

    bundle = json.loads((tmp_path / "0_analyzed_point.json").read_text())
    for element, dataset, header, row in bundle:
        serialized = io.StringIO()
        csv.writer(serialized).writerows([header, row])
        serialized.seek(0)
        expected = pd.read_csv(tmp_path / f"baseline_{element}_analyzed_rays_{dataset}.dat")
        pd.testing.assert_frame_equal(pd.read_csv(serialized), expected, rtol=1e-12, atol=0)


def test_failed_bundle_keeps_weighted_csv_for_retry(tmp_path, monkeypatch):
    exports = [(*pair, tmp_path, "0_") for pair in PAIRS]
    raw = tmp_path / f"0_Dipole-{DATASET}.csv"
    raw.write_text(
        "sep=\t\nDipole_EN\tDipole_OX\tDipole_OY\tDipole_DX\tDipole_DY\tDipole_DZ\tDipole_W\n"
        "1000\t0\t0\t0\t0\t1\t0.25\n1001\t0\t0\t0\t0\t1\t0.5\n",
        encoding="utf-8",
    )
    pp = PostProcess()
    point = _PointAnalysis(pp, RML, None, None)
    point.analyze(exports[0], {}, True)
    with pytest.raises(ValueError, match="Incomplete analyzed results"):
        point.publish(exports)
    assert raw.is_file()
    assert not (tmp_path / "0_analyzed_point.json").exists()

    legacy_export = (*PAIRS[0], tmp_path, "baseline_")
    raw.with_name(f"baseline_Dipole-{DATASET}.csv").write_bytes(raw.read_bytes())
    pp.postprocess_RawRays(*legacy_export, RML, suffix=DATASET)
    expected = raw.with_name(f"baseline_Dipole_analyzed_rays_{DATASET}.dat")
    assert pd.read_csv(expected)["NumberRaysSurvived"].item() == 0.75

    def fail_replace(*args):
        raise OSError("injected replace failure")

    with monkeypatch.context() as failed:
        failed.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="replace failure"):
            point.publish(exports[:1])
    assert raw.is_file()
    assert not (tmp_path / "0_analyzed_point.json").exists()
    point.publish(exports[:1])
    assert not raw.exists()
    [[_, _, header, row]] = json.loads((tmp_path / "0_analyzed_point.json").read_text())
    assert float(row[header.index("NumberRaysSurvived")]) == 0.75


def test_extend_ten_rounds_with_mixed_checkpoints(tmp_path):
    postprocess = PostProcess()
    roots = [tmp_path / "baseline", tmp_path / "extension"]
    header = ["metric", "always_missing"]
    original = {"signature": "test", "rounds": 0, "totals": {}}

    def write_round(root, round_index, bundle):
        directory = root / f"round_{round_index}"
        directory.mkdir(exist_ok=True)
        for index in range(2):
            rows = [
                [element, dataset, header, [str(round_index + index / 4 + offset), ""]]
                for offset, (element, dataset) in enumerate(PAIRS)
            ]
            if bundle:
                _write_summary_json(directory / f"{index}_analyzed_point.json", rows)
            else:
                for element, dataset, columns, values in rows:
                    (directory / f"{index}_{element}_analyzed_rays_{dataset}.dat").write_text(
                        ",".join(columns) + "\n" + ",".join(values) + "\n",
                        encoding="utf-8",
                    )

    for root in roots:
        root.mkdir()
        (root / "looper.csv").write_text("Simulation Number\n0\n1\n", encoding="utf-8")
    for round_index in range(20):
        write_round(roots[0], round_index, False)
    postprocess.cleanup(roots[0], 20, PAIRS, repeat_state=original.copy())

    for round_index in range(10):
        write_round(roots[1], round_index, False)
    postprocess.cleanup(roots[1], 10, PAIRS, repeat_state=original.copy())
    metadata = roots[1] / "raypyng_repeat_metadata.json"
    previous = json.loads(metadata.read_text())
    assert previous["rounds"] == 10

    # Simulate a stop after committing metadata but before unlinking the bundle.
    write_round(roots[1], 9, True)
    for round_index in range(10, 20):
        write_round(roots[1], round_index, round_index % 2 == 0)

    sim = Simulate(str(RML))
    sim.sim_path = str(roots[1])
    sim.params = [{sim.rml.beamline.Dipole.photonEnergy: [500, 1000]}]
    sim.exports = [{getattr(sim.rml.beamline, element): [dataset]} for element, dataset in PAIRS]
    sim.raypyng_analysis = True
    sim._completed_repeat_count = previous["rounds"]
    sim.logger = logging.getLogger(__name__)
    for index in range(20):
        assert sim._missing_simulations_for_round(index) == []
    assert sim._sim_output_is_fresh(0, 10, 0)
    assert sim._sim_output_is_fresh(0, 11, 0)

    postprocess.cleanup(roots[1], 20, PAIRS, repeat_state=previous)
    assert json.loads(metadata.read_text()) == json.loads(
        (roots[0] / "raypyng_repeat_metadata.json").read_text()
    )
    for element, dataset in PAIRS:
        filename = f"{element}_{dataset}.csv"
        assert (roots[1] / filename).read_bytes() == (roots[0] / filename).read_bytes()
    assert not list(roots[1].rglob("*_analyzed*"))
