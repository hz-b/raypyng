import os
import secrets
import shutil
import tempfile
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd


def _require_rayx():
    try:
        import rayx

        return rayx
    except ImportError:
        raise ImportError(
            "rayx is not installed or not available on this platform. "
            "Install it with: pip install rayx[rayx]"
        ) from None


# RAY-UI uses 100 mA as the implicit ring current for dipole flux calculations
# when no ringCurrents field is present in the RML.
_RAYUI_DEFAULT_CURRENT_A = 0.1


def _rayui_update_rml(rml_path, ray_path=None, hide=False):
    """Pre-update an RML file by running a 1-ray RAY-UI trace and saving.

    RAY-UI resolves element positions, grating/mirror angles, and photon flux
    when it opens an RML.  Running a minimal trace and saving writes all those
    computed values back to disk so that rayx can use the fully-configured RML.
    The source's numberRays is temporarily forced to 1 to keep the trace fast,
    then restored to its original value after the save.
    """
    from .crystal import resolve_straight_crystal_pair
    from .rml import RMLFile
    from .runner import RayUIAPI, RayUIRunner

    # Temporarily force numberRays=1 so the pre-update trace is near-instant
    rml = RMLFile(rml_path)
    reference = rml
    prepared = False
    original_nrays = None
    for oe in rml.beamline.objects():
        if hasattr(oe, "numberRays"):
            try:
                original_nrays = int(float(oe.numberRays.cdata))
                oe.numberRays.cdata = "1"
            except (AttributeError, ValueError):
                pass
            break
    rml.write(rml_path)

    runner = None
    try:
        runner = RayUIRunner(ray_path=ray_path, hide=hide)
        runner.run()
        api = RayUIAPI(runner)
        api.load(rml_path)
        api.trace(analyze=False)
        prepared = api.save(rml_path) is not False
    finally:
        try:
            if runner is not None:
                runner.kill()
        finally:
            # Restore the requested ray count even when preparation fails. A
            # retry must never silently become a one-ray simulation.
            if original_nrays is not None or prepared:
                rml = RMLFile(rml_path)
                for oe in rml.beamline.objects():
                    if original_nrays is not None and hasattr(oe, "numberRays"):
                        oe.numberRays.cdata = str(original_nrays)
                        break
                if prepared:
                    resolve_straight_crystal_pair(rml, reference)
                rml.write(rml_path)


def _patch_source_params(rml_path, preserve_flux=False):
    """Patch per-simulation RML source parameters that rayx mis-handles.

    Two fixes applied to the first source element found:

    1. photonFlux — rayx keeps the original RML value regardless of photonEnergy.
       We recompute it from the Dipole/Schwinger formula (100 mA default current),
       mirroring what RAY-UI writes back after each trace.

    2. energySpread — rayx ignores energySpreadUnit and treats the field as an
       absolute eV value.  When the unit is "%", we convert the percentage to an
       absolute eV spread so rayx generates the correct energy bandwidth.
       energySpreadUnit comment is changed to "eV" so that postprocessing's
       extract_bw_from_source returns NaN (rather than a nonsense value) for the
       secondary FluxPerMilPerBw* metrics; the primary Bandwidth column is always
       computed from the actual ray EN FWHM and is unaffected.
    """
    from raypyng.dipole_flux import Dipole as DipoleFlux
    from raypyng.rml import RMLFile

    rml = RMLFile(rml_path)
    modified = False

    for oe in rml.beamline.objects():
        if not hasattr(oe, "photonEnergy"):
            continue
        try:
            photon_energy_eV = float(oe.photonEnergy.cdata)
        except (AttributeError, ValueError):
            break

        # Fix 1: photonFlux for Dipole sources
        if not preserve_flux and hasattr(oe, "bendingRadius"):
            try:
                E_GeV = float(oe.electronEnergy.cdata)
                R_m = float(oe.bendingRadius.cdata)
                hdiv_mrad = float(oe.horDiv.cdata)
                d = DipoleFlux(
                    bending_radius_m=R_m, beam_energy_GeV=E_GeV, current_A=_RAYUI_DEFAULT_CURRENT_A
                )
                flux = float(
                    d.calculate_spectrum(np.array([photon_energy_eV]), hdiv=np.array([hdiv_mrad]))[
                        0, 0
                    ]
                )
                oe.photonFlux.cdata = f"{flux:.6g}"
                modified = True
            except (AttributeError, ValueError):
                pass

        # Fix 2: energySpread percentage → absolute eV
        try:
            if oe.energySpreadUnit.comment == "%":
                spread_pct = float(oe.energySpread.cdata)
                spread_abs = photon_energy_eV * spread_pct / 100.0
                oe.energySpread.cdata = f"{spread_abs:.6g}"
                oe.energySpreadUnit.cdata = "0"
                oe.energySpreadUnit._attributes["comment"] = "eV"
                modified = True
        except (AttributeError, ValueError):
            pass

        break  # only patch the first (source) element

    if modified:
        rml.write(rml_path)


