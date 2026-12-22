"""Run detector parity checks for the coated beamline and ideal-reflector controls.

Each backend writes its own RMLs and raw detector data through Simulate.run.
Use --engine ray-ui first to collect a reference while rebuilding RayX.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

from raypyng import Simulate

MIRRORS = {'M1', 'PremirrorM2', 'M3', 'KB1_hor', 'KB2_ver'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ray-path', required=True)
    parser.add_argument('--engine', choices=['ray-ui', 'rayx'], required=True)
    parser.add_argument('--case', choices=['coated', 'ideal_mirrors', 'ideal_all'], nargs='+',
                        default=['coated', 'ideal_mirrors'])
    parser.add_argument('--rays', type=int, default=1_000_000)
    parser.add_argument('--control-rays', type=int, default=200_000)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--energies', nargs='+', type=float, default=[200, 1500, 2200])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    fixture = Path(__file__).with_name('test_dipole.rml')
    for case in args.case:
        directory = args.output / case
        directory.mkdir(exist_ok=True)
        tree = ET.parse(fixture)
        for obj in tree.findall('.//object'):
            if obj.get('name') == 'PG':
                for param in obj.findall('param'):
                    if param.get('id') in ('gratingEfficiency', 'fullEfficiency', 'reflectivityType', 'surfaceCoating'):
                        param.text = '0'
                        param.set('comment', 'off' if param.get('id') in ('gratingEfficiency', 'fullEfficiency') else '100%')
            if case == 'coated':
                continue
            if obj.get('name') in MIRRORS or (case == 'ideal_all' and obj.get('name') == 'PG'):
                for param in obj.findall('param'):
                    if param.get('id') == 'reflectivityType':
                        param.text = '0'
                        param.set('comment', '100%')
                    if param.get('id') == 'surfaceCoating':
                        param.text = '0'
                        param.set('comment', 'No coating')
        template = directory / f'{args.engine}_template.rml'
        tree.write(template)
        sim = Simulate(str(template), engine=args.engine, ray_path=args.ray_path, rayx_seed=42)
        sim.params = [{sim.rml.beamline.Dipole.numberRays: args.rays if case == 'coated' else args.control_rays},
                      {sim.rml.beamline.Dipole.photonEnergy: args.energies}]
        sim.exports = [{sim.rml.beamline.DetectorAtFocus: ['RawRaysOutgoing']}]
        sim.path = str(directory.resolve())
        sim.simulation_name = args.engine
        sim.repeat = args.repeat
        sim.analyze = False
        sim.raypyng_analysis = True
        start = time.perf_counter()
        sim.run(multiprocessing=1, force=True, remove_rawrays=False)
        metadata = dict(case=case, engine=args.engine, pgm_geometry="automatic" if args.engine == "rayx" else "ray-ui", grating_efficiency=False, grating_reflectivity=False, energies=args.energies,
                        rays=args.rays if case == 'coated' else args.control_rays,
                        repeats=args.repeat, rayui_path=args.ray_path,
                        elapsed_seconds=time.perf_counter() - start)
        if args.engine == 'rayx':
            import rayx
            metadata['rayx'] = rayx.get_info()
            metadata['extension_sha256'] = hashlib.sha256(Path(metadata['rayx']['cpp_module']).read_bytes()).hexdigest()
        (directory / f'{args.engine}_manifest.json').write_text(json.dumps(metadata, indent=2))
        print(json.dumps(metadata), flush=True)


if __name__ == '__main__':
    main()
