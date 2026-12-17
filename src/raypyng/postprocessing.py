import os
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pandas as pd
from natsort import natsorted, ns

from .diodes import AXUVDiode, GaASPDiode


class RayProperties:
    def __init__(self, input=None, filename=None, undulator_table=None):
        base_columns = [
            "SourcePhotonFlux",
            "SourceBandwidth",
            "NumberRaysSurvived",
            "PercentageRaysSurvived",
            "PhotonEnergy",
            "Bandwidth",
            "HorizontalFocusFWHM",
            "VerticalFocusFWHM",
            "HorizontalDivergenceFWHM",
            "VerticalDivergenceFWHM",
            "HorizontalCenter",
            "VerticalCenter",
        ]
        additional_columns = [
            "PhotonFlux",
            "EnergyPerMilPerBw",
            "FluxPerMilPerBwPerc",
            "FluxPerMilPerBwAbs",
            "AXUVCurrentAmp",
            "GaAsPCurrentAmp",
        ]

        self.columns = base_columns.copy()  # Use copy to avoid modifying the original list
        if undulator_table is not None:
            for additional_column in additional_columns:
                if additional_column in ["EnergyPerMilPerBw", "FluxPerMilPerBwPerc"]:
                    self.columns.append(additional_column)  # Only append once per your logic
                else:
                    for ind in range(int(len(undulator_table.columns) / 2)):
                        self.columns.append(f"{additional_column}{int(1 + ind * 2)}")
        else:
            for additional_column in additional_columns:
                self.columns.append(additional_column)

        if input is not None:
            self.df = pd.DataFrame(input, columns=self.columns)
        elif filename is not None:
            self.df = pd.read_csv(filename, names=self.columns, comment="#", skiprows=1)
        else:
            # Initialize an empty DataFrame with specified columns
            self.df = pd.DataFrame({col: pd.Series(dtype="float") for col in self.columns})

    def save(self, filename):
        """Save current object into a CSV file."""
        self.df.to_csv(filename, index=False)

    def concat(self, other):
        """Concatenates another RayProperties object to current."""
        concatenated_df = pd.concat([self.df, other.df], ignore_index=True)
        return RayProperties(input=concatenated_df)

    def __str__(self):
        """String representation for easy viewing."""
        return str(self.df)