def _separate_crystal_monitors(rml_path):
    """Split coincident bundle planes into diagnostic prefixes of the trace."""
    tree = ET.parse(rml_path)
    beamline = tree.find(".//beamline")
    if beamline is None:
        return {}
    elements = list(beamline)
    monitors = {}
    for bundle, crystal in zip(elements, elements[1:], strict=False):
        if bundle.get("type") != "ImagePlaneBundle" or crystal.get("type") != "Crystal":
            continue
        bundle_center, crystal_center = [
            [float(el.findtext(f"param[@id='worldPosition']/{axis}", "nan")) for axis in "xyz"]
            for el in (bundle, crystal)
        ]
        if not np.allclose(bundle_center, crystal_center, atol=0.01, rtol=0):
            continue

        # A bundle at the crystal center may be downstream of the tilted
        # crystal for part of the footprint. Its sample must not advance
        # the physical path to the monitor before testing that collision.
        remaining = list(beamline)
        following = remaining[remaining.index(bundle) + 1 :]
        for el in following:
            beamline.remove(el)
        monitors[bundle.get("name")] = ET.tostring(tree.getroot(), encoding="utf-8")
        beamline.remove(bundle)
        beamline.extend(following)
    if monitors:
        tree.write(rml_path, encoding="utf-8", xml_declaration=True)
    return monitors


