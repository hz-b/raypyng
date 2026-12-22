from b3_beamlines.machine_params import emittance_standard

from raypyng import Simulate

from parameter import nrays_rp, rounds, ncpu
from parameter import HRRIXS_energy_rp    as energy
from parameter import HRRIXS_undulator    as undulator
from parameter import HRRIXS_100m_blaze_6000_file_path as rml_file
from parameter import HRRIXS_100m_blaze_6000_sim_name  as sim_name
from parameter import HRRIXS_6000_cff as HRRIXS_cff
from parameter import HRRIXS_6000_slitsize as HRRIXS_slitsize
from parameter import HRRIXS_6000_bw
from parameter import gr6000_eff as grating_efficiency

from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rounds = rounds*13

rml=sim.rml
beamline = sim.rml.beamline

# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.SU.numberRays:nrays_rp},
            {beamline.SU.photonEnergy:energy},
            {beamline.SU.energySpread:HRRIXS_6000_bw},
            {beamline.PG.cFactor:HRRIXS_cff},
            {beamline.ExitSlit.openingHeight:HRRIXS_slitsize}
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

# Who will analyze ttheeh data
sim.analyze = False # don't let RAY-UI analyze the results
sim.raypyng_analysis=True # let raypyng analyze the results

sim.reflectivity(False)

# Load the undulator table
sim.undulator_table=undulator

# grating efficiency
sim.efficiency = grating_efficiency

## This must be a list of dictionaries
sim.exports  =  [{beamline.DetectorAtFocus:['RawRaysOutgoing']},
                 {beamline.ExitSlit:['RawRaysOutgoing']}]

#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=True, remove_round_folders=True)
