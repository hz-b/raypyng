import numpy as np
import os
import pandas as pd
from pathlib import Path
from undulator.ivu28.spectra import ivu28_hl as undulator


this_file_dir   = os.path.dirname(os.path.realpath(__file__))
nrays=1e6
rounds = 20

# RP characterization controls, shared by all variants.
rp_nrays = 1e6
rp_rounds = 10
rp_points = 10
rp_energy_1200_max = 2200.0


# PARAMS FOR harmonyx 1200l/mm GRATING SIMULATIONS 3 micron
e1   = np.arange(500, 2101,20)
e2   = np.arange(2100, 3501,100)
energy_1200 = np.concatenate((e1, e2))
energy_1200_rp = energy_1200[energy_1200 <= rp_energy_1200_max]
cff_1200      = np.array([2.25])

# Micro
SlitSize_1200 = np.array([.020]) # mm
harmonyx_micro_1200_sim_name = 'harmonyx_1200_micro'
harmonyx_micro_1200_file_name  = 'harmonyx_1200_micro'
harmonyx_micro_1200_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     harmonyx_micro_1200_file_name+'.rml')
# Nano
harmonyx_nano_1200_sim_name = 'harmonyx_1200_nano'
harmonyx_nano_1200_file_name  = 'harmonyx_1200_nano'
harmonyx_nano_1200_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     harmonyx_nano_1200_file_name+'.rml')

# PARAMS FOR harmonyx 2400l/mm GRATING SIMULATIONS 3 micron
# Micro
SlitSize_2400 = np.array([.020]) # mm
harmonyx_micro_2400_sim_name = 'harmonyx_2400_micro'
harmonyx_micro_2400_WB4C_sim_name = 'harmonyx_2400_WB4C_micro'
harmonyx_micro_2400_file_name  = 'harmonyx_2400_micro'
harmonyx_micro_2400_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     harmonyx_micro_2400_file_name+'.rml')


# nano
SlitSize_2400 = np.array([.020]) # mm
harmonyx_nano_2400_sim_name = 'harmonyx_2400_nano'
harmonyx_nano_2400_WB4C_sim_name = 'harmonyx_2400_WB4C_nano'
harmonyx_nano_2400_file_name  = 'harmonyx_2400_nano'
harmonyx_nano_2400_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     harmonyx_nano_2400_file_name+'.rml')




########################################################################################

# Multilayer monochromator efficiency Ni/B4C 2400l/mm 2nd order

from b3_beamlines.multilayer_monochromator_efficiency import efficiency_ni_b4c_2400lmm_1order_d_5_5nm as efficiency_2400

# efficiency_2400 = efficiency_2400.iloc[::5] # keep every fifth row

cff_2400    = efficiency_2400['cff'].to_numpy().flatten()
energy_2400 = efficiency_2400['Energy[eV]'].to_numpy().flatten()

from b3_beamlines.multilayer_monochromator_efficiency import efficiency_w_b4c_1order_d4_0nm as efficiency_2400_WB4C

# efficiency_2400 = efficiency_2400.iloc[::5] # keep every fifth row

cff_2400_WB4C    = efficiency_2400_WB4C['cff'].to_numpy().flatten()
energy_2400_WB4C = efficiency_2400_WB4C['Energy[eV]'].to_numpy().flatten()
# CDR runner settings; by default the configured repeat counts are unchanged.
_cdr_rounds_factor = int(os.environ.get("B3_CDR_ROUNDS_FACTOR", "1"))
if _cdr_rounds_factor < 1:
    raise ValueError("B3_CDR_ROUNDS_FACTOR must be a positive integer")
_cdr_target_text = os.environ.get("B3_CDR_TARGET_ROUNDS")
if _cdr_target_text is not None:
    _cdr_target_rounds = int(_cdr_target_text)
    if _cdr_target_rounds < 1:
        raise ValueError("B3_CDR_TARGET_ROUNDS must be a positive integer")
    rounds = rp_rounds = _cdr_target_rounds
else:
    rounds *= _cdr_rounds_factor
    rp_rounds *= _cdr_rounds_factor
raypyng_force = os.environ.get("B3_CDR_FORCE", "true").lower() == "true"
