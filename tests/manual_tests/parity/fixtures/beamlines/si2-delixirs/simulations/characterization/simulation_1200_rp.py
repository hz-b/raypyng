from pathlib import Path
import os
import sys


# Now regular absolute import works
from b3_beamlines.machine_params import emittance_standard

from raypyng import Simulate

from parameter import delixirs_1200_file_path as rml_file
from parameter import delixirs_1200_sim_name as sim_name
from parameter import undulator
from parameter import energy_1200_rp, ncpu   
from parameter import SlitSize_1200, cff_1200
from parameter import nrays_rp as nrays, rounds_rp as rounds


from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rml=sim.rml
beamline = sim.rml.beamline

# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.PG.cFactor:cff_1200}, 
            {beamline.ExitSlit.openingHeight:SlitSize_1200},
            {beamline.SU.photonEnergy:energy_1200_rp},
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
sim.simulation_name = sim_name+'_rp'

# repeat the simulations as many time as needed
sim.repeat = rounds

sim.analyze = False # don't let RAY-UI analyze the results
sim.raypyng_analysis=True # let raypyng analyze the results

sim.reflectivity(False)

sim.undulator_table=undulator

## This must be a list of dictionaries
sim.exports  =  [{beamline.ExitSlit:['RawRaysOutgoing']},
                 {beamline.DetectorAtFocus:['RawRaysOutgoing']}]


#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=True, remove_round_folders=True)
