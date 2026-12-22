from pathlib import Path
from b3_beamlines.machine_params import emittance_standard
from runtime import Simulate


def main():
    from parameter import delixirs_1200_file_path as rml_file
    from parameter import delixirs_1200_sim_name as sim_name
    from parameter import undulator, energy_1200_rp, SlitSize_1200, cff_1200
    from parameter import nrays_rp as nrays, rounds_rp as rounds

    from parameter import raypyng_force
    sim = Simulate(rml_file, hide=True)
    beamline = sim.rml.beamline
    params = [
        {beamline.PG.cFactor: cff_1200},
        {beamline.ExitSlit.openingHeight: SlitSize_1200},
        {beamline.SU.photonEnergy: energy_1200_rp},
        {beamline.SU.numberRays: nrays},
    ]
    params.extend([
        {beamline.SU.electronSigmaX: emittance_standard['sig_x_um']},
        {beamline.SU.electronSigmaY: emittance_standard['sig_y_um']},
        {beamline.SU.electronSigmaYs: emittance_standard['sig_yp_urad']},
    ])
    sim.params = params
    sim.path = str(Path(__file__).resolve().parent)
    sim.simulation_name = sim_name + '_rp'
    sim.repeat = rounds
    sim.analyze = False
    sim.raypyng_analysis = True
    sim.reflectivity(False)
    sim.undulator_table = undulator
    sim.exports = [{beamline.ExitSlit: ['RawRaysOutgoing']},
                   {beamline.DetectorAtFocus: ['RawRaysOutgoing']}]
    sim._simulation_timeout = 300.0
    sim.run(multiprocessing='auto', force=raypyng_force, remove_rawrays=True, remove_round_folders=True)


if __name__ == '__main__':
    main()
