from pathlib import Path
import os
import sys


# Now regular absolute import works
from b3_beamlines.machine_params import emittance_standard

from raypyng import Simulate

from parameter import delixirs_xpcs_vls2_toroid_file_path as rml_file
from parameter import delixirs_xpcs_vls2_toroid_sim_name as sim_name
from parameter import undulator_coherent as undulator
from parameter import energies_vls2_toroid as energies, ncpu   
from parameter import SlitSize_vls2_toroid as SlitSize, cff_vls2_toroid as cff
from parameter import nrays, rounds


from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rml=sim.rml
beamline = sim.rml.beamline

# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.SU.photonEnergy:energies},
            {beamline.PG.cFactor:cff}, 
            {beamline.ExitSlit.openingHeight:SlitSize},
            {beamline.SU.numberRays:nrays}
        ]

# source parameters (Dips uses sig_x_mm and sig_y_mm, IDs uses sig_x_um and sig_y_um)
params.extend([{beamline.SU.electronSigmaX:emittance_standard['sig_x_um']},
               #{beamline.SU.electronSigmaXs:emittance_standard['sig_xp_urad']},        #for the horizontal PGM would be the opposite (sig_yp_urad)
               {beamline.SU.electronSigmaY:emittance_standard['sig_y_um']},
               {beamline.SU.electronSigmaYs:emittance_standard['sig_yp_urad']},
             ])

#and then plug them into the Simulation class
sim.params=params

# sim.simulation_folder = '/home/simone/Documents/RAYPYNG/raypyng/test'
sim.simulation_name = sim_name+'_coherent'

# repeat the simulations as many time as needed
sim.repeat = rounds

sim.analyze = False # don't let RAY-UI analyze the results
sim.raypyng_analysis=True # let raypyng analyze the results

# sim.reflectivity(True)

sim.undulator_table=undulator

## This must be a list of dictionaries
sim.exports  =  [{beamline.ExitSlit:['RawRaysOutgoing']},
                 {beamline.DetectorAtFocus:['RawRaysOutgoing']}]


#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=True, remove_round_folders=True)
