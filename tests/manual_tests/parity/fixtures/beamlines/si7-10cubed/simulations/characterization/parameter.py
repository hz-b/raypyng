import os
import numpy as np
from pathlib import Path
import matplotlib.pyplot as plt

import pandas as pd

# Import BESSY III Undulator as CSV DataFrame
undulator_B3_path = os.path.join(
    Path(__file__).resolve().parents[1],
    'IVUE42',
    'IVUE42-HL-1.csv')

print(f'undlator b3: {undulator_B3_path}')

undulator_B3 = pd.read_csv(undulator_B3_path)


this_file_dir = os.path.dirname(os.path.realpath(__file__))
ncpu = 'auto'

nrays_flux  = 1e6
nrays_rp    = 1e5
rounds      = 10

# Energy Steps in eV
super_small_step = 0.1
small_step       = 1
norm_step        = 25
big_step         = 100

source_energy_bw = 0.1

e0_B3 = np.arange(200, 250, norm_step)
e1_B3 = np.arange(250, 330, super_small_step)
e2_B3 = np.arange(330, 500, norm_step)
e3_B3 = np.arange(500, 650, small_step)
e4_B3 = np.arange(650, 2950, norm_step)
e5_B3 = np.arange(2950, 3050, small_step)
e6_B3 = np.arange(3050, 3120, norm_step)
e7_B3 = np.arange(3120, 3200, small_step)
e8_B3 = np.arange(3200, 3600+1, norm_step)

energy_B3_fine = np.concatenate((e0_B3,e1_B3, e2_B3, e3_B3, e4_B3, e5_B3, e6_B3, e7_B3, e8_B3))

energy_B3 = np.arange(200, 3601, norm_step)
energy_B3_rp = np.arange(200, 3601, big_step)
energy_homo_B3 = np.array([250, 750, 1000, 1500, 2000, 2500, 3000, 3500])

cff_B3 = 2.4
SlitSize = [0.04, 0.01]

# BESSY III Au coating
STXM_B3_Au_sim_name   = 'STXM_600_PGM_BIII_Au'
STXM_B3_Au_file_name  = 'STXM_600_PGM_BIII_Au'
STXM_B3_Au_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     STXM_B3_Au_file_name+'.rml')


# BESSY III Rh coating
STXM_B3_Rh_sim_name   = 'STXM_600_PGM_BIII_Rh'
STXM_B3_Rh_file_name  = 'STXM_600_PGM_BIII_Rh'
STXM_B3_Rh_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     STXM_B3_Rh_file_name+'.rml')


# BESSY III Rh coating
STXM_B3_Cryo_Rh_sim_name   = 'STXM_600_PGM_BIII_Cryo_Rh'
STXM_B3_Cryo_Rh_file_name  = 'STXM_600_PGM_BIII_Cryo_Rh'
STXM_B3_Cryo_Rh_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     STXM_B3_Cryo_Rh_file_name+'.rml')


# plt.plot(energy_B2, PinHole)
# plt.xlabel("Energie (eV)")
# plt.ylabel("PinHole (mm)")
# plt.gca().yaxis.set_major_formatter(plt.FormatStrFormatter('%.3f'))
# plt.show()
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
