import numpy as np
import os
from pathlib import Path
from undulator.ivue42.spectra import ivue42_hl as undulator
from undulator.ivue42.spectra import ivue42_hl_coherent_flux as undulator_coherent
from b3_beamlines.multilayer_monochromator_efficiency import efficiency_cr_c_2400_1order_d_5_0nm as efficiency_2400
from vls_gratings_parameters import energies
from vls_gratings_parameters import vls1_toroid_cff

ncpu = 29
nrays=5e5
rounds = 1#30
SlitSize = np.array([.01])

# PARAMS FOR VLS1 TOROID 
energies_vls1_toroid = energies
cff_vls1_toroid = vls1_toroid_cff

SlitSize_vls1_toroid = SlitSize # mm
delixirs_xpcs_vls1_toroid_sim_name = 'vls1_toroid'
delixirs_xpcs_vls1_toroid_file_name  = 'delixirs_500_XPCS_M1toroid_vls1'
delixirs_xpcs_vls1_toroid_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     delixirs_xpcs_vls1_toroid_file_name+'.rml')


# PARAMS FOR VLS2 TOROID
energies_vls2_toroid = np.arange(2000, 4000, 5)
cff_vls2_toroid = 1.6

SlitSize_vls2_toroid = SlitSize # mm
delixirs_xpcs_vls2_toroid_sim_name = 'vls2_toroid'
delixirs_xpcs_vls2_toroid_file_name  = 'delixirs_500_XPCS_M1toroid_vls2_ML'
delixirs_xpcs_vls2_toroid_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     delixirs_xpcs_vls2_toroid_file_name+'.rml')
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
