"""Compare independent SX700 calculations with RAY-UI's mounting readbacks."""

import argparse
import itertools
from pathlib import Path

import numpy as np
import pandas as pd

from raypyng import RMLFile, update_pgm
from raypyng.runner import RayUIAPI, RayUIRunner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ray-path", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    fixture = Path(__file__).with_name("test_dipole.rml")
    cases = [(energy, 1200, 2.25, 1) for energy in [200, 500, 1500, 2200]]
    cases += list(itertools.product([500, 2200], [600, 2400], [1.5, 4], [1, 2]))
    rows = []
    runner = RayUIRunner(ray_path=args.ray_path)
    try:
        runner.run()
        api = RayUIAPI(runner)
        for index, (energy, density, cff, order) in enumerate(cases):
            reference = RMLFile(str(fixture))
            reference.beamline.Dipole.photonEnergy.cdata = str(energy)
            reference.number_rays().cdata = "1"
            grating = reference.beamline.PG
            grating.lineDensity.cdata = str(density)
            grating.cFactor.cdata = str(cff)
            grating.orderDiffraction.cdata = str(order)
            path = args.output / f"{index}_reference.rml"
            reference.write(str(path))
            if (
                api.load(str(path)) is False
                or api.trace(analyze=False) is False
                or api.save(str(path)) is False
            ):
                raise RuntimeError(f"RAY-UI failed at case {index}")
            reference = RMLFile(str(path))
            predicted = RMLFile(str(fixture))
            geometry = update_pgm(
                predicted,
                "PremirrorM2",
                "PG",
                energy_eV=energy,
                line_density=density,
                cff=cff,
                order=order,
            )
            predicted.write(str(args.output / f"{index}_helper.rml"))
            expected = reference.beamline.PG
            angle_error = max(
                abs(geometry.angles.alpha_deg - float(expected.alpha.cdata)),
                abs(geometry.angles.beta_deg - float(expected.beta.cdata)),
                abs(
                    geometry.angles.mirror_grazing_deg
                    - float(reference.beamline.PremirrorM2.grazingIncAngle.cdata)
                ),
            )
            distance_error = max(
                abs(
                    geometry.distance_to_mirror_mm
                    - float(reference.beamline.PremirrorM2.distancePreceding.cdata)
                ),
                abs(
                    geometry.distance_mirror_grating_mm
                    - float(expected.distancePreceding.cdata)
                ),
            )
            rows.append(
                dict(
                    energy=energy,
                    line_density=density,
                    cff=cff,
                    order=order,
                    alpha=geometry.angles.alpha_deg,
                    beta=geometry.angles.beta_deg,
                    mirror_grazing=geometry.angles.mirror_grazing_deg,
                    angle_error_deg=angle_error,
                    distance_error_mm=distance_error,
                )
            )
            pd.DataFrame(rows).to_csv(args.output / "geometry.csv", index=False)
            if angle_error > 1e-8:
                raise AssertionError(f"PGM reference mismatch: {rows[-1]}")
            print(f"Validated {index+1}/{len(cases)}", flush=True)
    finally:
        runner.kill()
    print(pd.DataFrame(rows).to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
