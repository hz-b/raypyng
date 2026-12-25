"""Benchmark a fixed prepared input, without launching RAY-UI or changing its RML."""
import argparse
from pathlib import Path
import tempfile
import time
import xml.etree.ElementTree as ET

import rayx
from raypyng._rayx_workers import peak_rss


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rays", type=int, default=100000)
    parser.add_argument("--threads", type=int, nargs="+", default=[1])
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    print(rayx.get_info()["cpp_module"], rayx.list_devices(), flush=True)
    root = Path(__file__).resolve().parents[2]
    tree = ET.parse(root / "rayx-python/tests/res/test.rml")
    tree.find(".//param[@id='numberRays']").text = str(args.rays)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "benchmark.rml"
        tree.write(path)
        start = time.perf_counter()
        beam = rayx.import_beamline(str(path))
        print("import_s", time.perf_counter() - start)
        print("threads,repeat,events,trace_s,cpu_cores,dataframe_s,peak_mib")
        for threads in args.threads:
            # Omit the keyword for pre-OpenMP reference wheels.
            kwargs = {"threads": threads} if threads else {}
            for i in range(args.repeat):
                start, cpu = time.perf_counter(), time.process_time()
                rays = beam.trace(sequential=True, seed=42, device_type=rayx.DeviceType.Cpu, **kwargs)
                seconds = time.perf_counter() - start
                cores = (time.process_time() - cpu) / seconds
                start = time.perf_counter()
                frame = rayx.rays_to_df(rays)
                elapsed = time.perf_counter() - start
                print(f"{threads},{i},{len(frame)},{seconds:.4f},{cores:.2f},{elapsed:.4f},"
                      f"{peak_rss()/2**20:.0f}", flush=True)
                del frame, rays


if __name__ == "__main__":
    main()
