"""Focus the SI5 CSI vertical VLS grating with a monochromatic source."""

import argparse
from datetime import datetime
from pathlib import Path

from raypyng import Simulate

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / "tests/manual_tests/parity/fixtures"


def main():
    beamline = FIXTURES / "beamlines/si5-csi/simulations/cdr_vls_refocus/rml/refocused_vertical.rml"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rml", nargs="?", type=Path)
    parser.add_argument("--out", type=Path, help="Empty output directory")
    parser.add_argument("--energy", type=float, help="Override the source energy in eV")
    parser.add_argument("--cff", type=float, help="Override the grating cff")
    parser.add_argument("--span", type=float, default=0.02, help="Fractional scan half-width")
    args = parser.parse_args()
    sim = Simulate(str(args.rml or beamline), engine="rayx")
    report = sim.tune_vls(
        out=args.out or HERE / "runs" / "vls_grating" / datetime.now().strftime("%Y%m%d-%H%M%S-%f"),
        energy=args.energy,
        span=args.span,
        cff=args.cff,
        rays=50_000,
        verify=100_000,
        seed=42,
        final_focus=False,  # Compare cff and grating design at the slit.
    )
    print(report)


if __name__ == "__main__":
    main()
