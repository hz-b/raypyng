"""Measure full local Ray-UI sweeps or cleanup of synthetic per-round exports."""

import argparse
import csv
import os
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd

from raypyng import Simulate
from raypyng.postprocessing import PostProcess, RayProperties


def sweep(root, points, ray_path, keep_raw=False, workers=2, counts=None):
    beamline = Path(__file__).parent / "rml" / "dipole_beamline.rml"
    sim = Simulate(str(beamline.resolve()), ray_path=ray_path, hide=sys.platform != "darwin")
    sim.path = str(root)
    sim.simulation_name = "benchmark"
    if counts is None:
        counts = [100000 + i if i % 10 == 9 else 1000 + i for i in range(points)]
    beam = sim.rml.beamline
    sim.params = [{beam.Dipole.numberRays: np.array(counts)}]
    sim.exports = [{beam.DetectorAtFocus: ["RawRaysOutgoing"]}]
    sim.analyze = False
    sim.raypyng_analysis = True
    started = perf_counter()
    sim.run(multiprocessing=workers, force=True, remove_rawrays=not keep_raw)
    elapsed = perf_counter() - started
    recap = pd.read_csv(next(root.rglob("DetectorAtFocus_RawRaysOutgoing.csv")))
    assert list(recap["Dipole.numberRays"]) == counts
    assert recap["Contributing repeats"].eq(1).all()
    assert recap["NumberRaysSurvived"].between(0, recap["Dipole.numberRays"]).all()
    np.testing.assert_allclose(
        recap["PercentageRaysSurvived"], 100 * recap["NumberRaysSurvived"] / counts
    )
    return elapsed


def compare_workers(args):
    modes = ["auto", "optimized", "rayui"]
    workloads = {"short": list(range(1000, 1000 + (args.points or 60))), "long": [1000000]}
    for name, counts in workloads.items():
        results = {mode: [] for mode in modes}
        for trial in range(args.trials):
            offset = trial % len(modes)
            for mode in modes[offset:] + modes[:offset]:
                with TemporaryDirectory() as work:
                    seconds = sweep(
                        Path(work), len(counts), args.ray_path, args.keep_raw,
                        workers=mode, counts=counts,
                    )
                results[mode].append(seconds)
                print(f"RESULT {name} {mode} {seconds:.3f}", flush=True)
        for mode, times in results.items():
            print(
                f"{name} {mode}: median {median(times):.3f}s, "
                f"range {min(times):.3f}–{max(times):.3f}s"
            )


def cleanup(root, points):
    repeats = 20
    pairs = [("Detector", "RawRaysOutgoing"), ("Slit", "RawRaysOutgoing")]
    columns = RayProperties().columns
    pd.DataFrame({"Simulation Number": range(points)}).to_csv(root / "looper.csv", index=False)
    for rnd in range(repeats):
        folder = root / f"round_{rnd}"
        folder.mkdir()
        for index in range(points):
            for obj, kind in pairs:
                path = folder / f"{index}_{obj}_analyzed_rays_{kind}.dat"
                with path.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(columns)
                    writer.writerow(
                        [
                            round((index + 1) * (i + 1) * 0.314159 + rnd, 8) if i != 1 else ""
                            for i in range(len(columns))
                        ]
                    )
    started = perf_counter()
    PostProcess().cleanup(str(root), repeats, pairs)
    elapsed = perf_counter() - started
    for obj, kind in pairs:
        recap = pd.read_csv(root / f"{obj}_{kind}.csv")
        assert list(recap["Simulation Number"]) == list(range(points))
        assert recap["Contributing repeats"].eq(repeats).all()
        for i, column in enumerate(columns):
            if i == 1:
                assert recap[column].isna().all()
            else:
                expected = (np.arange(points) + 1) * (i + 1) * 0.314159 + (repeats - 1) / 2
                np.testing.assert_allclose(recap[column], expected)
    return elapsed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("sweep", "cleanup", "workers"))
    parser.add_argument(
        "--fixed-batches",
        action="store_true",
        help="Scheduler control on the updated library: drain each batch before submitting more",
    )
    parser.add_argument("--keep-raw", action="store_true", help="Benchmark the CSV export path")
    parser.add_argument("--points", type=int)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--ray-path", default=os.environ.get("RAYUI_DIR"))
    args = parser.parse_args()
    points = args.points if args.points is not None else (40 if args.mode == "sweep" else 96)
    if points < 1 or args.trials < 1:
        parser.error("points and trials must be positive")
    if args.fixed_batches:
        if args.mode != "sweep":
            parser.error("--fixed-batches applies to sweep mode")
        wait_batch = Simulate._wait_for_simulation_batch

        def drain_batch(self, durations, batch, executor, pbar, more_points=(), progress_directory=None):
            return wait_batch(self, durations, batch, executor, pbar, progress_directory=progress_directory)

        Simulate._wait_for_simulation_batch = drain_batch

    if args.mode == "workers":
        compare_workers(args)
        sys.exit(0)

    times = []
    for trial in range(args.trials):
        with TemporaryDirectory() as work:
            root = Path(work)
            seconds = (
                sweep(root, points, args.ray_path, args.keep_raw)
                if args.mode == "sweep"
                else cleanup(root, points)
            )
            times.append(seconds)
            print(f"{args.mode} trial {trial + 1}: {seconds:.3f} s", flush=True)
    print(f"Median: {median(times):.3f} s")