class PostProcess:
    """class to post-process the data.

    It works only if the exported data are RawRaysOutgoing
    """

    def __init__(self) -> None:

        self.format_saved_files = ".dat"
        self.axuv_diode = AXUVDiode()
        self.gaasp_diode = GaASPDiode()

    def _list_files(self, dir_path: str, contain_str: str = None, end_filename: str = None):
        """
        List all the files in dir_path that contain a certain string and/or
        end with a specified string.
        At least one of contain_str or end_filename must be provided.

        Args:
            dir_path (str): Path to a folder.
            contain_str (str, optional): String that must be contained in the filenames.
                                        Defaults to None.
            end_filename (str, optional): String that the filenames must end with.
                                        Defaults to None.

        Returns:
            list: List of files in dir_path that meet the criteria.
        """
        if contain_str is None and end_filename is None:
            raise ValueError("At least one of 'contain_str' or 'end_filename' must be provided.")

        res = []  # List to store files
        for file in os.listdir(dir_path):
            if contain_str is not None and contain_str in file:
                if end_filename is None or file.endswith(end_filename):
                    res.append(os.path.join(dir_path, file))
            elif end_filename is not None and file.endswith(end_filename):
                res.append(os.path.join(dir_path, file))

        # Assuming natsorted and ns are properly imported and available in the context
        return natsorted(res, alg=ns.IGNORECASE)

    def _extract_sim_index(self, filepath: str):
        filename = os.path.basename(filepath)
        sim_index = filename.split("_", 1)[0]
        return int(sim_index) if sim_index.isdigit() else None

    def _extract_fwhm(self, rays: np.array):
        """Calculate the fwhm of the rays.

        If less than 100 rays are passed check what is the standard deviation of the array.
        Else, make a histogram and locate the half-maximum crossings with np.where.

        Args:
            rays (np:array): the energy of the x-rays

        Returns:
            float: fwhm
        """
        n = rays.shape[0]
        if n < 100:
            return 2 * np.sqrt(2 * np.log(2)) * np.std(rays)

        # Issue K: single histogram with auto bin count; np.where replaces Python list comp
        bins = max(30, int(np.sqrt(n)))
        y, x_bins = np.histogram(rays, bins=bins)
        x = (x_bins[1:] + x_bins[:-1]) / 2
        above_half = np.where(y > np.amax(y) / 2.0)[0]
        if above_half.size >= 2:
            fwhm = float(x[above_half[-1]] - x[above_half[0]])
        else:
            fwhm = 0.0
        if fwhm <= 0:
            fwhm = 2 * np.sqrt(2 * np.log(2)) * np.std(rays)
        return fwhm

    def _extract_divergence_fwhm(self, direction_component: np.array, dz_component: np.array):
        with np.errstate(divide="ignore", invalid="ignore"):
            divergence = np.degrees(np.arctan(direction_component / dz_component))
        divergence = divergence[np.isfinite(divergence)]
        if divergence.size == 0:
            return np.nan
        return self._extract_fwhm(divergence)

    def _extract_intensity(self, rays):
        """Return the effective ray count.

        For rayx exports the per-ray |E|² weight column ({element}_W) is present
        and its sum gives the intensity-weighted equivalent of NumberRaysSurvived,
        already normalised to the source ray count.  For RAY-UI exports (no weight
        column) we fall back to a simple row count.

        Accepts either a pandas DataFrame (what postprocess_RawRays loads) or a
        numpy structured/plain array.
        """
        if isinstance(rays, pd.DataFrame):
            for col in rays.columns:
                if col.endswith("_W"):
                    return float(rays[col].sum())
            return rays.shape[0]
        if rays.dtype.names:
            for col in rays.dtype.names:
                if col.endswith("_W"):
                    return float(rays[col].sum())
        return rays.shape[0]

    def _extract_source_properties(self, rml_filename):
        """Read source properties from legacy and current RAY-UI RML layouts."""
        root = ElementTree.parse(rml_filename).getroot()
        source = next(
            oe
            for oe in root.findall("./beamline/object")
            if oe.find(".//param[@id='photonEnergy']") is not None
        )

        def source_param(param_id):
            return source.find(f".//param[@id='{param_id}']")

        nrays_param = source_param("numberRays")
        if nrays_param is None:
            nrays_param = root.find("./tracing/param[@id='numberRays']")
        nrays = float(nrays_param.text)
        try:
            flux = float(source_param("photonFlux").text)
        except (ValueError, AttributeError, TypeError):
            flux = np.nan
        energy = float(source_param("photonEnergy").text)
        spread_type = source_param("energySpreadType")
        if spread_type is not None and spread_type.get("comment") in ("whiteband", "white band"):
            bandwidth = float(source_param("energySpread").text)
            spread_unit = source_param("energySpreadUnit")
            if spread_unit is not None:
                if spread_unit.get("comment") == "%":
                    bandwidth = energy * bandwidth / 100
                else:
                    bandwidth = np.nan
            else:
                bandwidth = energy * bandwidth / 100
        else:
            bandwidth = np.nan
        return flux, nrays, energy, bandwidth

    def extract_nrays_from_source(self, rml_filename):
        """Extract photon flux and number of rays from rml file."""
        flux, nrays, _energy, _bw = self._extract_source_properties(rml_filename)
        return flux, nrays

    def extract_bw_from_source(self, rml_filename):
        """Extract source bandwidth from rml file."""
        _flux, _nrays, _energy, bandwidth = self._extract_source_properties(rml_filename)
        return bandwidth

    def extract_energy_from_source(self, rml_filename):
        """Extract photon energy from rml file."""
        _flux, _nrays, energy, _bw = self._extract_source_properties(rml_filename)
        return energy

    def postprocess_RawRays(
        self,
        exported_element: str = None,
        exported_object: str = None,
        dir_path: str = None,
        sim_number: str = None,
        rml_filename: str = None,
        suffix: str = None,
        remove_rawrays: bool = False,
        undulator_table=None,
        efficiency=None,
    ):
        """
        PostProcess routine of the RawRaysOutgoing extracted files.

        The method looks in the folder `dir_path` for a file with the filename:

            ``filename = os.path.join(dir_path, sim_number + exported_element +
            '-' + exported_object + '.csv')``

        For each file, it calculates the number of rays, bandwidth, horizontal and vertical
        focus size. It saves the results in an array formatted as:

            ``[n_rays, bandwidth, hor_focus, vert_focus]``

        The array is then saved to:

            ``os.path.join(dir_path, sim_number + exported_element + '_analyzed_rays.npy')``

        Args:
            exported_element (list, optional): List of exported element names as strings.
                Defaults to None.

            exported_object (str, optional): The exported object, tested only with RawRaysOutgoing.
                Defaults to None.

            dir_path (str, optional): Folder where the file to process is located.
                Defaults to None.

            sim_number (str, optional): Prefix of the file, typically the simulation number with a
                prepended `_`, e.g., ``0_``. Defaults to None.
        """

        if suffix is None:
            suffix = ""
        else:
            if suffix[0] != "_":
                suffix = "_" + suffix
        source_photon_flux, source_n_rays, energy, bw_source = self._extract_source_properties(
            rml_filename
        )
        # deal with the case that the source has no photon flux
        try:
            source_photon_flux = float(source_photon_flux)
        except (ValueError, TypeError):
            source_photon_flux = np.nan
        source_n_rays = float(source_n_rays)
        filename = os.path.join(
            dir_path, sim_number + exported_element + "-" + exported_object + ".csv"
        )
        # RAY-UI exports carry a three-line preamble: a "sep=<TAB>" hint, the column
        # names, and a units row ("#  #  #  mm  mm ... eV").  ``comment="#"`` drops
        # the units row -- np.genfromtxt used to do this only as a side effect of its
        # default comments='#'.  Without it pandas reads that row as strings, turns
        # every column into object dtype, and the analysis below silently NaNs out.
        try:
            rays = pd.read_csv(filename, sep="\t", skiprows=1, comment="#", dtype=np.float64)
        except ValueError:
            # Degrade the way genfromtxt did: coerce per-column instead of failing.
            rays = pd.read_csv(filename, sep="\t", skiprows=1, comment="#")
            rays = rays.apply(pd.to_numeric, errors="coerce")
        ray_properties = RayProperties(undulator_table=undulator_table)
        # account for the case that no rays survived
        try:
            ray_properties.df.loc[0, "PhotonEnergy"] = energy
            if rays.shape[0] == 0:  # if no rays survived
                # source photon flux
                ray_properties.df.loc[0, "SourcePhotonFlux"] = source_photon_flux
                pass
            else:
                ray_properties.df.loc[0, "SourcePhotonFlux"] = source_photon_flux
                ray_properties.df.loc[0, "SourceBandwidth"] = bw_source
                ray_properties.df.loc[0, "NumberRaysSurvived"] = self._extract_intensity(rays)
                ray_properties.df.loc[0, "PercentageRaysSurvived"] = (
                    self._calculate_percentage_rays(
                        ray_properties.df.loc[0, "NumberRaysSurvived"],
                        source_n_rays,
                        efficiency=efficiency,
                        photon_energy=energy,
                    )
                )

                bw = self._extract_fwhm(rays[f"{exported_element}_EN"])
                ray_properties.df.loc[0, "Bandwidth"] = bw
                ray_properties.df.loc[0, "HorizontalFocusFWHM"] = self._extract_fwhm(
                    rays[f"{exported_element}_OX"]
                )
                ray_properties.df.loc[0, "VerticalFocusFWHM"] = self._extract_fwhm(
                    rays[f"{exported_element}_OY"]
                )
                ray_properties.df.loc[0, "HorizontalDivergenceFWHM"] = (
                    self._extract_divergence_fwhm(
                        rays[f"{exported_element}_DX"], rays[f"{exported_element}_DZ"]
                    )
                )
                ray_properties.df.loc[0, "VerticalDivergenceFWHM"] = self._extract_divergence_fwhm(
                    rays[f"{exported_element}_DY"], rays[f"{exported_element}_DZ"]
                )
                ray_properties.df.loc[0, "HorizontalCenter"] = np.mean(
                    rays[f"{exported_element}_OX"]
                )
                ray_properties.df.loc[0, "VerticalCenter"] = np.mean(rays[f"{exported_element}_OY"])
                if undulator_table is None:
                    photon_flux = (
                        source_photon_flux
                        / 100
                        * ray_properties.df.loc[0, "PercentageRaysSurvived"]
                    )
                    ray_properties.df.loc[0, "PhotonFlux"] = photon_flux
                    ray_properties.df.loc[0, "EnergyPerMilPerBw"] = self._energy_permil_perbw(
                        bw, bw_source
                    )
                    ray_properties.df.loc[0, "FluxPerMilPerBwPerc"] = self._flux_permil_perbw(
                        bw, bw_source, ray_properties.df.loc[0, "PercentageRaysSurvived"]
                    )
                    ray_properties.df.loc[0, "FluxPerMilPerBwAbs"] = self._flux_permil_perbw(
                        bw, bw_source, ray_properties.df.loc[0, "PhotonFlux"]
                    )
                    ray_properties.df.loc[0, "AXUVCurrentAmp"] = (
                        self.axuv_diode.convert_photons_to_amp(energy, photon_flux)
                    )
                    ray_properties.df.loc[0, "GaAsPCurrentAmp"] = (
                        self.gaasp_diode.convert_photons_to_amp(energy, photon_flux)
                    )
                else:
                    for ind in range(int(len(undulator_table.columns) / 2)):
                        harmonic = 1 + ind * 2
                        photon_flux = self._calculate_flux_undulator_table(
                            energy,
                            ray_properties.df.loc[0, "PercentageRaysSurvived"],
                            undulator_table,
                            harmonic,
                        )
                        ray_properties.df.loc[0, f"PhotonFlux{harmonic}"] = photon_flux
                        if ind == 0:
                            ray_properties.df.loc[0, "EnergyPerMilPerBw"] = (
                                self._energy_permil_perbw(bw, bw_source)
                            )
                            ray_properties.df.loc[0, "FluxPerMilPerBwPerc"] = (
                                self._flux_permil_perbw(
                                    bw,
                                    bw_source,
                                    ray_properties.df.loc[0, "PercentageRaysSurvived"],
                                )
                            )
                        ray_properties.df.loc[0, f"FluxPerMilPerBwAbs{harmonic}"] = (
                            self._flux_permil_perbw(
                                bw, bw_source, ray_properties.df.loc[0, f"PhotonFlux{harmonic}"]
                            )
                        )
                        ray_properties.df.loc[0, f"AXUVCurrentAmp{harmonic}"] = (
                            self.axuv_diode.convert_photons_to_amp(energy, photon_flux)
                        )
                        ray_properties.df.loc[0, f"GaAsPCurrentAmp{harmonic}"] = (
                            self.gaasp_diode.convert_photons_to_amp(energy, photon_flux)
                        )

        except Exception as e:
            # Behaviour is unchanged -- every field falls back to NaN and the .dat is
            # still written -- but say so, otherwise a parsing regression here produces
            # NaN-filled results while the run reports success.
            print(f"WARNING! postprocessing failed for {filename}: {e}", flush=True)
            ray_properties.df.loc[0, "SourcePhotonFlux"] = np.nan
            ray_properties.df.loc[0, "NumberRaysSurvived"] = np.nan
            ray_properties.df.loc[0, "PercentageRaysSurvived"] = np.nan
            ray_properties.df.loc[0, "Bandwidth"] = np.nan
            ray_properties.df.loc[0, "HorizontalFocusFWHM"] = np.nan
            ray_properties.df.loc[0, "VerticalFocusFWHM"] = np.nan
            ray_properties.df.loc[0, "HorizontalDivergenceFWHM"] = np.nan
            ray_properties.df.loc[0, "VerticalDivergenceFWHM"] = np.nan
            ray_properties.df.loc[0, "HorizontalCenter"] = np.nan
            ray_properties.df.loc[0, "VerticalCenter"] = np.nan
            if undulator_table is None:
                ray_properties.df.loc[0, "PhotonFlux"] = np.nan
                ray_properties.df.loc[0, "EnergyPerMilPerBw"] = np.nan
                ray_properties.df.loc[0, "FluxPerMilPerBwPerc"] = np.nan
                ray_properties.df.loc[0, "FluxPerMilPerBwAbs"] = np.nan
                ray_properties.df.loc[0, "AXUVCurrentAmp"] = np.nan
                ray_properties.df.loc[0, "GaAsPCurrentAmp"] = np.nan
            else:
                for ind in range(int(len(undulator_table.columns) / 2)):
                    harmonic = 1 + ind * 2
                    ray_properties.df.loc[0, f"PhotonFlux{harmonic}"] = np.nan
                    if ind == 0:
                        ray_properties.df.loc[0, "EnergyPerMilPerBw"] = np.nan
                        ray_properties.df.loc[0, "FluxPerMilPerBwPerc"] = np.nan
                    ray_properties.df.loc[0, f"FluxPerMilPerBwAbs{harmonic}"] = np.nan
                    ray_properties.df.loc[0, f"AXUVCurrentAmp{harmonic}"] = np.nan
                    ray_properties.df.loc[0, f"GaAsPCurrentAmp{harmonic}"] = np.nan
        new_filename = os.path.join(
            dir_path, sim_number + exported_element + "_analyzed_rays" + suffix + ".dat"
        )
        ray_properties.save(new_filename)
        if remove_rawrays:
            remove_file(filename)
        return

    def _calculate_flux_undulator_table(self, energy, percent, undulator_table, harmonic):
        energy_column = f"Energy{harmonic}[eV]"
        photons_column = f"Photons{harmonic}"

        harmonic_table = undulator_table[[energy_column, photons_column]].dropna()
        if not harmonic_table[energy_column].is_monotonic_increasing:
            harmonic_table = harmonic_table.sort_values(by=energy_column)

        harmonic_energies = harmonic_table[energy_column].to_numpy(dtype=float)
        harmonic_photons = harmonic_table[photons_column].to_numpy(dtype=float)

        if harmonic_energies.size == 0:
            return np.nan

        energy_value = float(energy)
        if energy_value < harmonic_energies[0] or energy_value > harmonic_energies[-1]:
            return np.nan

        source_photon_flux = np.interp(
            x=energy_value,
            xp=harmonic_energies,
            fp=harmonic_photons,
        )

        # Calculate the flux based on the percentage
        flux = source_photon_flux * (percent / 100)
        return flux

    def _flux_permil_perbw(self, bandwidth, source_bandwidth, photon_flux):
        if bandwidth != 0:
            return photon_flux.astype(float) / bandwidth * source_bandwidth
            # return energy/1000/bandwidth*photon_flux.astype(float)
        else:
            return np.nan

    def _energy_permil_perbw(self, bw, source_bandwidth):
        if bw != 0:
            return source_bandwidth / bw
        else:
            return np.nan

    def _calculate_percentage_rays(
        self, n_rays_survived, source_n_rays, efficiency=None, photon_energy=None
    ):
        """Calculate the percentage of rays that survived.
        Args:
            n__rays_survived (int): Number of rays that survived.
            source_n_rays (int): Total number of rays from the source.
            efficiency (float, optional): Efficiency factor. Defaults to None.
        Returns:
            float: Percentage of rays that survived.
        """
        perc = n_rays_survived / source_n_rays * 100
        if efficiency is not None and photon_energy is not None:
            # Ensure the DataFrame is sorted by 'Energy[eV]' for interpolation
            efficiency = efficiency.sort_values(by="Energy[eV]")

            # Perform linear interpolation to find the efficiency at the given photon energy
            interpolated_efficiency = np.interp(
                photon_energy, efficiency["Energy[eV]"], efficiency["Efficiency"]
            )

            # Multiply the percentage by the interpolated efficiency
            perc *= interpolated_efficiency

        return perc

    def cleanup(
        self,
        dir_path: str = None,
        repeat: int = 1,
        export_pairs: list = None,
    ):
        """Reads all the results of the postprocessing process and summarize
        them in a single file for each exported object.

        This functions reads all the temporary files created by :code:`self.postprocess_RawRays()`
        saves one file for each exported element in dir_path, and deletes the temporary files.
        If more than one round of simulations was done, the values are averaged.

        Args:
            dir_path (str, optional): The path to the folder to cleanup. Defaults to None.
            repeat (int, optional): number of rounds of simulations. Defaults to 1.
            export_pairs (list, optional): list of (object_name, export_type) tuples.
        """
        export_pairs = [] if export_pairs is None else export_pairs
        unique_export_pairs = []
        seen = set()
        for export_pair in export_pairs:
            if export_pair in seen:
                continue
            seen.add(export_pair)
            unique_export_pairs.append(export_pair)

        expected_simulations = len(
            {
                self._extract_sim_index(path)
                for path in self._list_files(
                    os.path.join(dir_path, "round_0"),
                    contain_str=".rml",
                )
                if self._extract_sim_index(path) is not None
            }
        )
        # Issue J: scan each round directory once upfront instead of P×R times
        round_entries: dict[int, dict[str, str]] = {}
        for rnd in range(repeat):
            dir_path_round = os.path.join(dir_path, "round_" + str(rnd))
            try:
                round_entries[rnd] = {e.name: e.path for e in os.scandir(dir_path_round)}
            except FileNotFoundError:
                round_entries[rnd] = {}

        missing_pairs = []
        for object_name, export_type in unique_export_pairs:
            analyzed_rays = None
            suffix = object_name + "_analyzed_rays_" + export_type + self.format_saved_files
            for round in range(repeat):
                entries = round_entries[round]
                files = natsorted(
                    [path for name, path in entries.items() if suffix in name],
                    alg=ns.IGNORECASE,
                )
                # Issue I: collect frames per round, then concat once (avoids O(N²) copies)
                round_frames = []
                for f in files:
                    sim_index = self._extract_sim_index(f)
                    if sim_index is None or sim_index >= expected_simulations:
                        continue
                    tmp = pd.read_csv(f)
                    tmp["_sim_index"] = sim_index
                    tmp.set_index("_sim_index", inplace=True)
                    round_frames.append(tmp)
                    os.remove(f)

                if not round_frames:
                    continue

                round_df = pd.concat(round_frames, axis=0)

                if round == 0:
                    analyzed_rays = round_df
                else:
                    if analyzed_rays is None:
                        analyzed_rays = round_df
                    else:
                        common_idx = analyzed_rays.index.intersection(round_df.index)
                        new_idx = round_df.index.difference(analyzed_rays.index)
                        numeric_cols = analyzed_rays.select_dtypes(include="number").columns
                        if len(common_idx):
                            analyzed_rays.loc[common_idx, numeric_cols] += round_df.loc[
                                common_idx, numeric_cols
                            ].to_numpy()
                        if len(new_idx):
                            analyzed_rays = pd.concat(
                                [analyzed_rays, round_df.loc[new_idx]], axis=0
                            )

            if analyzed_rays is None:
                missing_pairs.append((object_name, export_type))
                continue

            # Issue H: divide numeric columns by repeat — vectorised, no row-wise apply
            numeric_cols = analyzed_rays.select_dtypes(include="number").columns
            analyzed_rays[numeric_cols] /= repeat

            analyzed_rays = analyzed_rays.sort_index().reset_index(drop=True)
            fn = os.path.join(dir_path, object_name + "_" + export_type + ".csv")
            analyzed_rays.to_csv(f"{fn}")

        if missing_pairs:
            missing_text = "\n".join(f"- {obj}_{exp}" for obj, exp in missing_pairs)
            raise FileNotFoundError(
                "Missing analyzed ray export file(s) for configured sim.exports:\n"
                f"{missing_text}"
            )


