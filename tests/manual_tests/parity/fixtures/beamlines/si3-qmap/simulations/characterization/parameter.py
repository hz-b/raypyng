import numpy as np
import os
import pandas as pd
from pathlib import Path
from undulator.ue65.spectra import ue65_hl as undulator


this_file_dir   = os.path.dirname(os.path.realpath(__file__))
ncpu = 4
nrays=0.05e6
rounds = 1

# PARAMS FOR QMAP 300l/mm GRATING SIMULATIONS 

energy = np.arange(100, 1000, 50)
energy_spread = 0.025
SlitSize = np.array([.015]) # mm
QMAP_sim_name = 'QMAP'
QMAP_file_name  = 'QMAP'
QMAP_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     QMAP_file_name+'.rml')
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