class RayXAPI:
    """Thin wrapper around rayx that mirrors the RayUIAPI load/trace/export interface."""

    def __init__(self, seed=None, prepared=False):
        self.prepared = prepared
        self.seed = seed
        self._beamline = None
        self._rays_df = None
        self._xy_elements = set()
        self._monitor_prefixes = {}
        self._monitor_exports = {}
        self._trace_seed = seed

    def load(self, rml_path):
        rayx = _require_rayx()
        # Keep the canonical RML and analysis metadata in their original units.
        # A sibling file preserves relative references to source/material data.
        self._rml_directory = os.path.dirname(os.path.abspath(rml_path))
        with tempfile.NamedTemporaryFile(dir=self._rml_directory, suffix=".rml") as patched:
            shutil.copyfile(rml_path, patched.name)
            _patch_source_params(patched.name, preserve_flux=self.prepared)
            self._monitor_prefixes = _separate_crystal_monitors(patched.name)
            self._set_beamline(rayx.import_beamline(patched.name), rayx)
        self._rays_df = None
        self._monitor_exports.clear()

    def _set_beamline(self, beamline, rayx):
        self._beamline = beamline
        self._xy_elements = {
            element.name
            for element in self._beamline.elements
            if element.designPlane == rayx.DesignPlane.XY
        }

    def trace(self):
        rayx = _require_rayx()
        self._monitor_exports.clear()
        self._trace_seed = self.seed
        if self._monitor_prefixes and self._trace_seed is None:
            self._trace_seed = secrets.randbits(32)
        rays = self._beamline.trace(
            sequential=True, seed=self._trace_seed, device_type=rayx.DeviceType.Cpu
        )
        self._rays_df = rayx.rays_to_df(rays)

    def _monitor_outgoing(self, element_name):
        if self._rays_df is None:
            raise RuntimeError("Run the Rayx trace before exporting its monitor")
        if element_name not in self._monitor_exports:
            rayx = _require_rayx()
            monitor = RayXAPI(seed=self._trace_seed, prepared=self.prepared)
            with tempfile.NamedTemporaryFile(dir=self._rml_directory, suffix=".rml") as rml:
                rml.write(self._monitor_prefixes[element_name])
                rml.flush()
                monitor._set_beamline(rayx.import_beamline(rml.name), rayx)
            monitor.trace()
            self._monitor_exports[element_name] = monitor.outgoing(element_name)
        return self._monitor_exports[element_name].copy()

    def outgoing(self, element_name, export_type="RawRaysOutgoing"):
        """Return outgoing rays with RayPyNG field names and intensity weights."""
        if export_type != "RawRaysOutgoing":
            raise NotImplementedError(
                f"RAYX engine only supports RawRaysOutgoing; '{export_type}' is not implemented."
            )

        if element_name in self._monitor_prefixes:
            return self._monitor_outgoing(element_name)

        name_to_idx = {s.name: i for i, s in enumerate(self._beamline.sources)}
        name_to_idx.update(
            {
                el.name: len(self._beamline.sources) + j
                for j, el in enumerate(self._beamline.elements)
            }
        )
        if element_name not in name_to_idx:
            raise ValueError(
                f"Element '{element_name}' not found in beamline. "
                f"Available: {list(name_to_idx)}"
            )

        idx = name_to_idx[element_name]

        # Sequential tracing records one ordered optical path. Only emitted and
        # successfully propagated events represent outgoing rays.
        valid = 1 if idx < len(self._beamline.sources) else 2
        df = self._rays_df[self._rays_df["object_id"] == idx]
        df = df.sort_values("path_event_id").drop_duplicates("path_id", keep="last")
        df = df[df["event_type"] == valid]

        # Compute per-ray |E|² intensity weight, normalised so that summing the
        # weights gives a number on the same scale as source_n_rays.  This lets
        # PostProcess use the existing NumberRaysSurvived / source_n_rays formula
        # while correctly accounting for rayx's complex electric-field amplitudes
        # (mirror Fresnel losses, partial grating diffraction, etc.).
        src = self._rays_df[(self._rays_df["object_id"] == 0) & (self._rays_df["event_type"] == 1)]
        src = src.loc[src.groupby("path_id")["path_event_id"].idxmax()]
        source_e2 = (
            np.abs(src["electric_field_x"]) ** 2
            + np.abs(src["electric_field_y"]) ** 2
            + np.abs(src["electric_field_z"]) ** 2
        ).sum()
        source_n = float(len(src))
        ray_e2 = (
            np.abs(df["electric_field_x"]) ** 2
            + np.abs(df["electric_field_y"]) ** 2
            + np.abs(df["electric_field_z"]) ** 2
        )
        weights = ray_e2 * (source_n / source_e2 if source_e2 > 0 else 0.0)

        # RayX compiles XY design planes into its internal XZ surface plane.
        # Undo the engine's self-inverse Y/Z permutation for both vectors.
        # XZ mirrors/gratings and emitted source rays already use design axes.
        vertical, longitudinal = ("z", "y") if element_name in self._xy_elements else ("y", "z")
        out = pd.DataFrame(
            {
                # RN identifies a path within this trace, independent of row
                # order and whether it reaches any subsequent element.
                f"{element_name}_RN": df["path_id"].values,
                f"{element_name}_PathEventID": df["path_event_id"].values,
                f"{element_name}_EventType": df["event_type"].values,
                f"{element_name}_OX": df["position_x"].values,
                f"{element_name}_OY": df[f"position_{vertical}"].values,
                f"{element_name}_EN": df["energy"].values,
                f"{element_name}_DX": df["direction_x"].values,
                f"{element_name}_DY": df[f"direction_{vertical}"].values,
                f"{element_name}_DZ": df[f"direction_{longitudinal}"].values,
                f"{element_name}_W": weights.values,
            }
        )

        return out

    def export(self, element_name, export_type, export_path, data_prefix, timeout=None):
        out = self.outgoing(element_name, export_type)
        filename = os.path.join(export_path, f"{data_prefix}{element_name}-{export_type}.csv")
        with open(filename, "w") as f:
            f.write("# rayx export\n")
            f.write("\t".join(out.columns) + "\n")
        out.to_csv(filename, sep="\t", index=False, header=False, mode="a")
