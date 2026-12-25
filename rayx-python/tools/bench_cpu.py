"""Reproducible CPU point and three-energy RayPyNG scan benchmarks."""
import argparse
import gzip
import json
from pathlib import Path
import resource
import statistics
import sys
import tempfile
from time import perf_counter
import xml.etree.ElementTree as ET

import rayx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="001", choices=("001", "028", "073", "085", "088", "115"))
    parser.add_argument("--rays", type=int, default=20000)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--workers", default="optimized")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--select", action="store_true")
    args = parser.parse_args()
    with gzip.open(Path(__file__).parents[1] / "tests/res/cdr.json.gz") as stream:
        cases = json.load(stream)["cases"]
    case = cases[args.case]
    root = ET.fromstring(case["rml"])
    root.find(".//param[@id='numberRays']").text = str(args.rays)
    target = root.findall(".//object")[-1].get("name")
    results = []
    for run in range(args.repeat + 1):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "point.rml"
            ET.ElementTree(root).write(path, encoding="utf-8")
            if args.scan:
                from raypyng import Simulate
                sim = Simulate(str(path), engine="rayx", rayx_seed=17)
                sim.path = work
                sim.simulation_name = "benchmark"
                energies = [cases[f"{int(args.case)+i:03d}"]["energy"] for i in (-1, 0, 1)]
                sim.params = [{sim.rml.sources()[0].photonEnergy: energies}]
                sim.exports = [{getattr(sim.rml.beamline, target): ["RawRaysOutgoing"]}]
                start = perf_counter()
                workers = int(args.workers) if args.workers.isdecimal() else args.workers
                sim.run(multiprocessing=workers, rayx_threads=args.threads, force=True, remove_rawrays=True)
                row = {"scan": perf_counter()-start}
                if not list(Path(sim.sim_path).glob("*_RawRaysOutgoing.csv")):
                    raise RuntimeError("Missing scan output")
            else:
                start = perf_counter()
                path.write_text(rayx.resolve_rml(str(path)))
                bl = rayx.import_beamline(str(path))
                ready = perf_counter()
                opts = {"record_objects": [bl.sources[0].name, target]} if args.select else {}
                rays = bl.trace(sequential=True, seed=17, threads=args.threads,
                                device_type=rayx.DeviceType.Cpu, **opts)
                traced = perf_counter()
                df = rayx.rays_to_df(rays)
                row = dict(prepare=ready-start, trace=traced-ready, pandas=perf_counter()-traced, events=len(df))
            if run:
                results.append(row)
    summary = {k: statistics.median(r[k] for r in results) for k in results[0]}
    rss = lambda who: resource.getrusage(who).ru_maxrss / (1024**2 if sys.platform == "darwin" else 1024)
    print(json.dumps(dict(**vars(args), build=rayx.get_info(), median=summary, samples=results,
                          peak_mib=rss(resource.RUSAGE_SELF), child_peak_mib=rss(resource.RUSAGE_CHILDREN))))


if __name__ == "__main__":
    main()
