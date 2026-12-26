import os
import secrets
import shutil
import tempfile
import threading
import xml.etree.ElementTree as ET
from copy import deepcopy

import numpy as np
import pandas as pd


def _require_rayx(*, native=False):
    """Check the imported extension, since local builds share a base version."""
    try:
        import rayx
    except ImportError as exc:
        raise ImportError(
            "Cannot import RAYX. Install the matching rayx extension in this environment."
        ) from exc

    if native and not callable(getattr(rayx, "resolve_rml", None)):
        info = rayx.get_info() if callable(getattr(rayx, "get_info", None)) else {}
        version = info.get("version", getattr(rayx, "__version__", "unknown"))
        location = info.get("cpp_module", getattr(rayx, "__file__", "unknown"))
        priority = info.get("material_priority", "unknown")
        raise RuntimeError(
            f"Native geometry requires callable rayx.resolve_rml(). Loaded RAYX {version} "
            f"({priority} priority) from {location}. Check PYTHONPATH and select a native "
            "build with the intended material priority. RayPyNG will not start Ray-UI."
        )
    return rayx


# RAY-UI uses 100 mA as the implicit ring current for dipole flux calculations
# when no ringCurrents field is present in the RML.
_RAYUI_DEFAULT_CURRENT_A = 0.1


_worker_geometry = threading.local()


def _energy_scan_key(path, rayx):
    """Cache one energy-only template per worker, never its results or RNG."""
    if not getattr(rayx, "passive_monitors", False) or not hasattr(
        getattr(rayx, "Beamline", None), "set_photon_energy"
    ):
        return None
    root = ET.parse(path).getroot()
    source = root.find("./beamline/object")
    if source is None or source.get("type") not in {"Simple Undulator", "Dipole"}:
        return None
    energy = source.find("param[@id='photonEnergy']")
    if energy is None or root.find(".//group") is not None:
        return None
    if any(p.get("id", "").endswith("File") and p.text for p in root.iter("param")):
        return None
    energy.text = ""
    return os.getpid(), rayx.core, path.parent.resolve(), ET.tostring(root)


def _resolve_rayx_rml(rml_path):
    """Replace a generated simulation point only after successful native resolution."""
    from pathlib import Path
    from tempfile import TemporaryDirectory

    rayx = _require_rayx(native=True)
    path = Path(rml_path)
    key = _energy_scan_key(path, rayx)
    resolved = rayx.resolve_rml(str(path))
    with TemporaryDirectory(dir=path.parent) as folder:
        result = Path(folder) / path.name
        result.write_text(resolved, encoding="utf-8")
        result.replace(path)
    return key


