#!/usr/bin/env python
"""Heavy parallel reproduction of the multiprocessing batch-stall failure.

This is the in-repo replacement for running a real beamline script out of a
working directory.  It needs nothing outside this repository: it uses
``tests/data/rml/dipole.rml`` and writes only into a scratch directory that it
creates itself (``--out``, default ``./.heavy_repro`` next to this file).

Why this exists
---------------
The original bug was a *ratio*, not a ray count.  The batch idle window was
seeded at 20 s while a simulation took ~490 s, so the parent tore the process
pool down long before any worker could return, and the analyzed ``.dat`` files
were never written.

What this script does and does not show
---------------------------------------
It exercises the heavy parallel path with simulations far longer than the
pre-fix 20 s + 60 s grace + 10 s fallback budget, and on pre-fix code it does
trigger the stall.  It does **not** reproduce the original end-to-end failure:
measured on pre-fix code it still finished 8/8, because only one simulation was
lost, the retry pass recovered it, and by then ``max_idle_secs`` had learned a
sane value (1427 s) from the first completion.  The visible cost was speed --
11 min 12 s pre-fix vs 8 min 40 s fixed, about 30 % slower from the spurious
teardown and retry.

Total failure needs the SI5 shape specifically: every simulation in flight at
once with near-uniform durations, so nothing ever completes inside a window,
nothing is ever learned, and each retry re-stalls.  Here the scanned photon
energies give a wide duration spread (176 s to 476 s per simulation), and those
staggered completions keep resetting the idle clock.  If you want a faithful
failure reproduction, equalise the simulation durations and raise the count well
above the worker count.

Check ``simulation.log`` in the output directory, not stdout, for the stall
signals ("No batch completion reported", "Giving up", "still growing").

Timings measured on a dev machine (single worker, dipole.rml) -- note how
strongly non-linear they are:

    100_000 rays  ->   4.6 s
    500_000 rays  ->  26.3 s
  2_000_000 rays  -> 304.4 s

The default below (1.5M rays) puts a single simulation well past the old 90 s
budget while keeping the whole run to a few minutes per batch.

Usage
-----
    PYTHONPATH=$PWD/src python tests/manual_tests/heavy_multiprocessing_repro.py
    PYTHONPATH=$PWD/src python tests/manual_tests/heavy_multiprocessing_repro.py \
        --nrays 500000 --simulations 8 --workers 4

Exits non-zero if any simulation is missing or any analyzed value is NaN.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from raypyng.simulate import Simulate  # noqa: E402

RML = REPO_ROOT / "tests" / "data" / "rml" / "dipole.rml"

NRAYS = 1_500_000
N_SIMULATIONS = 8
WORKERS = 4
SIM_NAME = "heavy_repro"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nrays", type=int, default=NRAYS)
    parser.add_argument("--simulations", type=int, default=N_SIMULATIONS)
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent / ".heavy_repro",
        help="scratch output directory (recreated on each run)",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the output directory instead of clearing it first",
    )
    args = parser.parse_args()

    out = args.out.resolve()
    if out.exists() and not args.keep:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    print(
        f"rml={RML.name} nrays={args.nrays:,} sims={args.simulations} "
        f"workers={args.workers}\nout={out}",
        flush=True,
    )

    sim = Simulate(str(RML), hide=True)
    sim.path = str(out)

    beamline = sim.rml.beamline
    sim.params = [
        {beamline.Dipole.photonEnergy: np.linspace(200, 2000, args.simulations)},
        {beamline.ExitSlit.totalHeight: np.array([0.1])},
        {beamline.Dipole.numberRays: args.nrays},
    ]
    sim.simulation_name = SIM_NAME
    sim.repeat = 1
    sim.analyze = False
    sim.raypyng_analysis = True
    sim.exports = [{beamline.ExitSlit: ["RawRaysIncoming"]}]

    sim.run(
        multiprocessing=args.workers,
        force=True,
        remove_rawrays=True,
        remove_round_folders=True,
    )

    base = Path(sim.sim_path)
    merged = base / "ExitSlit_RawRaysIncoming.csv"
    if not merged.is_file():
        print(f"FAIL: merged output missing: {merged}", flush=True)
        return 1

    res = pd.read_csv(merged)
    problems = []
    if len(res) != args.simulations:
        problems.append(f"expected {args.simulations} rows, got {len(res)}")
    # A NaN here means postprocessing silently fell back -- the failure mode that
    # a truncated or unparsed export produces.
    for column in ("NumberRaysSurvived", "PhotonEnergy", "HorizontalFocusFWHM"):
        if res[column].isna().any():
            problems.append(f"NaN in {column}")
    if (res["NumberRaysSurvived"] <= 0).any():
        problems.append("non-positive NumberRaysSurvived")

    if problems:
        print("FAIL: " + "; ".join(problems), flush=True)
        print(res.to_string(), flush=True)
        return 1

    print(f"OK: {len(res)} simulations, all values present\n{merged}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
