"""Measure vertical collimation and monochromatic exit-slit focus in a PGM RML."""

import argparse
from pathlib import Path

from .pgm_tune import tune_pgm


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rml", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    for name in ("m1", "m3", "slit"):
        parser.add_argument("--" + name)
    for name, default in [("rays", 20000), ("seed", 42), ("threads", 6), ("verify", 100000)]:
        parser.add_argument("--" + name, type=int, default=default)
    parser.add_argument("--energy", type=float)
    parser.add_argument("--cff", type=float)
    parser.add_argument(
        "--span", type=float, default=0.02, help="Fractional half range for both scans"
    )
    parser.add_argument(
        "--response",
        action="store_true",
        help="Measure fixed-geometry resolving power at the real slit",
    )
    args = parser.parse_args()
    print(tune_pgm(**vars(args)))


if __name__ == "__main__":
    main()
