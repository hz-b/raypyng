"""One-repeat CSI characterization scans with verified refocused VLS gratings."""
from pathlib import Path
import argparse
import json
import os
import numpy as np
from runtime import Simulate
from b3_beamlines.machine_params import emittance_standard
from undulator.ivue31.spectra import ivue31_hl as undulator

HERE=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=('rp','flux','both'),default='both')
    args=parser.parse_args()
    verification=json.loads((HERE/'focus_verification.json').read_text())
    if not verification['passed']:raise ValueError('Focus verification must pass before performance scans')
    phases=('rp','flux') if args.phase=='both' else (args.phase,)
    for phase in phases:
        for mode in ('horizontal','vertical'):
            sim=Simulate(str(HERE/f'rml/refocused_{mode}.rml'),hide=True)
            bl=sim.rml.beamline
            energies=np.arange(300.,2201.,100. if phase=='rp' else 10.)
            aperture=bl.ExitSlit.openingWidth if mode=='horizontal' else bl.ExitSlit.openingHeight
            sim.params=[{aperture:0.03},{bl.SU.photonEnergy:energies},
                        {bl.SU.energySpread:0.1},{bl.SU.numberRays:500000},
                        {bl.SU.electronSigmaX:emittance_standard['sig_x_um']},
                        {bl.SU.electronSigmaY:emittance_standard['sig_y_um']},
                        {bl.SU.electronSigmaYs:emittance_standard['sig_yp_urad']}]
            sim.path=str(HERE)
            sim.simulation_name=f'vls_refocused_{mode}_{phase}'
            sim.repeat=int(os.environ.get('B3_CDR_TARGET_ROUNDS', '1')) if 'B3_CDR_TARGET_ROUNDS' in os.environ else 1 * int(os.environ.get('B3_CDR_ROUNDS_FACTOR', '1'))
            sim.analyze=False
            sim.raypyng_analysis=True
            if phase=='rp':sim.reflectivity(False)
            sim.undulator_table=undulator
            sim._simulation_timeout=300.
            sim.exports=[{bl.SU:['RawRaysOutgoing']},{bl.DetectorAtFocus:['RawRaysOutgoing']}]
            sim.run(multiprocessing='auto',force=os.environ.get('B3_CDR_FORCE', 'true').lower() == 'true',remove_rawrays=True,remove_round_folders=True)

if __name__=='__main__':main()
