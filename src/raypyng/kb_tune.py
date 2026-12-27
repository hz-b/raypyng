"""Fixed-path double KB nanofocusing studies using native RayX."""

import copy
import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from .pgm_tune import (
    archive_traces,
    controls,
    field,
    save,
    set_value,
    source_name,
    stats,
    value,
)

AXES = ("horizontal", "vertical")


def mirror_na(p, q, length, grazing_deg):
    """Sine of half the angle subtended by the two ends of a tangential ellipse.

    Local coordinates have the central tangent along z. Foci are
    (-p cos a, p sin a) and (q cos a, q sin a). Solve the constant path
    equation at both ends, taking the root nearest the tangent.
    """
    a = np.deg2rad(grazing_deg)
    c, s = np.cos(a), np.sin(a)
    if min(p, q) <= length / 2 or length <= 0 or not 0 < a < np.pi / 2:
        raise ValueError("Invalid mirror dimensions or grazing angle")
    angles = []
    for z in (-length / 2, length / 2):
        lo, hi = 0.0, min(p, q) * s

        def residual(y, z=z):
            # Rationalized path differences avoid subtracting long, nearly equal arms.
            return sum(
                (z * z + y * y + 2 * r * (sign * c * z - s * y))
                / (np.hypot(z + sign * r * c, y - r * s) + r)
                for sign, r in ((1, p), (-1, q))
            )

        if residual(hi) > 0:
            raise ValueError("Mirror edges exceed the ellipse")
        for _ in range(45):
            mid = (lo + hi) / 2
            if residual(mid) > 0:
                lo = mid
            else:
                hi = mid
        angles.append(np.arctan2(q * s - mid, q * c - z))
    return float(np.sin(abs(angles[1] - angles[0]) / 2))


def broaden(x, w, limit):
    """FWHM of a weighted geometric line profile convolved with a 1D sinc² PSF."""
    scale = limit / 0.88589294
    step = limit / 32
    x = x - np.average(x, weights=w)
    bound = max(4 * limit, 1.2 * np.max(abs(x)))
    step = max(step, bound / 8192)
    n = int(np.ceil(bound / step))
    hist, _ = np.histogram(x, bins=(np.arange(-n, n + 2) - 0.5) * step, weights=w)
    kernel = np.sinc(np.arange(-n, n + 1) * step / scale) ** 2
    size = 1 << (4 * n + 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(hist, size) * np.fft.rfft(kernel, size), size)[n : 3 * n + 1]
    peak = int(y.argmax())

    def edge(v):
        j = np.flatnonzero(v < v[0] * 0.5)[0]
        return j - 1 + (v[j - 1] - v[0] * 0.5) / (v[j - 1] - v[j])

    return float(step * (edge(y[peak:]) + edge(y[peak::-1])))


def aperture_flux_grid(ax, ay, w, n, factor, widths, heights):
    """Cumulative weighted flux and two-SE lower estimates for all centred openings."""
    shape = (len(widths) + 1, len(heights) + 1)
    indices = (np.searchsorted(widths, ax), np.searchsorted(heights, ay))

    def cumulative(values):
        bins = np.zeros(shape)
        np.add.at(bins, indices, values)
        return bins[:-1, :-1].cumsum(axis=0).cumsum(axis=1)

    total = cumulative(w)
    variance = np.maximum(0, cumulative(w * w) - total**2 / n) / (n * (n - 1))
    flux = total * factor / n
    return flux, np.maximum(0, flux - 2 * factor * np.sqrt(variance)), cumulative(1)


def joint_scores(samples, widths, heights, n, target):
    """Gate every width-height pair on all energies before computing its FWHM."""
    shape = (len(widths), len(heights))
    minimum = np.full(shape, np.inf)
    lower = minimum.copy()
    counts = minimum.copy()
    for data, _, factor in samples:
        ax, ay, _, _, w = data
        flux, low, count = aperture_flux_grid(ax, ay, w, n, factor, widths, heights)
        np.minimum(minimum, flux, out=minimum)
        np.minimum(lower, low, out=lower)
        np.minimum(counts, count, out=counts)
    score = np.full(shape, np.nan)
    for i, j in np.argwhere((lower >= target * 1.12) & (counts >= 25)):
        log_widths = []
        for (ax, ay, x, y, w), row, _ in samples:
            use = (ax <= widths[i]) & (ay <= heights[j])
            weights = w[use]
            for z, axis in zip((x, y), AXES, strict=True):
                log_widths.append(np.log(broaden(z[use], weights, row[axis + "_limit_nm"])))
        score[i, j] = np.exp(np.mean(log_widths))
    return minimum, lower, score


