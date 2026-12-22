import numpy as np
import os
import pandas as pd
from pathlib import Path
from undulator.ivue24.spectra import ivue24_hl as undulator


this_file_dir   = os.path.dirname(os.path.realpath(__file__))
ncpu = 30
nrays=5e5
rounds = 1 #20




# PARAMS for DCM Si111
energy_si111 = np.arange(2000, 10000, 50)
SlitSize_DCM111 = np.array([5]) # mm
matname_DCM111_sim_name = 'matname_dcm_Si111'
matname_DCM111_file_name  = 'matname_dcm_Si111'
matname_DCM111_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     matname_DCM111_file_name+'.rml')


# 1200
energy_1200 = np.arange(700, 2201,25)
cff_1200      = np.array([2.25])
SlitSize_1200 = np.array([.020]) # mm
matname_1200_sim_name = 'matname_1200'
matname_1200_file_name  = 'matname_1200'
matname_1200_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     matname_1200_file_name+'.rml')


# 2400
SlitSize_2400 = np.array([.020]) # mm
matname_2400_sim_name = 'matname_2400'
matname_2400_file_name  = 'matname_2400'
matname_2400_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     matname_2400_file_name+'.rml')





########################################################################################

# Multilayer monochromator efficiency Ni/B4C 2400l/mm 1st order

from b3_beamlines.multilayer_monochromator_efficiency import efficiency_ni_b4c_2400lmm_1order as efficiency_2400
# efficiency_2400 = efficiency_2400.iloc[::5] # keep every fifth row
efficiency_2400 = efficiency_2400[efficiency_2400['Energy[eV]'] >= 700] # filter rows where energy is greater than 3500 eV
cff_2400    = efficiency_2400['cff'].to_numpy().flatten()
energy_2400 = efficiency_2400['Energy[eV]'].to_numpy().flatten()
# CDR runner settings; by default the configured repeat counts are unchanged.
_cdr_rounds_factor = int(os.environ.get("B3_CDR_ROUNDS_FACTOR", "1"))
if _cdr_rounds_factor < 1:
    raise ValueError("B3_CDR_ROUNDS_FACTOR must be a positive integer")
_cdr_target_text = os.environ.get("B3_CDR_TARGET_ROUNDS")
if _cdr_target_text is not None:
    _cdr_target_rounds = int(_cdr_target_text)
    if _cdr_target_rounds < 1:
        raise ValueError("B3_CDR_TARGET_ROUNDS must be a positive integer")
    rounds = _cdr_target_rounds
else:
    rounds *= _cdr_rounds_factor
raypyng_force = os.environ.get("B3_CDR_FORCE", "true").lower() == "true"
