"""Check M1 collimation and M3 exit-slit focusing on SI2 DELIXIRS."""

import argparse
from datetime import datetime
from pathlib import Path

from raypyng import Simulate

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / "tests/manual_tests/parity/fixtures"


def main():
    beamline = FIXTURES / "beamlines/si2-delixirs/rml/delixirs_1200.rml"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rml", nargs="?", type=Path)
    parser.add_argument("--out", type=Path, help="Empty output directory")
    parser.add_argument("--energy", type=float, help="Override the source energy in eV")
    parser.add_argument("--cff", type=float, help="Override the grating cff")
    parser.add_argument("--span", type=float, default=0.02, help="Fractional scan half-width")
    args = parser.parse_args()
    sim = Simulate(str(args.rml or beamline), engine="rayx")
    report = sim.tune_pgm(
        out=args.out or HERE / "runs" / "m1_m3" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"),
        energy=args.energy,
        span=args.span,
        cff=args.cff,
        rays=50_000,
        verify=100_000,
        seed=42,
        response=True,
        final_focus=False,  # Stop at the exit slit.
    )
    print(report)


if __name__ == "__main__":
    main()
