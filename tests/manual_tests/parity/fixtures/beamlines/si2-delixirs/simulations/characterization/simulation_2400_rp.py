import os
import sys
from pathlib import Path


# Now regular absolute import works
from b3_beamlines.machine_params import emittance_standard

from raypyng import Simulate

# define the values of the parameters to scan 
from parameter import energy_2400_rp as energy, cff_2400_rp as cff
from parameter import SlitSize_2400 as SlitSize
from parameter import ncpu
from parameter import undulator
from parameter import efficiency_2400_rp as efficiency
from parameter import delixirs_2400_file_path as rml_file
from parameter import delixirs_2400_sim_name as sim_name
from parameter import nrays_rp as nrays, rounds_rp as rounds


from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rml=sim.rml
beamline = sim.rml.beamline

# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.ExitSlit.openingHeight:SlitSize},
            {beamline.SU.photonEnergy:energy, 
             beamline.PG.cFactor:cff}, 
            {beamline.SU.numberRays:nrays}, 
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

sim.analyze = False # let RAY-UI analyze the results
sim.raypyng_analysis = True # let RAY-UI analyze the results

sim.reflectivity(False)
## This must be a list of dictionaries
sim.exports  =  [{beamline.ExitSlit:['RawRaysOutgoing']},
                 {beamline.DetectorAtFocus:['RawRaysOutgoing']}]

sim.undulator_table=undulator

sim.efficiency = efficiency

#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_round_folders=True, remove_rawrays=True)