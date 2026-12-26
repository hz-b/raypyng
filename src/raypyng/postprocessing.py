import csv
import io
import json
import os
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from natsort import natsorted, ns

from .diodes import AXUVDiode, GaASPDiode
from .rml import RMLFile

_POINT_SUMMARY_SUFFIX = "_analyzed_point.json"


def _write_summary_json(path, data):
    staged = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    staged_path = Path(staged.name)
    try:
        with staged:
            json.dump(data, staged, separators=(",", ":"), ensure_ascii=False)
        os.replace(staged_path, path)
    finally:
        staged_path.unlink(missing_ok=True)


def _read_rayui_export(path):
    """Read tabular exports with either a legacy header or a header and units row."""
    with open(path, encoding="utf-8-sig", newline="") as stream:
        stream.readline()  # sep= hint
        stream.readline()
        first_row = stream.readline().rstrip("\r\n").split("\t")
        units = {"#", "mm", "eV", "°", "ph/s", "%", "rad"}
        has_units = any(field.strip() in units for field in first_row)
        stream.seek(0)
        data = pd.read_csv(stream, sep="\t", skiprows=[0, 2] if has_units else [0])
    data.columns = [col.lstrip("#").strip() for col in data.columns]
    return data.loc[:, ~data.columns.str.startswith("Unnamed")]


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

        self.columns.extend(["RawRayCount", "EquivalentRaysSurvived"])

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

    def __init__(self, *, engine="ray-ui") -> None:
        self.engine = engine

        self.format_saved_files = ".dat"
        self.axuv_diode = AXUVDiode()
        self.gaasp_diode = GaASPDiode()

    def _reuse_lookup_tables(self, undulator_table, efficiency):
        self._shared_undulator = undulator_table
        self._shared_efficiency = efficiency
        self._harmonics = {}
        self._efficiency_curve = None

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

    def _extract_rayx_fwhm(self, rays: np.ndarray, weights: np.ndarray | None = None):
        """Calculate the histogram FWHM of ray samples, optionally weighted by intensity."""
        if weights is not None:
            return self._extract_weighted_fwhm(rays, weights)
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

    def _extract_weighted_fwhm(self, rays, weights):
        """Measure the FWHM of the intensity spectrum."""
        weights = np.asarray(weights, dtype=float)
        if weights.shape != rays.shape or not np.isfinite(weights).all() or (weights < 0).any():
            raise ValueError("Spectral weights must be finite, nonnegative, and match the rays")
        positive = weights > 0
        if not positive.any():
            return np.nan
        energies = np.asarray(rays)[positive]
        weights = weights[positive]
        if np.all(weights == weights[0]):
            return self._extract_rayx_fwhm(energies)

        weights /= weights.max()
        total = weights.sum()
        effective = total**2 / (weights @ weights)
        mean = np.average(energies, weights=weights)
        sigma = np.sqrt(np.average((energies - mean) ** 2, weights=weights))
        if effective < 100:
            return 2 * np.sqrt(2 * np.log(2)) * sigma

        # Smooth counting noise before locating the outer half-height crossings.
        # Silverman's rule uses the IQR to limit the influence of weak tails.
        order = np.argsort(energies)
        cdf = np.cumsum(weights[order]) / total
        lo, q1, q3, hi = np.interp([0.001, 0.25, 0.75, 0.999], cdf, energies[order])
        # For separated peaks the global spread includes the gap. Limit it
        # using the shortest quartile span (0.637 sigma for a Gaussian).
        quantiles = np.interp(np.linspace(0.01, 0.99, 99), cdf, energies[order])
        span = np.min(quantiles[25:] - quantiles[:-25])
        scale = min(sigma, (q3 - q1) / 1.349)
        if span > 0:
            scale = min(scale, span / 0.637)
        if hi <= lo or scale <= 0:
            return 0.0
        bandwidth = 0.9 * scale * effective ** (-0.2)
        bins = int(np.clip(np.ceil(5 * (hi - lo) / bandwidth), 64, 4096))
        counts, _ = np.histogram(energies - lo, bins=bins, range=(0, hi - lo), weights=weights)
        step = (hi - lo) / bins
        radius = int(np.ceil(4 * bandwidth / step))
        kernel = np.exp(-0.5 * (np.arange(-radius, radius + 1) * step / bandwidth) ** 2)
        profile = np.convolve(np.pad(counts, radius), kernel, mode="same")
        half = profile.max() / 2
        first, last = np.flatnonzero(profile >= half)[[0, -1]]
        left = (half - profile[first - 1]) / (profile[first] - profile[first - 1])
        right = (half - profile[last + 1]) / (profile[last] - profile[last + 1])
        return float((last - first + 2 - left - right) * step)

    def _extract_fwhm(self, rays, weights=None):
        """Width between the outer half-height crossings on Ray-UI's fixed grid."""
        rays = np.asarray(rays, dtype=float)
        if rays.size == 0:
            return np.nan
        span = np.ptp(rays)
        if span == 0:
            return 0.0

        bins = 101
        step = span / bins
        indices = np.minimum(((rays - rays.min()) / step).astype(int), bins - 1)
        # Accumulate intensity density in the same units as the native histogram.
        # This also preserves its strict half-height comparison for tied bins.
        contributions = (
            np.full(rays.size, 1 / step) if weights is None else np.asarray(weights) / step
        )
        density = np.bincount(indices, weights=contributions, minlength=bins)
        peak = density.max()
        if peak == 0:
            return np.nan
        # The native peak search records maxima followed by a descending bin.
        # If the only maximum is at the right boundary it retains the first bin.
        if density[-1] == peak and not np.any((density[:-1] == peak) & (np.diff(density) < 0)):
            peak = density[0]
        half = peak / 2
        above = np.flatnonzero(density > half)
        first, last = above[[0, -1]]
        # Native crossing indices use zero as the unassigned left bracket.
        if first == 1 and above.size > 1:
            first = above[1]
        left = 0.0
        if first >= 2:
            low, high = density[first - 1 : first + 1]
            left = first - 1 + ((half - low) / (high - low) if high != low else 0)
        right = float(bins)
        if last < bins - 1:
            high, low = density[last : last + 2]
            right = last + (high - half) / (high - low)
        return (right - left) * step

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
        s = RMLFile(rml_filename)
        source = s.sources()[0]
        nrays = float(s.number_rays().cdata)
        try:
            flux = float(source.photonFlux.cdata)
        except (ValueError, AttributeError):
            flux = np.nan
        energy = float(source.photonEnergy.cdata)
        if source.energySpreadType.comment in ("whiteband", "white band"):
            bandwidth = float(source.energySpread.cdata)
            if hasattr(source, "energySpreadUnit"):
                if source.energySpreadUnit.comment == "%":
                    bandwidth = energy * bandwidth / 100
                elif source.energySpreadUnit.comment != "eV":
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

        return self._postprocess_ray_data(
            exported_element,
            exported_object,
            dir_path,
            sim_number,
            rml_filename,
            suffix=suffix,
            remove_rawrays=remove_rawrays,
            undulator_table=undulator_table,
            efficiency=efficiency,
        )

    def _postprocess_ray_data(
        self,
        exported_element,
        exported_object,
        dir_path,
        sim_number,
        rml_filename,
        *,
        suffix=None,
        remove_rawrays=False,
        undulator_table=None,
        efficiency=None,
        raw_array=None,
        source_properties=None,
        summary_rows=None,
    ):
        if suffix is None:
            suffix = ""
        else:
            if suffix[0] != "_":
                suffix = "_" + suffix
        if source_properties is None:
            source_properties = self._extract_source_properties(rml_filename)
        source_photon_flux, source_n_rays, energy, bw_source = source_properties
        # deal with the case that the source has no photon flux
        try:
            source_photon_flux = float(source_photon_flux)
        except (ValueError, TypeError):
            source_photon_flux = np.nan
        source_n_rays = float(source_n_rays)
        filename = os.path.join(
            dir_path, sim_number + exported_element + "-" + exported_object + ".csv"
        )
        ray_fields = ("EN", "OX", "OY", "DX", "DY", "DZ")
        required = {f"{exported_element}_{column}" for column in ray_fields}
        if raw_array is None:
            # Skip RAY-UI's separator hint and drop its commented units row.
            analysis_columns = required | {
                f"{exported_element}_W",
                f"{exported_element}_S0",
            }
            rays = pd.read_csv(
                filename,
                sep="\t",
                skiprows=1,
                comment="#",
                dtype=np.float64,
                float_precision="round_trip",
                usecols=lambda col: col in analysis_columns,
            )
        else:
            filename = f"RAY-UI rawdata for {exported_element}/{exported_object}"
            rays = pd.DataFrame(
                {
                    f"{exported_element}_{column}": raw_array[column]
                    for column in (*ray_fields, "W", "S0")
                    if column in raw_array.dtype.names
                }
            )
        missing = required.difference(rays.columns)
        if missing:
            raise ValueError(f"{filename} is missing required ray columns: {sorted(missing)}")
        for column in rays:
            if not np.isfinite(rays[column].to_numpy()).all():
                raise ValueError(f"{filename} contains missing or non-finite ray data in {column}")
        ray_properties = RayProperties(undulator_table=undulator_table)
        # account for the case that no rays survived
        ray_properties.df.loc[0, "PhotonEnergy"] = energy
        if rays.shape[0] == 0:  # if no rays survived
            # source photon flux
            ray_properties.df.loc[0, "SourcePhotonFlux"] = source_photon_flux
            ray_properties.df.loc[0, "NumberRaysSurvived"] = 0.0
            ray_properties.df.loc[0, "PercentageRaysSurvived"] = 0.0
        else:
            ray_properties.df.loc[0, "SourcePhotonFlux"] = source_photon_flux
            ray_properties.df.loc[0, "SourceBandwidth"] = bw_source
            ray_properties.df.loc[0, "NumberRaysSurvived"] = self._extract_intensity(rays)
            ray_properties.df.loc[0, "PercentageRaysSurvived"] = self._calculate_percentage_rays(
                ray_properties.df.loc[0, "NumberRaysSurvived"],
                source_n_rays,
                efficiency=efficiency,
                photon_energy=energy,
            )

            weights = rays.get(f"{exported_element}_W", rays.get(f"{exported_element}_S0"))
            energies = rays[f"{exported_element}_EN"]
            if self.engine == "rayx":
                bw = self._extract_rayx_fwhm(energies, weights)
            else:
                # Native energy histograms weight photon intensity by energy in keV.
                energy_weights = energies * 0.001
                if weights is not None:
                    energy_weights = energy_weights * weights
                bw = self._extract_fwhm(energies, energy_weights)
            ray_properties.df.loc[0, "Bandwidth"] = bw
            ray_properties.df.loc[0, "HorizontalFocusFWHM"] = self._extract_fwhm(
                rays[f"{exported_element}_OX"], weights
            )
            ray_properties.df.loc[0, "VerticalFocusFWHM"] = self._extract_fwhm(
                rays[f"{exported_element}_OY"], weights
            )
            dx = rays[f"{exported_element}_DX"]
            dy = rays[f"{exported_element}_DY"]
            elevation = -np.arcsin(np.clip(dy, -1, 1))
            phi = np.degrees(np.arcsin(np.clip(dx / np.cos(elevation), -1, 1)))
            psi = np.degrees(elevation)
            ray_properties.df.loc[0, "HorizontalDivergenceFWHM"] = self._extract_fwhm(phi, weights)
            ray_properties.df.loc[0, "VerticalDivergenceFWHM"] = self._extract_fwhm(psi, weights)
            # RayX retains partially attenuated paths. Use the same weights
            # as the spot histogram, including when a whole beam is dark.
            center_weights = rays.get(f"{exported_element}_W")
            for axis, coord in (("Horizontal", "OX"), ("Vertical", "OY")):
                values = rays[f"{exported_element}_{coord}"]
                ray_properties.df.loc[0, f"{axis}Center"] = (
                    np.average(values, weights=center_weights)
                    if center_weights is None or center_weights.sum() > 0
                    else np.nan
                )
            if undulator_table is None:
                photon_flux = (
                    source_photon_flux / 100 * ray_properties.df.loc[0, "PercentageRaysSurvived"]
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
                ray_properties.df.loc[0, "AXUVCurrentAmp"] = self.axuv_diode.convert_photons_to_amp(
                    energy, photon_flux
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
                        ray_properties.df.loc[0, "EnergyPerMilPerBw"] = self._energy_permil_perbw(
                            bw, bw_source
                        )
                        ray_properties.df.loc[0, "FluxPerMilPerBwPerc"] = self._flux_permil_perbw(
                            bw,
                            bw_source,
                            ray_properties.df.loc[0, "PercentageRaysSurvived"],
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

        # Preserve NumberRaysSurvived before external efficiency corrections.
        # Transmission already includes these factors, exactly once.
        ray_properties.df.loc[0, "RawRayCount"] = len(rays)
        ray_properties.df.loc[0, "EquivalentRaysSurvived"] = (
            ray_properties.df.loc[0, "PercentageRaysSurvived"] * source_n_rays / 100
        )

        if summary_rows is not None:
            # Feed the exact same CSV tokens to the repeat reducer as legacy summaries.
            reader = csv.reader(io.StringIO(ray_properties.df.to_csv(index=False)))
            summary_rows[(exported_element, exported_object)] = (
                next(reader),
                next(reader),
            )
            return

        new_filename = os.path.join(
            dir_path, sim_number + exported_element + "_analyzed_rays" + suffix + ".dat"
        )
        with tempfile.NamedTemporaryFile(dir=dir_path, delete=False) as staged:
            staged_path = Path(staged.name)
        try:
            ray_properties.save(staged_path)
            os.replace(staged_path, new_filename)
        finally:
            staged_path.unlink(missing_ok=True)
        if raw_array is None and remove_rawrays:
            remove_file(filename)
        return

    def _calculate_flux_undulator_table(self, energy, percent, undulator_table, harmonic):
        if undulator_table is getattr(self, "_shared_undulator", None):
            if harmonic not in self._harmonics:
                self._harmonics[harmonic] = self._prepare_harmonic(undulator_table, harmonic)
            harmonic_energies, harmonic_photons = self._harmonics[harmonic]
        else:
            harmonic_energies, harmonic_photons = self._prepare_harmonic(undulator_table, harmonic)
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

    @staticmethod
    def _prepare_harmonic(undulator_table, harmonic):
        energy_column = f"Energy{harmonic}[eV]"
        photons_column = f"Photons{harmonic}"
        table = undulator_table[[energy_column, photons_column]].dropna()
        if not table[energy_column].is_monotonic_increasing:
            table = table.sort_values(by=energy_column)
        return table[energy_column].to_numpy(dtype=float), table[photons_column].to_numpy(
            dtype=float
        )

    @staticmethod
    def _prepare_efficiency(efficiency):
        sorted_table = efficiency.sort_values(by="Energy[eV]")
        return (
            sorted_table["Energy[eV]"].to_numpy(),
            sorted_table["Efficiency"].to_numpy(),
        )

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
            if efficiency is getattr(self, "_shared_efficiency", None):
                if self._efficiency_curve is None:
                    self._efficiency_curve = self._prepare_efficiency(efficiency)
                energies, values = self._efficiency_curve
            else:
                energies, values = self._prepare_efficiency(efficiency)
            interpolated_efficiency = np.interp(photon_energy, energies, values)

            # Multiply the percentage by the interpolated efficiency
            perc *= interpolated_efficiency

        return perc

    def cleanup(
        self,
        dir_path: str = None,
        repeat: int = 1,
        export_pairs: list = None,
        *,
        repeat_state=None,
    ):
        """Reads all the results of the postprocessing process and summarize
        them in a single file for each exported object.

        Reads atomic point summaries or legacy per-export summaries, writes one final
        CSV for each exported element, and deletes the consumed temporary files.
        Numeric values are averaged over the rounds present for each simulation and export.
        Each output row retains its simulation number and the number of contributing repeats.

        Args:
            dir_path (str, optional): The path to the folder to cleanup. Defaults to None.
            repeat (int, optional): number of rounds of simulations. Defaults to 1.
            export_pairs (list, optional): list of (object_name, export_type) tuples.
            repeat_state: Running totals and completed round count for a matching sweep.
        """
        export_pairs = [] if export_pairs is None else export_pairs
        unique_export_pairs = []
        seen = set()
        for export_pair in export_pairs:
            if export_pair in seen:
                continue
            seen.add(export_pair)
            unique_export_pairs.append(export_pair)

        previous_rounds = repeat_state["rounds"] if repeat_state is not None else 0
        round_entries = {}
        for rnd in range(previous_rounds, repeat):
            folder = os.path.join(dir_path, f"round_{rnd}")
            try:
                with os.scandir(folder) as listing:
                    round_entries[rnd] = {entry.name: entry.path for entry in listing}
            except FileNotFoundError:
                round_entries[rnd] = {}

        looper_path = os.path.join(dir_path, "looper.csv")
        if os.path.isfile(looper_path):
            expected_ids = set(pd.read_csv(looper_path, usecols=["Simulation Number"]).iloc[:, 0])
        else:
            expected_ids = {
                self._extract_sim_index(name)
                for entries in round_entries.values()
                for name in entries
                if name.endswith(".rml")
            }

        consumed_files = set()
        missing_pairs = []
        totals = {}
        sums = {}
        counts_by_pair = {pair: Counter() for pair in unique_export_pairs}
        if previous_rounds:
            for pair in unique_export_pairs:
                sums[pair] = pd.read_csv(
                    io.StringIO(repeat_state["totals"][json.dumps(pair)]),
                    index_col="Simulation Number",
                    float_precision="round_trip",
                )
                counts_by_pair[pair].update(dict.fromkeys(sums[pair].index, previous_rounds))
        for entries in round_entries.values():
            rows_by_pair = self._read_round_summaries(
                entries, expected_ids, unique_export_pairs, consumed_files
            )
            for pair, records_by_header in rows_by_pair.items():
                frames = []
                for header, records in records_by_header.items():
                    buffer = io.StringIO()
                    writer = csv.writer(buffer)
                    writer.writerow(["_sim_index", *header])
                    writer.writerows(records)
                    buffer.seek(0)
                    frames.append(pd.read_csv(buffer, index_col="_sim_index"))
                round_df = pd.concat(frames)
                counts_by_pair[pair].update(round_df.index)
                if pair not in sums:
                    sums[pair] = round_df
                    continue
                analyzed_rays = sums[pair]
                common_idx = analyzed_rays.index.intersection(round_df.index)
                new_idx = round_df.index.difference(analyzed_rays.index)
                numeric_cols = analyzed_rays.select_dtypes(include="number").columns
                if len(common_idx):
                    analyzed_rays.loc[common_idx, numeric_cols] += round_df.loc[
                        common_idx, numeric_cols
                    ]
                if len(new_idx):
                    sums[pair] = pd.concat([analyzed_rays, round_df.loc[new_idx]])

        for pair in unique_export_pairs:
            object_name, export_type = pair
            key = json.dumps(pair)
            analyzed_rays = sums.get(pair)
            contributions = counts_by_pair[pair]
            if analyzed_rays is None:
                missing_pairs.append((object_name, export_type))
                continue

            analyzed_rays.index.name = "Simulation Number"
            if repeat_state is not None:
                if set(contributions) != expected_ids or any(
                    n != repeat for n in contributions.values()
                ):
                    raise ValueError(f"Incomplete analyzed rounds for {object_name}/{export_type}")
                totals[key] = analyzed_rays.sort_index().to_csv()
            counts = pd.Series(contributions)
            numeric_cols = analyzed_rays.select_dtypes(include="number").columns
            analyzed_rays[numeric_cols] = analyzed_rays[numeric_cols].div(counts, axis="index")
            analyzed_rays["Contributing repeats"] = counts
            analyzed_rays.index.name = "Simulation Number"
            fn = os.path.join(dir_path, object_name + "_" + export_type + ".csv")
            analyzed_rays.sort_index().to_csv(fn)

        if missing_pairs:
            missing_text = "\n".join(f"- {obj}_{exp}" for obj, exp in missing_pairs)
            raise FileNotFoundError(
                "Missing analyzed ray export file(s) for configured sim.exports:\n"
                f"{missing_text}"
            )

        if repeat_state is not None:
            state = {
                "signature": repeat_state["signature"],
                "rounds": repeat,
                "totals": totals,
            }
            target = Path(dir_path) / "raypyng_repeat_metadata.json"
            _write_summary_json(target, state)
            repeat_state.update(state)
            # If a previous run stopped after committing metadata, its temporary
            # summaries already contributed to the totals and can now be removed.
            suffixes = {
                f"{element}_analyzed_rays_{dataset}{self.format_saved_files}"
                for element, dataset in unique_export_pairs
            }
            for rnd in range(previous_rounds):
                folder = Path(dir_path) / f"round_{rnd}"
                for path in folder.glob("*_analyzed_*"):
                    prefix, _, suffix = path.name.partition("_")
                    if (
                        (suffix in suffixes or suffix == _POINT_SUMMARY_SUFFIX[1:])
                        and prefix.isdecimal()
                        and int(prefix) in expected_ids
                    ):
                        consumed_files.add(path)

        for path in consumed_files:
            Path(path).unlink(missing_ok=True)

    def _read_round_summaries(self, entries, expected_ids, pairs, consumed_files):
        rows_by_pair = {}
        expected_pairs = set(pairs)
        suffixes = {
            pair: f"_{pair[0]}_analyzed_rays_{pair[1]}{self.format_saved_files}" for pair in pairs
        }
        for index in expected_ids:
            bundle = entries.get(f"{index}{_POINT_SUMMARY_SUFFIX}")
            if bundle is not None:
                with open(bundle, encoding="utf-8") as source:
                    bundled_rows = json.load(source)
                rows = {
                    (element, dataset): (header, row)
                    for element, dataset, header, row in bundled_rows
                }
                if (
                    len(rows) != len(bundled_rows)
                    or rows.keys() != expected_pairs
                    or any(not header or len(header) != len(row) for header, row in rows.values())
                ):
                    raise ValueError(f"Invalid analyzed point summary in {bundle}")
                consumed_files.add(bundle)
            for pair, suffix in suffixes.items():
                legacy = entries.get(f"{index}{suffix}")
                if bundle is not None:
                    header, row = rows[pair]
                elif legacy is not None:
                    with open(legacy, newline="", encoding="utf-8-sig") as source:
                        reader = csv.reader(source)
                        header = tuple(next(reader, []))
                        records = [row for row in reader if row]
                    if len(records) != 1 or not header or len(records[0]) != len(header):
                        raise ValueError(
                            f"Expected one analyzed row matching the header in {legacy}"
                        )
                    row = records[0]
                else:
                    continue
                if legacy is not None:
                    consumed_files.add(legacy)
                rows_by_pair.setdefault(pair, {}).setdefault(tuple(header), []).append(
                    [index, *row]
                )
        return rows_by_pair


class _PointAnalysis:
    def __init__(self, postprocess, rml_filename, undulator_table, efficiency):
        self.postprocess = postprocess
        self.rml_filename = rml_filename
        self.source_properties = postprocess._extract_source_properties(rml_filename)
        self.undulator_table = undulator_table
        self.efficiency = efficiency
        self.rows = {}
        self.consumed_raw = []

    def analyze(self, export, corrections, remove_rawrays, raw_array=None):
        element, dataset, directory, prefix = export
        self.postprocess._postprocess_ray_data(
            *export,
            self.rml_filename,
            undulator_table=self.undulator_table,
            efficiency=corrections.get((element, dataset), self.efficiency),
            raw_array=raw_array,
            source_properties=self.source_properties,
            summary_rows=self.rows,
        )
        if raw_array is None and remove_rawrays:
            self.consumed_raw.append(Path(directory) / f"{prefix}{element}-{dataset}.csv")

    def publish(self, exports):
        expected = {(element, dataset) for element, dataset, _, _ in exports}
        if expected != self.rows.keys():
            raise ValueError(f"Incomplete analyzed results for {self.rml_filename}")
        _, _, directory, prefix = exports[0]
        path = Path(directory) / f"{prefix.rstrip('_')}{_POINT_SUMMARY_SUFFIX}"
        _write_summary_json(
            path,
            [[*pair, header, row] for pair, (header, row) in self.rows.items()],
        )
        for path in self.consumed_raw:
            remove_file(path)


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
                    directory = Path(folder_name) / f"round_{r}"
                    beam = _read_rayui_export(directory / f"{n}_{oe}-ScalarBeamProperties.csv")
                    percentage = beam.at[0, f"{oe}_outgoing_R"]
                    flux_percent[n] += percentage / rounds
                    if source == "Dipole":
                        element = _read_rayui_export(
                            directory / f"{n}_Dipole-ScalarElementProperties.csv"
                        )
                        source_flux = element.at[0, "Dipole_photonFlux"]
                        flux[n] += source_flux * percentage / 100 / rounds
                        flux_dipole[n] += source_flux / rounds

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
        if source == "Dipole":
            return flux * scale_factor, flux_percent, flux_dipole * scale_factor
        return flux_percent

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
        bw = np.zeros(nsimulations)
        foc_x = np.zeros(nsimulations)
        foc_y = np.zeros(nsimulations)
        for j in range(rounds):
            for n in range(nsimulations):
                try:
                    beam = _read_rayui_export(
                        Path(folder_name) / f"round_{j}" / f"{n}_{oe}-ScalarBeamProperties.csv"
                    )
                    bw[n] += beam.at[0, f"{oe}_energyH_width"] / rounds
                    foc_x[n] += beam.at[0, f"{oe}_intensityH_width_X"] / rounds
                    foc_y[n] += beam.at[0, f"{oe}_intensityH_width_Y"] / rounds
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