class DoubleKB:
    def __init__(self, rml, out):
        import rayx

        self.rayx = rayx
        self.name = source_name(rml)
        self.root = ET.fromstring(rml.xml()) if hasattr(rml, "xml") else ET.parse(rml).getroot()
        self.out = out
        line = self.root.find("beamline")
        if line is None or line.find(".//group") is not None:
            raise ValueError("Expected an ungrouped beamline")
        objects = line.findall("object")
        self.source = objects[0]
        self.count = self.root.find("./tracing/param[@id='numberRays']")
        if self.count is None:
            self.count = field(self.source, "numberRays")
        indices = [i for i, o in enumerate(objects) if o.get("type") == "Ellipsoid"][-4:]
        if len(indices) != 4:
            raise ValueError("Expected two existing pairs of KB ellipsoids")
        i, j, k, last = indices
        if any(o.get("type") == "Slit" for o in objects[i:]):
            raise ValueError("All four mirrors must be downstream of the exit slits")
        self.m = [objects[n] for n in indices]
        self.axes = [controls(o)[0][0] for o in self.m]
        if any(set(self.axes[n : n + 2]) != set(AXES) for n in (0, 2)):
            raise ValueError("Each KB pair must focus orthogonal axes")
        for o in self.m:
            if value(o, "figureRotation") != 1 or any(
                field(o, key).get("auto") != "T" for key in ("longHalfAxisA", "shortHalfAxisB")
            ):
                raise ValueError("Expected cylindrical KB ellipsoids with automatic half axes")
        if (
            j != i + 1
            or last != k + 1
            or last + 2 != len(objects)
            or objects[-1].get("type") != "ImagePlane"
        ):
            raise ValueError("Expected adjacent KB pairs and a final ImagePlane")
        middle = objects[j + 1 : k]
        if [o.get("type") for o in middle] != ["ImagePlane", "Aperture"]:
            raise ValueError("Expected an intermediate ImagePlane followed by an Aperture")
        self.screen, self.aperture = middle
        if value(self.aperture, "maskType") != 0 or value(self.aperture, "geometricalShape") != 0:
            raise ValueError("Expected a positive rectangular aperture")
        self.detector = objects[-1]
        if not np.isclose(
            value(self.screen, "distanceImagePlane"),
            value(self.aperture, "distancePreceding"),
        ):
            raise ValueError("Intermediate screen and aperture must coincide")
        self.q0 = value(self.detector, "distanceImagePlane")
        self.gap = value(self.m[3], "distancePreceding")
        self.budget = self.q0 + self.gap + value(self.m[2], "distancePreceding")
        self.rows = []
        self.lengths = [value(o, "totalLength") for o in self.m]
        self.mid0 = value(self.aperture, "distancePreceding")
        self.path_length = self.mid0 + self.budget
        self.original = copy.deepcopy(self.root)

    def geometry(self, q):
        # Slide the entire second pair at constant separation and total optical path.
        for mirror, arm in zip(self.m[2:], (q + self.gap, q), strict=True):
            set_value(mirror, "entranceArmLength", self.budget - arm)
            set_value(mirror, "exitArmLength", arm)
        set_value(self.m[2], "distancePreceding", self.budget - q - self.gap)
        set_value(self.detector, "distanceImagePlane", q)

    def trace(self, energy, n, seed, stage, *, archive=False, band=False):
        target = self.detector
        set_value(self.source, "photonEnergy", energy)
        set_value(self.source, "energySpread", energy * 0.001 if band else 0)
        set_value(self.source, "energySpreadUnit", 0)
        field(self.source, "energySpreadUnit").set("comment", "eV")
        set_value(self.source, "energySpreadType", 0)
        self.count.text = str(n)
        path = self.temp / "point.rml"
        ET.ElementTree(self.root).write(path, encoding="utf-8")
        xml = self.rayx.resolve_rml(str(path))
        path.write_text(xml, encoding="utf-8")
        beam = self.rayx.import_beamline(str(path))
        rays = beam.trace(
            sequential=True,
            seed=seed,
            device_type=self.rayx.DeviceType.Cpu,
            threads=self.threads,
            record_objects=[target.get("name"), self.aperture.get("name")],
            record_attributes=[
                "position",
                "direction",
                "energy",
                "electric_field",
                "event_type",
                "object_id",
                "path_id",
            ],
        )
        ok = rays.event_type == 2
        ids = np.unique(rays.object_id[ok])
        if len(ids) != 2:
            raise ValueError(f"No detected rays at {energy} eV")
        aperture = ok & (rays.object_id == ids[0])
        ok = ok & (rays.object_id == ids[1])
        via = np.flatnonzero(aperture)
        via = via[np.argsort(rays.path_id[via])]
        match = via[np.searchsorted(rays.path_id[via], rays.path_id[ok])]
        if not np.array_equal(rays.path_id[match], rays.path_id[ok]):
            raise ValueError("Unmatched path IDs")
        w = sum(abs(getattr(rays, "electric_field_" + a)[ok]) ** 2 for a in "xyz")
        if not np.isfinite(w).all() or w.sum() <= 0 or w.sum() ** 2 / (w @ w) < 30:
            raise ValueError(
                f"Too few effective rays at {energy} eV. Increase rays or check alignment."
            )
        if not band and not np.allclose(rays.energy[ok], energy, rtol=0, atol=1e-8):
            raise ValueError("Non-monochromatic source")
        row = dict(
            stage=stage,
            energy_eV=energy,
            seed=seed,
            rays=n,
            accepted=len(w),
            signal=float(w.sum() / n),
            working_mm=value(self.detector, "distanceImagePlane"),
        )
        for o in self.m:
            row[o.get("name") + "_q_mm"] = value(o, "exitArmLength")
        if archive:
            row["file"] = f"simulations/{stage}-{len(self.rows):04}.rml"
            (self.out / row["file"]).write_text(xml, encoding="utf-8")
        for axis, key in zip(AXES, "xz", strict=True):
            x = getattr(rays, "position_" + key)[ok] * 1e6
            center, sigma = stats(x, w)
            row[axis + "_rms_nm"] = sigma
            row[axis + "_center_nm"] = center
            o = self.m[2 + self.axes[2:].index(axis)]
            na = mirror_na(
                *(
                    value(o, k)
                    for k in (
                        "entranceArmLength",
                        "exitArmLength",
                        "totalLength",
                        "grazingIncAngle",
                    )
                )
            )
            angles = np.arctan2(getattr(rays, "direction_" + key)[ok], rays.direction_y[ok])
            row[axis + "_ray_na"] = float(np.sin(np.ptp(angles) / 2))
            row[axis + "_na"] = na
            limit = 0.443 * 1239.841984 / (energy * na)
            row[axis + "_limit_nm"] = limit
            row[axis + "_fwhm_nm"] = broaden(x, w, limit)
        self.data = (
            abs(rays.position_x[match]) * 2000,
            abs(rays.position_z[match]) * 2000,
            rays.position_x[ok] * 1e6,
            rays.position_z[ok] * 1e6,
            w,
        )
        row.update(
            mid_mm=value(self.aperture, "distancePreceding"),
            width_um=value(self.aperture, "totalWidth") * 1000,
            height_um=value(self.aperture, "totalHeight") * 1000,
        )
        if band and archive:
            offsets = rays.energy[ok] - energy
            row.update(resolution(energy, offsets, w))
            spectra = self.out / "spectra"
            spectra.mkdir(exist_ok=True)
            np.savez(spectra / (Path(row["file"]).stem + ".npz"), offset=offsets, weight=w)
        self.rows.append(row)
        return row

    def layout(self, mid, q, width, height):
        if (
            mid <= self.lengths[1] / 2
            or self.path_length - mid - q - self.gap <= self.lengths[2] / 2
        ):
            raise ValueError("Aperture would overlap a KB mirror")
        set_value(self.aperture, "distancePreceding", mid)
        set_value(self.screen, "distanceImagePlane", mid)
        set_value(self.aperture, "totalWidth", width * 0.001)
        set_value(self.aperture, "totalHeight", height * 0.001)
        set_value(self.m[0], "exitArmLength", mid + value(self.m[1], "distancePreceding"))
        set_value(self.m[1], "exitArmLength", mid)
        self.budget = self.path_length - mid
        self.geometry(q)

    def calibrate(self, energies, source_flux):
        import pandas as pd

        from .graxpy_efficiency import export_efficiencies, graxpy_version

        spectrum = pd.read_csv(source_flux)
        factors = {}
        calibration = []
        for e in energies:
            harmonics = {}
            for name in spectrum:
                if name.startswith("Photons"):
                    order = name[7:]
                    curve = (
                        spectrum[["Energy" + order + "[eV]", name]]
                        .dropna()
                        .sort_values("Energy" + order + "[eV]")
                    )
                    if len(curve):
                        harmonics[order] = float(np.interp(e, *curve.to_numpy().T, left=0, right=0))
            order = max(harmonics, key=harmonics.get)
            source = harmonics[order]
            if source <= 0:
                raise ValueError(f"No source flux at {e} eV")
            path = self.temp / "calibration.rml"
            set_value(self.source, "photonEnergy", e)
            ET.ElementTree(self.root).write(path, encoding="utf-8")
            path.write_text(self.rayx.resolve_rml(str(path)), encoding="utf-8")
            correction = export_efficiencies(path)
            efficiency = float(
                correction[self.detector.get("name"), "RawRaysOutgoing"]["Efficiency"].iloc[0]
            )
            factors[e] = source * efficiency
            calibration.append(
                dict(
                    energy_eV=e,
                    harmonic=order,
                    source_ph_s_01pct=source,
                    efficiency=efficiency,
                    graxpy=graxpy_version(),
                )
            )
        save(self.out / "calibration.csv", calibration)
        return factors

    def vertical_waist(self, energy, n, seed):
        """Project the unclipped intermediate rays along the local propagation axis."""
        set_value(self.source, "photonEnergy", energy)
        set_value(self.source, "energySpread", 0)
        self.count.text = str(n)
        path = self.temp / "waist.rml"
        ET.ElementTree(self.root).write(path, encoding="utf-8")
        root = ET.fromstring(self.rayx.resolve_rml(str(path)))
        line = root.find("beamline")
        elements = line.findall("object")
        for obj in elements[-4:]:
            line.remove(obj)
        ET.ElementTree(root).write(path, encoding="utf-8")
        beam = self.rayx.import_beamline(str(path))
        rays = beam.trace(
            sequential=True,
            seed=seed,
            device_type=self.rayx.DeviceType.Cpu,
            threads=self.threads,
            record_objects=[self.screen.get("name")],
            record_attributes=[
                "position",
                "direction",
                "energy",
                "electric_field",
                "event_type",
            ],
        )
        ok = rays.event_type == 2
        w = sum(abs(getattr(rays, "electric_field_" + a)[ok]) ** 2 for a in "xyz")
        if w.sum() <= 0 or not np.allclose(rays.energy[ok], energy, rtol=0, atol=1e-8):
            raise ValueError("Need monochromatic rays at the intermediate screen")
        y = rays.position_z[ok]
        slope = rays.direction_z[ok] / rays.direction_y[ok]
        slope -= np.average(slope, weights=w)
        y -= np.average(y, weights=w)
        var = np.average(slope**2, weights=w)
        if var <= 0:
            raise ValueError("No vertical convergence at the intermediate screen")
        dz = -np.average(slope * y, weights=w) / var
        return dict(
            energy_eV=energy,
            waist_offset_mm=float(dz),
            slit_rms_um=stats(y, w)[1] * 1000,
            waist_rms_um=stats(y + dz * slope, w)[1] * 1000,
        )

    def aperture_grid(self, clearance, minimum, distances, min_sample_distance=600.0):
        """Return feasible centre-to-aperture distances for each final arm in mm."""
        if not np.isfinite(min_sample_distance) or min_sample_distance < 0:
            raise ValueError("min_sample_distance must be finite and nonnegative in mm")
        qmin = max(min_sample_distance, self.lengths[-1] / 2 + clearance)
        if self.gap < sum(self.lengths[-2:]) / 2:
            raise ValueError("Check second stage space and minimum clearance")
        near = max(minimum, self.lengths[1] / 2 + clearance)
        explicit = None if distances is None else list(map(float, distances))
        if explicit is not None and (
            not explicit or any(not np.isfinite(x) or x < near for x in explicit)
        ):
            raise ValueError(f"Each aperture distance must be at least {near:g} mm")
        grid = {}
        for q in np.unique([qmin, max(qmin, self.q0)]):
            far = self.path_length - q - self.gap - self.lengths[2] / 2 - clearance
            if far < near:
                continue
            if explicit is None:
                positions = np.unique(
                    np.r_[np.geomspace(near, far, 9), np.clip(self.mid0, near, far)]
                ).tolist()
            else:
                positions = [x for x in explicit if x <= far]
            if positions:
                grid[q] = positions
        if not grid:
            raise ValueError(f"No aperture position fits at or beyond {near:g} mm")
        return grid

    def search(self, energies, n, seed, target, factors, grid_by_arm, widths, heights):
        trials = []
        placements = []
        vertical = self.m[self.axes[:2].index("vertical")]
        ref = energies[np.argmin(abs(energies - 1000))]
        for q, positions in grid_by_arm.items():
            initial_count = len(positions)
            for i, mid in enumerate(positions):
                self.layout(mid, q, max(widths), max(heights))
                nominal = value(vertical, "exitArmLength")
                fit = self.vertical_waist(ref, min(n, 50000), seed)
                corrected = nominal - fit["waist_offset_mm"]
                set_value(vertical, "exitArmLength", corrected)
                check = self.vertical_waist(ref, min(n, 50000), seed)
                sample = dict(
                    mid_mm=mid,
                    q_mm=q,
                    vertical_q_mm=corrected,
                    initial_offset_mm=fit["waist_offset_mm"],
                    **check,
                    status="evaluated",
                )
                placements.append(sample)
                start = len(trials)
                samples = []
                for e in energies:
                    try:
                        row = self.trace(e, n, seed, "grid", band=True)
                    except ValueError as exc:
                        if not str(exc).startswith(("Too few effective rays", "No detected rays")):
                            raise
                        sample["status"] = str(exc)
                        break
                    samples.append((self.data, row, factors[e]))
                if len(samples) == len(energies):
                    minimum, lower, score = joint_scores(samples, widths, heights, n, target)
                    for wi, u in enumerate(widths):
                        for hi, v in enumerate(heights):
                            trials.append(
                                dict(
                                    vertical_q_mm=corrected,
                                    mid_mm=mid,
                                    q_mm=q,
                                    width_um=u,
                                    height_um=v,
                                    min_low=lower[wi, hi],
                                    score_nm=score[wi, hi],
                                    min_flux=minimum[wi, hi],
                                )
                            )
                feasible_here = [t for t in trials[start:] if np.isfinite(t["score_nm"])]
                if feasible_here:
                    winner = min(feasible_here, key=lambda t: t["score_nm"])
                    sample.update(
                        best_nm=winner["score_nm"],
                        width_um=winner["width_um"],
                        height_um=winner["height_um"],
                        min_flux=winner["min_flux"],
                    )
                elif sample["status"] == "evaluated":
                    sample["status"] = "insufficient flux margin"
                save(self.out / "positions.csv", placements)
                if self.inputs["automatic_positions"] and i == initial_count - 1:
                    valid = [r for r in placements if r["q_mm"] == q and "best_nm" in r]
                    if valid:
                        center = min(valid, key=lambda r: r["best_nm"])["mid_mm"]
                        idx = positions.index(center)
                        for neighbor in positions[max(0, idx - 1) : idx + 2]:
                            if neighbor != center:
                                positions.extend(np.geomspace(center, neighbor, 4)[1:-1].tolist())
        self.inputs["aperture_distances"] = sorted({float(r["mid_mm"]) for r in placements})
        self.placements = placements
        if not trials:
            raise ValueError("Too few rays for the aperture grid")
        save(self.out / "grid.csv", trials)
        feasible = [r for r in trials if np.isfinite(r["score_nm"])]
        if not feasible:
            raise ValueError(
                "No common aperture clears the flux margin at every energy. "
                "Check grid.csv and positions.csv or expand the opening range."
            )
        best = min(feasible, key=lambda r: r["score_nm"])
        self.inputs.update(grid_points=len(trials), feasible_points=len(feasible))
        self.layout(best["mid_mm"], best["q_mm"], best["width_um"], best["height_um"])
        set_value(vertical, "exitArmLength", best["vertical_q_mm"])
        return copy.deepcopy(self.root)

    def recover(self, energy, n, seed, target, factor, openings):
        """Reopen only the aperture at a low-flux energy. Keep all mirrors fixed."""
        initial = [value(self.aperture, k) for k in ("totalWidth", "totalHeight")]
        for k in ("totalWidth", "totalHeight"):
            set_value(self.aperture, k, max(openings) * 0.001)
        try:
            row = self.trace(energy, n, seed, "recovery", band=True)
            ax, ay, x, y, w = self.data
            candidates = []
            for u in openings:
                for v in openings:
                    keep = (ax <= u) & (ay <= v)
                    if keep.sum() < 30:
                        continue
                    flux, low = flux_estimate(w[keep], n, factor)
                    if low < target * 1.1:
                        continue
                    sizes = [
                        broaden(z[keep], w[keep], row[axis + "_limit_nm"])
                        for z, axis in zip((x, y), AXES, strict=True)
                    ]
                    candidates.append((np.prod(sizes), u, v))
            if not candidates:
                return None
            _, width, height = min(candidates)
            set_value(self.aperture, "totalWidth", width * 0.001)
            set_value(self.aperture, "totalHeight", height * 0.001)
            result = self.trace(energy, n, seed + 1, "reopened", archive=True, band=True)
            result["flux"], result["flux_low"] = flux_estimate(self.data[-1], n, factor)
            for axis, profile in zip(AXES, self.data[2:4], strict=True):
                na = min(result[axis + "_ray_na"], result[axis + "_na"])
                limit = 0.443 * 1239.841984 / (energy * na)
                result[axis + "_illuminated_limit_nm"] = limit
                result[axis + "_illuminated_fwhm_nm"] = broaden(profile, self.data[-1], limit)
            return result
        finally:
            for k, x in zip(("totalWidth", "totalHeight"), initial, strict=True):
                set_value(self.aperture, k, x)


