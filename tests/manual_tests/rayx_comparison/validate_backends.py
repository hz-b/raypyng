"""Collect per-element backend results. Run from the repository root.

This produces evidence, not an automatic assertion of scientific equivalence.
Use independent repeats to establish uncertainty before applying accuracy margins.
"""
import argparse
import json
from pathlib import Path
import time

import pandas as pd
from raypyng import Simulate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ray-path', required=True)
    parser.add_argument('--rays', type=int, default=1_000_000)
    parser.add_argument('--repeat', type=int, default=10)
    parser.add_argument('--energies', type=float, nargs='+', default=[200, 1500, 2200])
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--prepare', choices=['ray-ui', 'direct'], default='ray-ui')
    parser.add_argument('--discard-raw', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    elapsed = {}
    fixture = Path(__file__).with_name('test_dipole.rml')
    for engine in ('ray-ui', 'rayx'):
        sim = Simulate(str(fixture), engine=engine, ray_path=args.ray_path,
                       rayx_seed=42, rayx_prepare=args.prepare)
        sim.params = [{sim.rml.beamline.Dipole.numberRays: args.rays},
                      {sim.rml.beamline.Dipole.photonEnergy: args.energies}]
        sim.exports = [{obj: ['RawRaysOutgoing']} for obj in sim.rml.beamline.objects()]
        sim.path = str(args.output.resolve())
        sim.simulation_name = engine
        sim.repeat = args.repeat
        sim.analyze = False
        sim.raypyng_analysis = True
        start = time.perf_counter()
        sim.run(multiprocessing=args.workers, force=True, remove_rawrays=args.discard_raw)
        elapsed[engine] = time.perf_counter() - start
    comparisons = []
    reference = args.output / 'RAYPy_Simulation_ray-ui'
    candidate = args.output / 'RAYPy_Simulation_rayx'
    for path in reference.glob('*_RawRaysOutgoing.csv'):
        left = pd.read_csv(path, index_col=0)
        right = pd.read_csv(candidate / path.name, index_col=0)
        left.columns = left.columns.str.strip()
        right.columns = right.columns.str.strip()
        if list(left.columns) != list(right.columns) or len(left) != len(right):
            raise ValueError(f'Output schema or row count differs for {path.name}')
        for column in left.select_dtypes('number'):
            for row, (a, b) in enumerate(zip(left[column], right[column])):
                comparisons.append(dict(element=path.stem, metric=column, row=row,
                                        rayui=a, rayx=b, difference=b-a))
    if not comparisons:
        raise ValueError('No comparable result files found')
    pd.DataFrame(comparisons).to_csv(args.output / 'comparison.csv', index=False)
    (args.output / 'timing.json').write_text(json.dumps(elapsed, indent=2))


if __name__ == '__main__':
    main()
