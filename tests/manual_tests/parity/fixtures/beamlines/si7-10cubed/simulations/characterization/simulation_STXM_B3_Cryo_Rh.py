from b3_beamlines.machine_params import emittance_standard

from raypyng import Simulate

from parameter import STXM_B3_Cryo_Rh_file_path as rml_file
from parameter import STXM_B3_Cryo_Rh_sim_name as sim_name
from parameter import undulator_B3
from parameter import energy_B3 as energy
from parameter import SlitSize, rounds, ncpu
from parameter import nrays_flux as nrays
from parameter import cff_B3 as cff 
from parameter import source_energy_bw

from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rml=sim.rml
beamline = sim.rml.beamline


# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.PG.cFactor:cff},
            {beamline.ExitSlit.openingHeight:SlitSize},
            {beamline.SU.photonEnergy:energy},
            {beamline.SU.energySpread:source_energy_bw},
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
sim.simulation_name = sim_name

# repeat the simulations as many time as needed
sim.repeat = rounds

sim.analyze = False # don't let RAY-UI analyze the results
sim.raypyng_analysis=True # let raypyng analyze the results


sim.undulator_table=undulator_B3

## This must be a list of dictionaries
sim.exports  =  [{beamline.ExitSlit:['RawRaysOutgoing']},
                 {beamline.DetectorAtFocus:['RawRaysOutgoing']}]


#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=True, remove_round_folders=True)
