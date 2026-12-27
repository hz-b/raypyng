"""Optimize the two KB pairs and intermediate aperture on SI1 Harmony X."""

import argparse
from datetime import datetime
from pathlib import Path

from raypyng import Simulate

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / "tests/manual_tests/parity/fixtures"


def main():
    beamline = FIXTURES / "beamlines/si1-harmony-x/rml/harmonyx_1200_nano.rml"
    spectrum = FIXTURES / "undulator/UndulatorFiles_BESSY_III/IVU28/spectra/raypyng/IVU28-HL.csv"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rml", nargs="?", type=Path)
    parser.add_argument("--out", type=Path, help="Empty output directory")
    parser.add_argument("--source-flux", type=Path, help="Harmonic spectrum CSV")
    parser.add_argument("--energies", type=float, nargs="+", help="Photon energies in eV")
    parser.add_argument(
        "--min-aperture-distance",
        type=float,
        default=1000.0,
        help="Second KB mirror centre to aperture, minimum in mm (default 1000)",
    )
    parser.add_argument(
        "--min-sample-distance",
        type=float,
        default=600.0,
        help="Last KB mirror centre to sample, minimum in mm (default 600)",
    )
    args = parser.parse_args()
    if args.rml and not args.source_flux:
        parser.error("Supply --source-flux for your beamline (photons/s per 0.1% bandwidth)")
    sim = Simulate(str(args.rml or beamline), engine="rayx")
    energies = args.energies
    if not energies:
        energies = (
            [float(sim.rml.sources()[0].photonEnergy.cdata)]
            if args.rml
            else [500, 580, 1000, 1500, 2000, 2500, 3000]
        )
    report = sim.tune_double_kb(
        out=args.out or HERE / "runs" / "double_kb" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"),
        source_flux=args.source_flux or spectrum,
        energies=energies,
        aperture_distances=None,  # Search the clear space between both KB pairs.
        # Joint search over full openings in µm at every position.
        aperture_widths=[i / 100 for i in range(40, 251, 5)] + [4, 8],
        aperture_heights=[i / 100 for i in range(25, 201, 5)] + [4, 8],
        min_aperture_distance=args.min_aperture_distance,
        min_sample_distance=args.min_sample_distance,
        min_clearance=100,  # mm from the last mirror edge
        min_flux=1e10,  # photons/s at the sample
        rays=200_000,
        verify=1_000_000,
        seed=42,
    )
    print(report)


if __name__ == "__main__":
    main()
