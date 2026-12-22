import os
import numpy as np
import pandas as pd
from pathlib import Path
from undulator.ivue42.spectra import ivue42_hl as HRRIXS_undulator

ncpu = 'auto'


# Standard Simulation Parameters
this_file_dir   = os.path.dirname(os.path.realpath(__file__))
nrays_flux  = 1e6
nrays_rp    = 1e5
rounds      = 6
HRRIXS_energy_flux  = np.arange(150, 2101, 25)  # eV
HRRIXS_energy_rp    = np.arange(150, 2101, 100)
NORM_bw = 0.1        # in %

#   PARAMS HRRIXS 100 m with 400 l/mm
HRRIXS_100m_blaze_400_rml_file_name     = 'HRRIXS_100m_400lpmm_KB'
HRRIXS_100m_blaze_400_sim_name                           = HRRIXS_100m_blaze_400_rml_file_name
HRRIXS_100m_blaze_400_file_path                          = os.path.join(Path(__file__).resolve().parents[2],
                                                     'rml',
                                                     HRRIXS_100m_blaze_400_rml_file_name+'.rml')
HRRIXS_400_bw  = [0.014]             # in %, only for RP-simulations useable. For Flux the results are wrong.
HRRIXS_400_cff = [1.6]
HRRIXS_400_slitsize = [0.02] # in mm


#   PARAMS HRRIXS 100 m with 1200 l/mm
HRRIXS_100m_blaze_1200_rml_file_name     = 'HRRIXS_100m_1200lpmm_KB'
HRRIXS_100m_blaze_1200_sim_name                           = HRRIXS_100m_blaze_1200_rml_file_name
HRRIXS_100m_blaze_1200_file_path                          = os.path.join(Path(__file__).resolve().parents[2],
                                                     'rml',
                                                     HRRIXS_100m_blaze_1200_rml_file_name+'.rml')
HRRIXS_1200_bw  = [0.007, 0.002, 0.0012]        # in %, only for RP-simulations useable. For Flux the results are wrong.
HRRIXS_1200_cff = [1.8, 5, 10]
HRRIXS_1200_slitsize = [0.02, 0.007, 0.0035] # in mm


#   PARAMS HRRIXS 100 m with 6000 l/mm
HRRIXS_100m_blaze_6000_rml_file_name     = 'HRRIXS_100m_6000lpmm_KB'
HRRIXS_100m_blaze_6000_sim_name                           = HRRIXS_100m_blaze_6000_rml_file_name
HRRIXS_100m_blaze_6000_file_path                          = os.path.join(Path(__file__).resolve().parents[2],
                                                     'rml',
                                                     HRRIXS_100m_blaze_6000_rml_file_name+'.rml')
HRRIXS_6000_bw  = [0.0003]          # in %, only for RP-simulations useable. For Flux the results are wrong.
HRRIXS_6000_cff = [25]
HRRIXS_6000_slitsize = [0.002, 0.001] # in mm


############################################################################
# #   PARAMS HRRIXS 100 m with 400 l/mm
# HRRIXS_100m_blaze_400BW_rml_file_name     = 'HRRIXS_100m_400lpmm_KB_mono'
# HRRIXS_100m_blaze_400BW_sim_name                           = HRRIXS_100m_blaze_400BW_rml_file_name+'BW_0p1'
# HRRIXS_100m_blaze_400BW_file_path                          = os.path.join(Path(__file__).resolve().parents[2],
#                                                      'rml',
#                                                      HRRIXS_100m_blaze_400BW_rml_file_name+'.rml')
# HRRIXS_400BW_cff = [1.6]
# HRRIXS_400BW_slitsize = [20/1000] # in mm


# #   PARAMS HRRIXS 100 m with 1200 l/mm
# HRRIXS_100m_blaze_1200BW_rml_file_name     = 'HRRIXS_100m_1200lpmm_KB_mono'
# HRRIXS_100m_blaze_1200BW_sim_name                           = HRRIXS_100m_blaze_1200BW_rml_file_name+'BW_0p1'
# HRRIXS_100m_blaze_1200BW_file_path                          = os.path.join(Path(__file__).resolve().parents[2],
#                                                      'rml',
#                                                      HRRIXS_100m_blaze_1200BW_rml_file_name+'.rml')
# HRRIXS_1200BW_cff = [1.8]
# HRRIXS_1200BW_slitsize = [20/1000] # in mm

###################################################################################
#   grating 6000
gr6000_eff_path  = os.path.abspath(
                            os.path.join(Path(__file__).resolve().parents[5], 
                            'gratings',
                            'gr6000_HR-RIXS',
                            'Gr6000_k1_cff25.csv')
                            )
gr6000_eff = pd.read_csv(gr6000_eff_path)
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
