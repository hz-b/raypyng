from b3_beamlines.machine_params import emittance_standard

from raypyng import Simulate

from parameter import QMAP_file_path as rml_file
from parameter import QMAP_sim_name as sim_name
from parameter import undulator
from parameter import energy, energy_spread
from parameter import rounds, ncpu   
from parameter import SlitSize, nrays


from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rml=sim.rml
beamline = sim.rml.beamline


# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.ExitSlit.openingHeight:SlitSize},
            {beamline.UE65.photonEnergy:energy},
            {beamline.UE65.numberRays:nrays},
            {beamline.UE65.energySpread:energy_spread}
        ]

# source parameters (Dips uses sig_x_mm and sig_y_mm, IDs uses sig_x_um and sig_y_um)
params.extend([{beamline.UE65.electronSigmaX:emittance_standard['sig_x_um']},
               {beamline.UE65.electronSigmaY:emittance_standard['sig_y_um']},
               {beamline.UE65.electronSigmaYs:emittance_standard['sig_yp_urad']},
             ])

#and then plug them into the Simulation class
sim.params=params

# sim.simulation_folder = '/home/simone/Documents/RAYPYNG/raypyng/test'
sim.simulation_name = sim_name

# repeat the simulations as many time as needed
sim.repeat = rounds

sim.analyze = False # don't let RAY-UI analyze the results
sim.raypyng_analysis=True # let raypyng analyze the results


sim.undulator_table=undulator

## This must be a list of dictionaries
sim.exports  =  [
                 {beamline.DetectorAtFocus:['RawRaysOutgoing']}]


#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=False, remove_round_folders=False)
