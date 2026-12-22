import numpy as np
import os
from pathlib import Path


ncpu = 30
nrays=2.5e5
rounds_111 = 20
rounds_311 = 20
magnetic_field = {3:2.8, }  # magnetic_field[T]:bending_radius[m]
bendingRadius = np.array(list(magnetic_field.values()))

# Si111
fine_step = 500
medium_step = 500
big_step=1000
e1   = np.arange(2000, 10000,medium_step)
e1_b = np.arange(3900, 10000,medium_step)
e2   = np.arange(10000, 40000+1,big_step) 

energy_si111 = np.concatenate((e1, e2))
energy_si311 = np.concatenate((e1_b, e2))

si111_1st_hutch_sim_name = 'AI-XPRESS_Si111_1st_hutch'
si111_1st_hutch_file_name  = 'AI-XPRESS_Si111_1st_hutch'
si111_1st_hutch_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     si111_1st_hutch_file_name+'.rml')

si311_1st_hutch_sim_name = 'AI-XPRESS_Si311_1st_hutch'
si311_1st_hutch_file_name  = 'AI-XPRESS_Si311_1st_hutch'
si311_1st_hutch_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     si311_1st_hutch_file_name+'.rml')    

si111_2nd_hutch_sim_name = 'AI-XPRESS_Si111_2nd_hutch'
si111_2nd_hutch_file_name  = 'AI-XPRESS_Si111_2nd_hutch'
si111_2nd_hutch_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     si111_2nd_hutch_file_name+'.rml')

si311_2nd_hutch_sim_name = 'AI-XPRESS_Si311_2nd_hutch'
si311_2nd_hutch_file_name  = 'AI-XPRESS_Si311_2nd_hutch'
si311_2nd_hutch_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     si311_2nd_hutch_file_name+'.rml')
# CDR runner settings; by default the configured repeat counts are unchanged.
_cdr_rounds_factor = int(os.environ.get("B3_CDR_ROUNDS_FACTOR", "1"))
if _cdr_rounds_factor < 1:
    raise ValueError("B3_CDR_ROUNDS_FACTOR must be a positive integer")
_cdr_target_text = os.environ.get("B3_CDR_TARGET_ROUNDS")
if _cdr_target_text is not None:
    _cdr_target_rounds = int(_cdr_target_text)
    if _cdr_target_rounds < 1:
        raise ValueError("B3_CDR_TARGET_ROUNDS must be a positive integer")
    rounds_111 = rounds_311 = _cdr_target_rounds
else:
    rounds_111 *= _cdr_rounds_factor
    rounds_311 *= _cdr_rounds_factor
raypyng_force = os.environ.get("B3_CDR_FORCE", "true").lower() == "true"
