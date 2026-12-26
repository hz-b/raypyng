"""Time a direct RayPyNG scan, including pool startup, tracing and detector analysis."""
import argparse
from pathlib import Path
import tempfile
import time

import rayx
from raypyng import Simulate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--points", type=int, default=20)
    parser.add_argument("--rays", type=int, default=100000)
    parser.add_argument("--workers", default="2")
    parser.add_argument("--threads", type=int)
    args = parser.parse_args()
    workers = int(args.workers) if args.workers.isdecimal() else args.workers
    print(rayx.get_info()["cpp_module"], rayx.list_devices(), flush=True)
    path = Path(__file__).parent / "rayx_comparison/test_dipole.rml"
    with tempfile.TemporaryDirectory() as folder:
        sim = Simulate(str(path.resolve()), engine="rayx", rayx_prepare="direct",
                       rayx_seed=17, graxpy_efficiency=False)
        sim.path = folder
        sim.simulation_name = "cpu_scan"
        bl = sim.rml.beamline
        sim.params = [{bl.Dipole.photonEnergy: list(range(400, 400 + args.points))},
                      {bl.Dipole.numberRays: args.rays}]
        sim.exports = [{bl.DetectorAtFocus: ["RawRaysOutgoing"]}]
        start = time.perf_counter()
        sim.run(multiprocessing=workers, rayx_threads=args.threads, force=True, remove_rawrays=True)
        seconds = time.perf_counter() - start
        print(f"{args.points} points, {seconds:.3f} s, {args.points / seconds:.3f} points/s")


if __name__ == "__main__":
    main()