class PostProcessAnalyzed:
    """class to analyze the data exported by RAY-UI"""

    def __init__(self) -> None:
        pass

    def retrieve_flux_beamline(self, folder_name, source, oe, nsimulations, rounds=1, current=0.3):
        """Extract the flux from ScalarBeamProperties and from ScalarElementProperties.

        This function takes as arguments the name of the
        simulation folder, the exported objet in RAY-UI and there
        number of simulations and returns the flux at the optical element in
        percentage and in number of photons, and the flux produced
        by the dipole.
        It requires ScalarBeamProperties to be exported for the desired optical element,
        if the source is a dipole it requires ScalarElementProperties to be exported for the Dipole

        Args:
            folder_name (str): the path to the folder where the simulations are
            source (str): the source name
            oe (str): the optical element name
            nsimulations (int): the number of simulations
            rounds (int): the number of rounds of simulations
            current (float, optional): the ring current in Ampere. Defaults to 0.3.

        Returns:
            if the source is a Dipole:
                photon_flux (np.array) : the photon flux at the optical element
                flux_percent (np.array) : the photon flux in percentage relative to the source
                source_Photon_flux (np.array) : the photon flux of the source
            else:
                flux_percent (np.array) : the photon flux in percentage relative to the source
        """
        scale_factor = current / 0.1
        flux_percent = np.zeros(nsimulations)
        if source == "Dipole":
            flux = np.zeros(nsimulations)
            flux_dipole = np.zeros(nsimulations)
        for n in range(nsimulations):
            try:
                for r in range(rounds):
                    temp = np.loadtxt(
                        folder_name
                        + "/round_"
                        + str(r)
                        + "/"
                        + str(n)
                        + "_"
                        + oe
                        + "-ScalarBeamProperties.csv",
                        skiprows=2,
                    )
                    flux_percent[n] += temp[25] / rounds
                    if source == "Dipole":
                        dipole_abs_flux = np.loadtxt(
                            folder_name
                            + "/round_"
                            + str(r)
                            + "/"
                            + str(n)
                            + "_Dipole-ScalarElementProperties.csv",
                            skiprows=2,
                        )
                        flux[n] += (dipole_abs_flux[12] * temp[25] / 100) / rounds
                        flux_dipole[n] += dipole_abs_flux[12] / rounds

            except OSError:
                print("######################")
                print(
                    n,
                    "NOT FOUND:\n"
                    + folder_name
                    + "/round_"
                    + str(r)
                    + "/"
                    + str(n)
                    + "_"
                    + oe
                    + "-ScalarBeamProperties.csv",
                )
                continue
        flux_percent = np.array(flux_percent)
        if source == "Dipole":
            flux = np.array(flux)
            flux_dipole = np.array(flux_dipole)
            return flux * scale_factor, flux_percent, flux_dipole * scale_factor
        return flux_percent * scale_factor

    def retrieve_bw_and_focusSize(self, folder_name: str, oe: str, nsimulations: int, rounds: int):
        """Extract the bandwidth and focus size from ScalarBeamProperties of an object.

        Args:
            folder_name (str): the path to the folder where the simulations are
            oe (str): the optical element name
            nsimulations (int): the number of simulations
            rounds (int): the number of rounds of simulations

        Returns:
            bw np.array: the bandwidth
            foc_x np.array: the horizontal focus
            foc_y np.array: the vertical focus
        """
        bw_ind = 10
        fx_ind = 4
        fy_ind = 7
        bw = np.zeros(nsimulations)
        foc_x = np.zeros(nsimulations)
        foc_y = np.zeros(nsimulations)
        n0 = 0
        for j in range(rounds):
            for n in range(nsimulations):
                try:
                    temp = np.loadtxt(
                        folder_name
                        + "/round_"
                        + str(j)
                        + "/"
                        + str(n)
                        + "_"
                        + oe
                        + "-ScalarBeamProperties.csv",
                        skiprows=2,
                    )
                    bw[n] += (temp[bw_ind]) / rounds
                    foc_x[n] += (temp[fx_ind]) / rounds
                    foc_y[n] += (temp[fy_ind]) / rounds
                    if n0 == (nsimulations - 1):
                        n0 = 0
                    else:
                        n0 += 1

                except OSError:
                    print("######################")
                    print(
                        "NOT FOUND:\n"
                        + folder_name
                        + "/round_"
                        + str(j)
                        + "/"
                        + str(n)
                        + "_"
                        + oe
                        + "-ScalarBeamProperties.csv"
                    )
                    bw[n] += 0
                    foc_x[n] += 0
                    foc_y[n] += 0
        return bw, foc_x, foc_y

    def moving_average(self, x, w):
        """Computes the morivng average with window w on the array x

        Args:
            x (array): the array to average
            w (int): the window for the moving average

        Returns:
            np.array: the x array once the moving average was applied
        """
        if w == 0:
            return x
        return np.convolve(x, np.ones(w), "valid") / w


def remove_file(file_path):
    p = Path(file_path)
    try:
        p.unlink()
    except Exception as e:
        print(f"Failed to remove {file_path}: {e}")