def flux_estimate(weights, n, factor):
    flux = float(weights.sum() * factor / n)
    se = factor * np.sqrt(max(0, float(weights @ weights) - weights.sum() ** 2 / n) / (n * (n - 1)))
    return flux, float(max(0, flux - 2 * se))


def tune_double_kb(
    rml,
    out,
    *,
    source_flux,
    energies=(500, 750, 1000, 1250, 1500, 1750, 2000, 2250, 2500, 2750, 3000),
    rays=400000,
    verify=1000000,
    threads=6,
    seed=42,
    min_clearance=100.0,
    min_aperture_distance=1000.0,
    min_sample_distance=600.0,
    min_flux=1e10,
    aperture_distances=None,
    recovery_openings=None,
    openings=None,
    aperture_widths=None,
    aperture_heights=None,
):
    """Optimize two KB stages. source_flux is a harmonic table in photons/s/0.1% BW.

    min_aperture_distance is measured from the second mirror centre along
    the beam in mm (default 1000). min_sample_distance sets the minimum
    last mirror centre to sample distance in mm (default 600).
    Edge clearance applies independently.
    Full aperture_widths and aperture_heights are in µm. Use openings for a
    shared grid on both axes. Return the Markdown report Path.
    """
    if not np.isfinite(min_aperture_distance) or min_aperture_distance < 0:
        raise ValueError("min_aperture_distance must be finite and nonnegative in mm")
    if openings is not None:
        if aperture_widths is not None or aperture_heights is not None:
            raise ValueError("Choose either openings or separate width and height grids")
        aperture_widths = aperture_heights = openings

    def grid(values, start, stop):
        if values is None:
            values = np.r_[np.arange(start, stop + 1, 5) / 100, 4.0, 8.0]
        values = np.unique(np.asarray(values, dtype=float))
        if not values.size or not np.isfinite(values).all() or min(values) <= 0:
            raise ValueError("Aperture dimensions must be finite and positive")
        return values

    widths = grid(aperture_widths, 40, 250)
    heights = grid(aperture_heights, 25, 200)
    energies = np.unique(np.asarray(energies, dtype=float))
    if (
        not len(energies)
        or not np.isfinite(energies).all()
        or min(energies) <= 0
        or min(rays, verify, threads, min_clearance, min_flux) <= 0
    ):
        raise ValueError("Invalid energies, counts, clearance, opening or flux floor")
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise FileExistsError("Choose an empty output directory")
    d = DoubleKB(rml, out)
    grid_by_arm = d.aperture_grid(
        min_clearance, min_aperture_distance, aperture_distances, min_sample_distance
    )
    (out / "simulations").mkdir()
    with tempfile.TemporaryDirectory() as folder:
        d.threads = threads
        d.temp = Path(folder)
        factors = d.calibrate(energies, source_flux)
        d.inputs = dict(
            source=d.name,
            spectrum=source_name(source_flux),
            rays=rays,
            verify=verify,
            seed=seed,
            threads=threads,
            automatic_positions=aperture_distances is None,
            min_sample_distance_mm=float(min_sample_distance),
            min_aperture_distance_mm=float(min_aperture_distance),
            aperture_widths=widths.tolist(),
            aperture_heights=heights.tolist(),
            recovery_openings=list(map(float, recovery_openings or ())),
        )
        candidate = d.search(energies, rays, seed, min_flux, factors, grid_by_arm, widths, heights)
        save(out / "search.csv", d.rows)
        groups = []
        recovered = []
        for label, root in (("original", d.original), ("candidate", candidate)):
            p = d.temp / "design.rml"
            ET.ElementTree(root).write(p, encoding="utf-8")
            model = DoubleKB(p, out)
            model.temp = d.temp
            model.threads = threads
            rows = []
            for e in energies:
                row = model.trace(e, verify, seed + 1, label, archive=True, band=True)
                row["flux"], row["flux_low"] = flux_estimate(model.data[-1], verify, factors[e])
                mono = model.trace(
                    e, max(150000, verify // 3), seed + 2, label + "-mono", archive=True
                )
                for axis in AXES:
                    row[axis + "_mono_nm"] = mono[axis + "_fwhm_nm"]
                row["mono_file"] = mono["file"]
                row.update(model.vertical_waist(e, min(verify, 100000), seed + 2))
                if label == "candidate" and row["flux_low"] < min_flux and recovery_openings:
                    alternate = model.recover(
                        e, verify, seed + 3, min_flux, factors[e], recovery_openings
                    )
                    if alternate:
                        recovered.append(alternate)
                        save(out / "reopened.csv", recovered)
                rows.append(row)
                save(out / (label + ".csv"), rows)
            groups.append(rows)
        save(out / "energy.csv", groups[0] + groups[1])
        return summarize(d, groups, min_clearance, min_flux)


def resolution(energy, offsets, w):
    """Use the same weighted spectral FWHM as RayPyNG's RayX postprocessor."""
    from .postprocessing import PostProcess

    width = PostProcess(engine="rayx")._extract_rayx_fwhm(offsets, w)
    if not np.isfinite(width) or width <= 0:
        raise ValueError("A finite source band is required for resolving power")
    return dict(
        bandwidth_eV=width,
        resolving_power=float(energy / width),
        spectral_shift_eV=float(np.average(offsets, weights=w)),
    )


def plot_aperture(out):
    """Show the joint search at the selected arm length and aperture plane."""
    import pandas as pd
    from matplotlib.figure import Figure

    candidate = pd.read_csv(out / "candidate.csv").iloc[0]
    table = pd.read_csv(out / "grid.csv")
    arm = table[np.isclose(table.q_mm, candidate.working_mm)]
    plane = arm[np.isclose(arm.mid_mm, candidate.mid_mm)]
    best = arm.dropna(subset=["score_nm"]).sort_values("score_nm").drop_duplicates("mid_mm")
    best = best.sort_values("mid_mm")
    fig = Figure(figsize=(11.5, 4.7), dpi=150, layout="constrained")
    fig.suptitle(
        f"Joint aperture search   /   {candidate.working_mm:g} mm final arm", weight="bold"
    )
    left, right = fig.subplots(1, 2)
    for label, key, color in [
        ("Width", "width_um", "#00787c"),
        ("Height", "height_um", "#955468"),
    ]:
        left.plot(best.mid_mm / 1000, best[key], "o-", label=label, color=color)
    left.axvline(candidate.mid_mm / 1000, color="#333", ls="--", label="Selected plane")
    left.set(
        title="Best feasible opening at each position",
        xlabel="Distance from second mirror (m)",
        ylabel="Full opening (µm)",
        xscale="log",
    )
    left.legend(frameon=False)
    grid = plane.pivot(index="height_um", columns="width_um", values="score_nm")
    mesh = right.pcolormesh(
        grid.columns, grid.index, grid.to_numpy(), shading="nearest", cmap="viridis_r"
    )
    right.set_facecolor("#e6ebf0")
    fig.colorbar(mesh, ax=right, label="Geometric mean FWHM (nm)")
    right.scatter(
        candidate.width_um,
        candidate.height_um,
        marker="*",
        s=170,
        color="#ff8a28",
        edgecolors="#333",
        label=f"{candidate.width_um:g} × {candidate.height_um:g} µm",
    )
    right.set(
        title=f"Opening scan at {candidate.mid_mm:.1f} mm",
        xlabel="Full width (µm)",
        ylabel="Full height (µm)",
    )
    # Keep isolated wide fallback samples from obscuring the dense part of the grid.
    for values, selected, limit in [
        (grid.columns, candidate.width_um, right.set_xlim),
        (grid.index, candidate.height_um, right.set_ylim),
    ]:
        gaps = np.diff(values)
        if len(gaps) > 5:
            jumps = np.flatnonzero(gaps > 5 * np.median(gaps))
            if jumps.size and selected <= values[jumps[0]]:
                limit(values[0] - gaps[0] / 2, values[jumps[0]] + np.median(gaps) / 2)
    right.legend(frameon=True)
    fig.savefig(out / "aperture.png")


def plot_positions(out):
    """Plot the search and independent waist check using only the two exported tables."""
    import csv

    from matplotlib.figure import Figure

    out = Path(out)
    with (out / "positions.csv").open() as f:
        scan = list(csv.DictReader(f))
    with (out / "energy.csv").open() as f:
        chosen = [r for r in csv.DictReader(f) if r["stage"] == "candidate"]
    fig = Figure(figsize=(11, 4.7), dpi=150, layout="constrained")
    fig.suptitle("Intermediate aperture  /  Position and vertical focus", weight="bold")
    left, right = fig.subplots(1, 2)
    for q in sorted({float(r["q_mm"]) for r in scan}):
        rows = sorted(
            (r for r in scan if float(r["q_mm"]) == q),
            key=lambda r: float(r["mid_mm"]),
        )
        left.plot(
            [float(r["mid_mm"]) / 1000 for r in rows],
            [float(r.get("best_nm") or "nan") for r in rows],
            ".-",
            label=f"Final arm {q:g} mm",
        )
        missing = [float(r["mid_mm"]) / 1000 for r in rows if not r.get("best_nm")]
        left.scatter(
            missing,
            [0.04] * len(missing),
            transform=left.get_xaxis_transform(),
            marker="x",
            color="#999999",
        )
    mid = float(chosen[0]["mid_mm"])
    left.axvline(mid / 1000, ls="--", color="#00787c", label=f"Selected {mid:.1f} mm")
    left.set(
        xscale="log",
        xlabel="Distance from second KB mirror (m)",
        ylabel="Geometric mean FWHM (nm)",
        title="Best opening meeting the flux margin",
    )
    left.legend(frameon=False, fontsize=9)
    right.axhline(0, color="#888", ls="--", label="Aperture plane")
    right.plot(
        [float(r["energy_eV"]) for r in chosen],
        [float(r["waist_offset_mm"]) for r in chosen],
        "o-",
        color="#00787c",
        label="Vertical waist",
    )
    right.set(
        xlabel="Photon energy (eV)",
        ylabel="Waist offset along the beam (mm)",
        title="Zero-bandwidth check before clipping",
    )
    right.legend(frameon=False)
    for ax in (left, right):
        ax.grid(axis="y", color="#dce4e8")
        ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(out / "positions.png")


def plot_energy(out, groups, target):
    import csv

    from matplotlib.figure import Figure
    from matplotlib.ticker import StrMethodFormatter

    alternatives = []
    if (out / "reopened.csv").exists():
        with (out / "reopened.csv").open() as f:
            alternatives = list(csv.DictReader(f))
    fig = Figure(figsize=(13, 9.3), dpi=160)
    grid = fig.add_gridspec(
        2, 2, left=0.085, right=0.974, bottom=0.092, top=0.828, hspace=0.37, wspace=0.265
    )
    fig.text(
        0.085,
        0.935,
        "Double KB  /  Focus, flux and resolving power",
        fontsize=21,
        weight="bold",
        color="#14384a",
    )
    fig.text(
        0.085,
        0.895,
        "Sample plane    ·    0.1% source band    ·    Dashed curves show ideal"
        " full-aperture KB limits",
        fontsize=11,
        color="#486475",
    )
    axes = [fig.add_subplot(grid[i // 2, i % 2]) for i in range(4)]
    for rows, color, name in zip(
        groups, ("#955468", "#00787c"), ("Input", "Candidate"), strict=True
    ):
        e = [r["energy_eV"] for r in rows]
        for ax, axis in zip(axes[:2], AXES, strict=True):
            ax.plot(
                e,
                [r[axis + "_fwhm_nm"] for r in rows],
                "-o",
                color=color,
                lw=2,
                ms=4,
                label=name,
            )
            ax.plot(
                e,
                [r[axis + "_limit_nm"] for r in rows],
                "--",
                color=color,
                lw=1.6,
                label=name + " NA limit",
            )
            ax.set(ylabel="FWHM (nm)", ylim=(0, None))
        axes[2].plot(e, [r["flux"] for r in rows], "-o", color=color, lw=2, ms=4)
        axes[3].plot(e, [r["resolving_power"] for r in rows], "-o", color=color, lw=1.8, ms=4)
    for i, alt in enumerate(alternatives):
        for ax, key in zip(
            axes,
            (
                "horizontal_illuminated_fwhm_nm",
                "vertical_illuminated_fwhm_nm",
                "flux",
                "resolving_power",
            ),
            strict=True,
        ):
            ax.plot(
                float(alt["energy_eV"]),
                float(alt[key]),
                "D",
                color="#6350a1",
                ms=6,
                label="Reopened aperture" if i == 0 else None,
            )
    axes[2].axhline(target, color="#b9610b", ls="--", label=f"Target {target:.1e} ph/s")
    axes[2].set(yscale="log", ylabel="Photons / s")
    axes[2].legend(frameon=False, loc="upper right", fontsize=9)
    axes[3].set(ylabel="E / ΔE  (FWHM)", ylim=(0, None))
    axes[3].yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    for ax, title in zip(
        axes,
        ("Horizontal focus", "Vertical focus", "Photon flux", "Resolving power"),
        strict=True,
    ):
        ax.set_title(title, loc="left", weight="bold", color="#14384a")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#dce4e8", which="both")
        ax.set_axisbelow(True)
        ax.set_xlabel("Photon energy (eV)")
    fig.legend(
        *axes[0].get_legend_handles_labels(),
        loc="center",
        ncol=5,
        frameon=False,
        bbox_to_anchor=(0.51, 0.865),
    )
    fig.savefig(out / "focus.png")


def summarize(d, groups, min_clearance, min_flux):
    old, new = groups
    out = d.out
    plot_energy(out, groups, min_flux)
    plot_positions(out)
    plot_aperture(out)
    gain = np.mean(
        [
            np.log(b[axis + "_fwhm_nm"] / a[axis + "_fwhm_nm"])
            for a, b in zip(old, new, strict=True)
            for axis in AXES
        ]
    )
    meets = min(b["flux_low"] for b in new) >= min_flux
    adopt = meets and (gain < -0.001 or min(a["flux_low"] for a in old) < min_flux)

    def position(row):
        det = ET.parse(out / row["file"]).findall("./beamline/object")[-1]
        return np.array([float(field(det, "worldPosition").findtext(k)) for k in "xyz"])

    shift = position(new[0]) - position(old[0])
    q = new[0]["working_mm"]
    settings = dict(
        **d.inputs,
        energies=[r["energy_eV"] for r in new],
        clearance_min_mm=min_clearance,
        sample_delta_xyz_mm=shift.tolist(),
        target_ph_s=min_flux,
        meets_target=bool(meets),
        path_from_first_pair_mm=d.path_length,
        selected="candidate" if adopt else "review",
    )
    (out / "settings.json").write_text(json.dumps(settings, indent=2))
    weak = min(new, key=lambda r: r["flux"])
    lines = [
        f"# Double KB nanofocus · {d.name}",
        "",
        (
            f"Intermediate aperture **{d.aperture.get('name')}** · sample"
            f" **{d.detector.get('name')}** · spectrum **{d.inputs['spectrum']}**"
        ),
        "",
        (
            f"The search used {d.inputs['rays']:,} rays per point and seed"
            f" {d.inputs['seed']}. The broadband and monochromatic checks used seeds"
            f" {d.inputs['seed']+1} and {d.inputs['seed']+2}."
        ),
        "",
        (
            "**Test the candidate geometry** after a mechanical clearance check."
            if adopt
            else (
                "**Review the design.** The candidate did not demonstrate both the required"
                " flux margin and a benefit."
            )
        ),
        "",
        (
            f"Lowest estimated candidate flux {weak['flux']:.3g} photons/s at"
            f" {weak['energy_eV']:g} eV. Target {min_flux:.3g} photons/s. The lower"
            " estimate subtracts two Monte Carlo standard errors and excludes systematic"
            " uncertainty."
        ),
        "",
        (
            "Minimum distance from the second KB mirror centre to the intermediate"
            f" aperture along the beam is {d.inputs['min_aperture_distance_mm']:g} mm."
        ),
        "",
        (
            "Minimum distance from the last KB mirror centre to the sample along"
            f" the beam is {d.inputs['min_sample_distance_mm']:g} mm."
        ),
        "",
        "| Geometry | Input | Candidate |",
        "|---|---:|---:|",
    ]
    for key, label in (
        ("mid_mm", "Second mirror to aperture (mm)"),
        ("width_um", "Full width (µm)"),
        ("height_um", "Full height (µm)"),
        ("working_mm", "Last mirror centre to sample (mm)"),
    ):
        lines.append(f"| {label} | {old[0][key]:g} | {new[0][key]:g} |")
    lines += [
        "",
        (
            f"Nominal edge clearance {q-d.lengths[-1]/2:g} mm. The assumed minimum is"
            f" {min_clearance:g} mm."
        ),
        (
            f"The second pair keeps its {d.gap:g} mm centre spacing. The path from the"
            f" second mirror to the sample stays at {d.path_length:g} mm."
        ),
        (
            f"Sample displacement in world coordinates (X, Y, Z) is ({shift[0]:+.3f},"
            f" {shift[1]:+.3f}, {shift[2]:+.3f}) mm."
        ),
        "",
        (
            "The upstream optics, mirror rolls, lengths and grazing angles stay fixed. New"
            " conjugates require different mirror figures. Moving the original mirrors"
            " alone does not produce this focus."
        ),
        "",
        "## Joint aperture search",
        "",
        (
            f"Scored {d.inputs['feasible_points']:,} of {d.inputs['grid_points']:,}"
            " position, arm and opening combinations. The others lacked sufficient rays or"
            " flux margin. The same opening must clear the flux threshold at all"
            f" {len(new)} energies, with 12% search headroom after subtracting two standard"
            " errors."
        ),
        "",
        "![Position and opening search](aperture.png)",
        "",
        "## Intermediate vertical focus",
        "",
        (
            f"The first vertical KB, **{d.m[d.axes[:2].index('vertical')].get('name')}**,"
            " is refitted at each position to put the monochromatic waist on the aperture."
            " The fitted geometry stays fixed across energies."
        ),
        "",
        (
            f"Of {len(d.placements)} position and spacing trials,"
            f" {sum('best_nm' in r for r in d.placements)} had an opening with the required"
            " search margin. The largest absolute candidate waist offset on the validation"
            f" scan was {max(abs(r['waist_offset_mm']) for r in new):.4f} mm."
        ),
        "",
        ("[Position scan](positions.csv) · [Energy-dependent waist and" " resolution](energy.csv)"),
        "",
        "| Mirror | Axis | Input design q (mm) | Candidate design q (mm) |",
        "|---|---|---:|---:|",
    ]
    for m, axis in zip(d.m, d.axes, strict=True):
        name = m.get("name")
        key = name + "_q_mm"
        lines.append(f"| {name} | {axis} | {old[0][key]:.4f} | {new[0][key]:.4f} |")
    lines += [
        "",
        "![Focus and mirror NA limits](focus.png)",
        "",
        (
            "| eV | Input H × V (nm) | Candidate H × V (nm) | Candidate mono H × V (nm) |"
            " NA limits H × V (nm) | Candidate photons/s | Lower estimate | Input E/ΔE |"
            " Candidate E/ΔE |"
        ),
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    def pair(r, k):
        return " × ".join(f"{r[axis+'_'+k+'_nm']:.1f}" for axis in AXES)

    for a, b in zip(old, new, strict=True):
        lines.append(
            f"| {a['energy_eV']:g} | {pair(a,'fwhm')} | {pair(b,'fwhm')} | {pair(b,'mono')}"
            f" | {pair(b,'limit')} | {b['flux']:.3g} | {b['flux_low']:.3g} |"
            f" {a['resolving_power']:,.0f} | {b['resolving_power']:,.0f} |"
        )
    lines += [
        "",
        "## Interpretation",
        "",
        (
            "Resolving power is the nominal photon energy divided by the intensity-weighted"
            " spectral FWHM transmitted to the sample. The CSV includes the bandwidth and"
            " centroid offset in eV. The archived spectra contain individual energy offsets"
            " and intensity weights."
        ),
        "",
        (
            f"Validation used {old[0]['rays']:,} launched rays per energy and layout in a"
            " 0.1% white band. Flux uses the strongest tabulated harmonic at each energy,"
            " GraxPy efficiency, mirror weights and accepted paths. The mono check uses"
            " zero source bandwidth."
        ),
        (
            "The search reimages the first pair onto each aperture location and changes the"
            " second pair conjugates to match. It tests centred rectangular openings by"
            " matching intermediate and final ray IDs, then retraces the selected physical"
            " aperture. The objective is the geometric mean of both FWHMs across all"
            " energies."
        ),
        "",
        (
            "For each axis the NA is the sine of half the angle between the two edge rays"
            " of the final elliptical mirror, using its grazing angle and conjugates. The"
            " independent angular span of accepted rays is in energy.csv."
        ),
        (
            "The ideal uniformly filled KB line-spread FWHM is 0.443 λ / NA ([NanoMAX, Eq."
            " 1](https://journals.iucr.org/s/issues/2021/06/00/ye5008/)). Each estimated"
            " width is the central peak FWHM after convolution of the intensity-weighted"
            " geometric profile with a one-dimensional sinc² response."
        ),
        (
            "This approximation omits coherent propagation through the intermediate"
            " aperture, phase errors and nonuniform pupil illumination. Geometric RMS and"
            " centroids are recorded separately."
        ),
        "",
        (
            "[Energy results](energy.csv) · [Aperture grid](grid.csv) · [Source and"
            " grating](calibration.csv) · [Simulations and spectra](traces.zip) ·"
            " [Settings](settings.json)"
        ),
    ]
    if (out / "reopened.csv").exists():
        import csv

        lines += [
            "",
            "## Alternative openings at low flux",
            "",
            (
                "These settings change the opening only. For partially illuminated mirrors"
                " the estimated widths here use the smaller of the traced angular span and"
                " the full mirror NA."
            ),
            "",
        ]
        with (out / "reopened.csv").open() as f:
            for alternate in csv.DictReader(f):
                lines.append(
                    f"- {alternate['energy_eV']} eV · {alternate['width_um']} ×"
                    f" {alternate['height_um']} µm · {float(alternate['flux']):.3g}"
                    f" photons/s · {float(alternate['horizontal_illuminated_fwhm_nm']):.1f}"
                    f" × {float(alternate['vertical_illuminated_fwhm_nm']):.1f} nm"
                    f" estimated FWHM · E/ΔE {float(alternate['resolving_power']):,.0f}"
                )
        lines += ["", "[Independent validation](reopened.csv)"]
    archive_traces(out)
    path = out / "report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
