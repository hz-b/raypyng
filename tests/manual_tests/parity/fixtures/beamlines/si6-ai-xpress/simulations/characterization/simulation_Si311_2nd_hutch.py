from b3_beamlines.dipole_machine_params import dipole_emittance_standard

from raypyng import Simulate

from parameter import si311_2nd_hutch_file_path as rml_file
from parameter import si311_2nd_hutch_sim_name as sim_name
from parameter import energy_si311 as energy, rounds_311 as rounds, ncpu, nrays
from parameter import bendingRadius

from parameter import raypyng_force
sim = Simulate(rml_file, hide=True)

rml=sim.rml
beamline = sim.rml.beamline

dipole_2_params = dipole_emittance_standard["dipole_2"]


# define a list of dictionaries with the parameters to scan
params = [  
            {beamline.Dipole.photonEnergy:energy},
            {beamline.Dipole.bendingRadius:bendingRadius},
            {beamline.Dipole.numberRays:nrays}
        ]

# source parameters (Dips uses sig_x_mm and sig_y_mm, IDs uses sig_x_um and sig_y_um)
params.extend([{beamline.Dipole.sourceWidth:dipole_2_params['sig_x_mm']},
               {beamline.Dipole.sourceHeight:dipole_2_params['sig_y_mm']},
               {beamline.Dipole.verEbeamDiv:dipole_2_params['sig_yp_urad']},
             ])

#and then plug them into the Simulation class
sim.params=params

# sim.simulation_folder = '/home/simone/Documents/RAYPYNG/raypyng/test'
sim.simulation_name = sim_name

# repeat the simulations as many time as needed
sim.repeat = rounds

sim.analyze = False # don't let RAY-UI analyze the results
sim.raypyng_analysis=True # let raypyng analyze the results


## This must be a list of dictionaries
sim.exports  =  [
                {beamline.DetectorAtFocus:['RawRaysOutgoing']}, 
                 {beamline.CR2:['RawRaysOutgoing']}
                 ]

#uncomment to run the simulations
sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=True, remove_round_folders=True)