def _patch_source_params(rml_path, preserve_flux=False):
    """Patch per-simulation RML source parameters that rayx mis-handles.

    Two fixes applied to the first source element found:

    1. photonFlux — rayx keeps the original RML value regardless of photonEnergy.
       We recompute it from the Dipole/Schwinger formula (100 mA default current),
       mirroring what RAY-UI writes back after each trace.

    2. energySpread — rayx ignores energySpreadUnit and treats the field as an
       absolute eV value.  When the unit is "%", we convert the percentage to an
       absolute eV spread so rayx generates the correct energy bandwidth.
       The energySpreadUnit comment records the new unit for downstream analysis.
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


def _flatten_rayx_import_chapters(path):
    """Expose RML 2.0 resolved parameters to the direct-child Rayx reader."""
    from .rml import PARAMETER_CHAPTERS, SOURCE_CHAPTER

    tree = ET.parse(path)
    count = tree.find("./tracing/param[@id='numberRays']")
    changed = False
    for obj in tree.findall(".//beamline//object"):
        source = obj.find(SOURCE_CHAPTER) is not None
        for chapter_name in PARAMETER_CHAPTERS:
            chapter = obj.find(chapter_name)
            if chapter is None:
                continue
            for param in chapter.findall("param"):
                obj.append(param)
            obj.remove(chapter)
            changed = True
        local = obj.find("param[@id='numberRays']")
        if count is not None and (source or local is not None):
            if local is not None:
                obj.remove(local)
            obj.append(deepcopy(count))
            changed = True
    if changed:
        tree.write(path, encoding="utf-8")


def _separate_crystal_monitors(rml_path, *, passive=False):
    """Split coincident bundle planes into diagnostic prefixes of the trace."""
    tree = ET.parse(rml_path)
    beamline = tree.find(".//beamline")
    if beamline is None:
        return {}
    elements = list(beamline)
    monitors = {}
    changed = False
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
        changed = True
        if passive:
            bundle.set("rayxPassiveMonitor", "1")
            continue
        remaining = list(beamline)
        following = remaining[remaining.index(bundle) + 1 :]
        for el in following:
            beamline.remove(el)
        monitors[bundle.get("name")] = ET.tostring(tree.getroot(), encoding="utf-8")
        beamline.remove(bundle)
        beamline.extend(following)
    if changed:
        tree.write(rml_path, encoding="utf-8", xml_declaration=True)
    return monitors


class RayXAPI:
    """Thin wrapper around rayx that mirrors the RayUIAPI load/trace/export interface."""

    def __init__(self, seed=None, prepared=False, threads=None):
        self.threads = threads
        self.prepared = prepared
        self.seed = seed
        self._beamline = None
        self._rays_df = None
        self._xy_elements = set()
        self._monitor_prefixes = {}
        self._monitor_exports = {}
        self._trace_seed = seed
        self._normalization = None
        self.scan_key = None

    def load(self, rml_path):
        rayx = _require_rayx()
        # Keep the canonical RML and analysis metadata in their original units.
        # A sibling file preserves relative references to source/material data.
        self._rml_directory = os.path.dirname(os.path.abspath(rml_path))
        with tempfile.NamedTemporaryFile(dir=self._rml_directory, suffix=".rml") as patched:
            shutil.copyfile(rml_path, patched.name)
            _patch_source_params(patched.name, preserve_flux=self.prepared)
            _flatten_rayx_import_chapters(patched.name)
            self._monitor_prefixes = _separate_crystal_monitors(
                patched.name, passive=getattr(rayx, "passive_monitors", False)
            )
            if self.scan_key is None:
                beamline = rayx.import_beamline(patched.name)
            else:
                root = ET.parse(patched.name)
                src = root.find("./beamline/object")
                monitors = tuple(
                    obj.get("name") for obj in root.findall(".//object[@rayxPassiveMonitor]")
                )
                key = self.scan_key, monitors
                cached = getattr(_worker_geometry, "entry", None)
                _worker_geometry.entry = None
                if cached is not None and cached[0] == key:
                    beamline = cached[1]
                    beamline.set_photon_energy(float(src.findtext("param[@id='photonEnergy']")))
                    # These fields have already been converted to engine units.
                    for name in ("energySpread", "photonFlux"):
                        value = src.findtext(f"param[@id='{name}']")
                        if value:
                            beamline.set_parameter(src.get("name"), name, float(value))
                    beamline.update_geometry()
                else:
                    beamline = rayx.import_beamline(patched.name)
                _worker_geometry.entry = (key, beamline)
            self._set_beamline(beamline, rayx)
        self._rays_df = None
        self._monitor_exports.clear()

    def _set_beamline(self, beamline, rayx):
        self._beamline = beamline
        self._xy_elements = {
            element.name
            for element in self._beamline.elements
            if element.designPlane == rayx.DesignPlane.XY
        }

    def trace(self, record_objects=None):
        """Trace all optics, optionally storing only requested outgoing records."""
        rayx = _require_rayx()
        self._rays_df = None
        self._normalization = None
        options = {}
        if record_objects is not None and getattr(rayx, "selective_recording", False):
            names = [s.name for s in self._beamline.sources]
            names.extend(n for n in record_objects if n not in self._monitor_prefixes)
            options["record_objects"] = list(dict.fromkeys(names))
            options["record_attributes"] = [
                "path_id",
                "path_event_id",
                "event_type",
                "object_id",
                "energy",
                "position",
                "direction",
                "electric_field",
            ]
        self._monitor_exports.clear()
        self._trace_seed = self.seed
        if self._monitor_prefixes and self._trace_seed is None:
            self._trace_seed = secrets.randbits(32)
        rays = self._beamline.trace(
            sequential=True,
            seed=self._trace_seed,
            device_type=rayx.DeviceType.Cpu,
            **options,
            **({"threads": self.threads} if self.threads is not None else {}),
        )
        self._rays_df = rayx.rays_to_df(rays)

    def _monitor_outgoing(self, element_name):
        if self._rays_df is None:
            raise RuntimeError("Run the Rayx trace before exporting its monitor")
        if element_name not in self._monitor_exports:
            rayx = _require_rayx()
            monitor = RayXAPI(seed=self._trace_seed, prepared=self.prepared, threads=self.threads)
            with tempfile.NamedTemporaryFile(dir=self._rml_directory, suffix=".rml") as rml:
                rml.write(self._monitor_prefixes[element_name])
                rml.flush()
                monitor._set_beamline(rayx.import_beamline(rml.name), rayx)
            monitor.trace(record_objects=[element_name])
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
        if df["path_id"].duplicated().any():
            df = df.sort_values("path_event_id").drop_duplicates("path_id", keep="last")
        df = df[df["event_type"] == valid]

        # Compute per-ray |E|² intensity weight, normalised so that summing the
        # weights gives a number on the same scale as source_n_rays.  This lets
        # PostProcess use the existing NumberRaysSurvived / source_n_rays formula
        # while correctly accounting for rayx's complex electric-field amplitudes
        # (mirror Fresnel losses, partial grating diffraction, etc.).
        if self._normalization is None:
            src = self._rays_df[
                (self._rays_df["object_id"] == 0) & (self._rays_df["event_type"] == 1)
            ]
            if src["path_id"].duplicated().any():
                src = src.loc[src.groupby("path_id")["path_event_id"].idxmax()]
            source_e2 = (
                np.abs(src["electric_field_x"]) ** 2
                + np.abs(src["electric_field_y"]) ** 2
                + np.abs(src["electric_field_z"]) ** 2
            ).sum()
            self._normalization = len(src) / source_e2 if source_e2 > 0 else 0.0
        ray_e2 = (
            np.abs(df["electric_field_x"]) ** 2
            + np.abs(df["electric_field_y"]) ** 2
            + np.abs(df["electric_field_z"]) ** 2
        )
        weights = ray_e2 * self._normalization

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
