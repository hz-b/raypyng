import os
"""Same setup as characterization/parameter.py, restricted to the CDR extension."""
from pathlib import Path
import numpy as np
from undulator.ivue42.spectra import ivue42_hl as undulator

energy_1200 = np.linspace(108.0, 200.0, 6)
energy_1200_rp = energy_1200
cff_1200 = np.array([2.25])
SlitSize_1200 = np.array([0.01])
nrays_flux = 5e5
rounds_flux = 20
nrays_rp = 5e5
rounds_rp = 50
delixirs_1200_sim_name = 'DELIXIRS_1200_cdr_108_200'
delixirs_1200_file_path = str(Path(__file__).resolve().parents[2] / 'rml/delixirs_1200.rml')
# CDR runner settings; by default the configured repeat counts are unchanged.
_cdr_rounds_factor = int(os.environ.get("B3_CDR_ROUNDS_FACTOR", "1"))
if _cdr_rounds_factor < 1:
    raise ValueError("B3_CDR_ROUNDS_FACTOR must be a positive integer")
_cdr_target_text = os.environ.get("B3_CDR_TARGET_ROUNDS")
if _cdr_target_text is not None:
    _cdr_target_rounds = int(_cdr_target_text)
    if _cdr_target_rounds < 1:
        raise ValueError("B3_CDR_TARGET_ROUNDS must be a positive integer")
    rounds_flux = rounds_rp = _cdr_target_rounds
else:
    rounds_flux *= _cdr_rounds_factor
    rounds_rp *= _cdr_rounds_factor
raypyng_force = os.environ.get("B3_CDR_FORCE", "true").lower() == "true"
