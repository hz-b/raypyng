#!/usr/bin/env python3
"""Run a configurable reflectivity-free RP/focus characterization scan."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from b3_beamlines.machine_params import emittance_standard
from raypyng import Simulate

from parameter import (
    cff_1200, cff_2400, cff_2400_WB4C, energy_1200_rp, energy_2400,
    energy_2400_WB4C, harmonyx_micro_1200_file_path,
    harmonyx_micro_2400_file_path, harmonyx_nano_1200_file_path,
    harmonyx_nano_2400_file_path, undulator,
    SlitSize_1200, SlitSize_2400, efficiency_2400, efficiency_2400_WB4C,
    rp_nrays, rp_rounds, rp_points,
)

SCRIPT_DIR = Path(__file__).resolve().parent

VARIANTS = {
    "1200-micro": (harmonyx_micro_1200_file_path, energy_1200_rp, cff_1200, SlitSize_1200, "ExitSlit", None),
    "2400-micro": (harmonyx_micro_2400_file_path, energy_2400, cff_2400, SlitSize_2400, "ExitSlit", efficiency_2400),
    "2400WB4C-micro": (harmonyx_micro_2400_file_path, energy_2400_WB4C, cff_2400_WB4C, SlitSize_2400, "ExitSlit", efficiency_2400_WB4C),
    "1200-nano": (harmonyx_nano_1200_file_path, energy_1200_rp, cff_1200, SlitSize_1200, "IntermediateFocus", None),
    "2400-nano": (harmonyx_nano_2400_file_path, energy_2400, cff_2400, SlitSize_2400, "IntermediateFocus", efficiency_2400),
    "2400WB4C-nano": (harmonyx_nano_2400_file_path, energy_2400_WB4C, cff_2400_WB4C, SlitSize_2400, "IntermediateFocus", efficiency_2400_WB4C),
}


def run_variant(name: str) -> None:
    rml_path, energies, cff, slit_size, bandwidth_object, efficiency = VARIANTS[name]
    from parameter import raypyng_force
    simulation = Simulate(str(rml_path), hide=True)
    beamline = simulation.rml.beamline
    scan = np.linspace(float(np.min(energies)), float(np.max(energies)), rp_points)
    cff_values = np.asarray(cff, dtype=float).ravel()
    if cff_values.size == 1:
        cff_scan = np.full(scan.shape, cff_values[0], dtype=float)
    else:
        cff_scan = np.interp(scan, np.asarray(energies, dtype=float), cff_values)
    simulation.path = str(SCRIPT_DIR)
    simulation.simulation_name = f"harmonyx_{name}_rp"
    simulation.params = [
        {beamline.SU.photonEnergy: scan, beamline.PG.cFactor: cff_scan},
        {beamline.SU.numberRays: rp_nrays},
        {beamline.SU.electronSigmaX: emittance_standard["sig_x_um"]},
        {beamline.SU.electronSigmaY: emittance_standard["sig_y_um"]},
        {beamline.SU.electronSigmaYs: emittance_standard["sig_yp_urad"]},
    ]
    if bandwidth_object == "ExitSlit":
        simulation.params = simulation.params + [
            {beamline.ExitSlit.openingHeight: slit_size}
        ]
    simulation.reflectivity(False)
    simulation.undulator_table = undulator
    if efficiency is not None:
        simulation.efficiency = efficiency
    simulation.repeat = rp_rounds
    simulation.analyze = False
    simulation.raypyng_analysis = True
    simulation.exports = [
        {beamline.DetectorAtFocus: ["RawRaysOutgoing"]},
        {getattr(beamline, bandwidth_object): ["RawRaysOutgoing"]},
    ]
    simulation.run(
        multiprocessing="auto", force=raypyng_force,
        remove_rawrays=True, remove_round_folders=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--variant", action="append", choices=sorted(VARIANTS),
        help="Run an exact variant; may be supplied more than once.",
    )
    parser.add_argument("--micro", action="store_true", help="Include micro-focus variants.")
    parser.add_argument("--nano", action="store_true", help="Include nano-focus variants.")
    parser.add_argument("--1200", dest="grating_1200", action="store_true", help="Include 1200 l/mm variants.")
    parser.add_argument("--2400", dest="grating_2400", action="store_true", help="Include 2400 l/mm variants.")
    parser.add_argument("--2400-wb4c", dest="grating_wb4c", action="store_true", help="Include 2400 l/mm WB4C variants.")
    args = parser.parse_args()
    if args.variant:
        selected = list(args.variant)
    else:
        branches = ("micro", "nano") if not (args.micro or args.nano) else tuple(
            branch for branch, enabled in (("micro", args.micro), ("nano", args.nano)) if enabled
        )
        gratings = ("1200", "2400", "2400WB4C") if not (
            args.grating_1200 or args.grating_2400 or args.grating_wb4c
        ) else tuple(
            grating for grating, enabled in (
                ("1200", args.grating_1200),
                ("2400", args.grating_2400),
                ("2400WB4C", args.grating_wb4c),
            ) if enabled
        )
        selected = [
            f"{grating}-{branch}"
            for branch in branches
            for grating in gratings
        ]
    for variant in selected:
        print(f"==> Running RP simulation: {variant}")
        run_variant(variant)


if __name__ == "__main__":
    main()
