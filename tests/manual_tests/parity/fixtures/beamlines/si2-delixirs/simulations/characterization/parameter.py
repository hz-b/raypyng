import numpy as np
import os
from pathlib import Path
from undulator.ivue42.spectra import ivue42_hl as undulator
from b3_beamlines.multilayer_monochromator_efficiency import efficiency_cr_c_2400_1order_d_5_0nm as efficiency_2400

ncpu = 29
nrays_flux=5e5
rounds_flux = 20

nrays_rp=5e5
rounds_rp = 50

# PARAMS FOR delixirs 1200l/mm GRATING SIMULATIONS 3 micron
# energy for flux simulations
energy_1200 = np.arange(200, 2101,10)
# energy for rp simulations
energy_1200_rp = np.arange(200, 2101,50)

SlitSize_1200 = np.array([.01]) # mm
cff_1200      = np.array([2.25, 5, 7]) # at ten we only loose flux
delixirs_1200_sim_name = 'DELIXIRS_1200'
delixirs_1200_file_name  = 'delixirs_1200'
delixirs_1200_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     delixirs_1200_file_name+'.rml')

# PARAMS FOR delixirs 2400l/mm GRATING SIMULATIONS 3 micron
SlitSize_2400 = np.array([.010]) # mm
delixirs_2400_sim_name = 'DELIXIRS_2400'
delixirs_2400_file_name  = 'delixirs_2400'
delixirs_2400_file_path  = os.path.join(Path(__file__).resolve().parents[2],
                                     'rml',
                                     delixirs_2400_file_name+'.rml')

# multilayer

# limit simulations to 6 keV
efficiency_2400_original = efficiency_2400[efficiency_2400['Energy[eV]']<=6000]

# efficiency, energy and cff for flux simulations
efficiency_2400 = efficiency_2400_original.iloc[::1].reset_index(drop=True)
cff_2400    = efficiency_2400['cff'].to_numpy().flatten()
energy_2400 = efficiency_2400['Energy[eV]'].to_numpy().flatten()

# efficiency, energy and cff for rp simulations
efficiency_2400_rp = efficiency_2400_original.iloc[::20].reset_index(drop=True)
cff_2400_rp    = efficiency_2400_rp['cff'].to_numpy().flatten()
energy_2400_rp = efficiency_2400_rp['Energy[eV]'].to_numpy().flatten()

if __name__ == "__main__":
    print(energy_1200.shape)
    print(efficiency_2400.shape)
    print(efficiency_2400_rp.shape)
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
