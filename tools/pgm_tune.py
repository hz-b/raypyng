"""Measure vertical collimation and monochromatic exit-slit focus in a PGM RML."""

import argparse
import csv
import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np


def field(obj, key):
    hits = obj.findall(f".//param[@id='{key}']")
    if len(hits) != 1:
        raise ValueError(f"{obj.get('name')}: expected one {key}, found {len(hits)}")
    return hits[0]


def value(obj, key):
    return float(field(obj, key).text)


def set_value(obj, key, x):
    p = field(obj, key)
    p.text = str(x)
    if "auto" in p.attrib:
        p.set("auto", "F")


def layout(root, m1=None, m3=None, slit=None):
    line = root.find("beamline")
    if line is None or line.find(".//group") is not None:
        raise ValueError("Expected an ungrouped RML beamline")
    objects = line.findall("object")
    names = [obj.get("name") for obj in objects]
    if len(set(names)) != len(names):
        raise ValueError("Object names must be unique")

    def index(types, start, stop, override=None):
        hits = [
            i
            for i in range(start, stop)
            if objects[i].get("type") in types and (override is None or names[i] == override)
        ]
        if len(hits) != 1:
            raise ValueError(
                f"Expected one {types} in this section, found {[names[i] for i in hits]}."
            )
        return hits[0]

    pg = index(["Plane Grating"], 1, len(objects))
    stop = index(["Slit"], pg + 1, len(objects), slit)
    curved = ["Toroid", "Cylinder", "Sphere"]
    first = index(curved, 1, pg, m1)
    last = index(curved, pg + 1, stop, m3)
    if any(o.get("type") != "ImagePlane" for o in objects[1:first]):
        raise ValueError("M1 must be the first deflecting element")
    return objects, first, pg, last, stop


def vertical_radius(obj):
    azi = np.deg2rad(value(obj, "azimuthalAngle"))
    if abs(np.sin(2 * azi)) > 1e-6:
        raise ValueError("Oblique mirror roll couples horizontal and vertical focusing")
    sagittal = abs(np.sin(azi)) > 0.5
    if obj.get("type") == "Toroid":
        return "shortRadius" if sagittal else "longRadius"
    if obj.get("type") == "Cylinder" and value(obj, "bendingRadius") != int(sagittal):
        raise ValueError(f"{obj.get('name')} does not focus vertically")
    return "radius"


def frame(obj):
    return np.array(
        [
            [float(field(obj, "world" + axis + "direction").findtext(k)) for axis in "XYZ"]
            for k in "xyz"
        ]
    )


def screens(position, direction, incoming, mirror, distances):
    """Project the same reflected rays to two planes normal to the chief ray."""
    normal = mirror[:, 1]
    reflect = np.eye(3) - 2 * np.outer(normal, normal)
    axis = mirror.T @ reflect @ incoming[:, 2]
    vertical = mirror.T @ reflect @ incoming[:, 1]
    forward = direction @ axis
    if np.any(forward <= 0):
        raise ValueError("Ray travels backwards at M1")
    slope = (direction @ vertical) / forward
    return tuple(
        position @ vertical + (distance - position @ axis) * slope for distance in distances
    )


def stats(x, w):
    center = np.average(x, weights=w)
    return float(center), float(np.sqrt(np.average((x - center) ** 2, weights=w)))


def scan(fn, initial, fraction, metric):
    """Fit the local minimum of variance. Always trace the proposed setting."""
    rows = []
    center = initial
    width = abs(initial) * fraction
    for _ in range(2):
        grid = np.linspace(center - width, center + width, 9)
        data = [fn(float(x)) for x in grid]
        rows.extend(data)
        y = np.array([row[metric] for row in data])
        i = int(y.argmin())
        if i in (0, len(grid) - 1):
            raise ValueError(
                f"{metric} minimum on search boundary. Increase --span or check the optics."
            )
        if np.ptp(y) < 1e-6 * max(1, y.max()):
            raise ValueError(f"{metric} is insensitive to the scan")
        counts = [r.get("accepted", r.get("m1_count")) for r in data]
        if min(counts) < 0.80 * max(counts):
            raise ValueError("Large acceptance variation. Narrow --span to avoid clipping bias.")
        left, mid, right = y[i - 1 : i + 2] ** 2
        step = grid[1] - grid[0]
        center = float(grid[i] + 0.5 * step * (left - right) / (left - 2 * mid + right))
        width = step
    rows.append(fn(center))
    return min(rows, key=lambda row: row[metric]), rows


class Study:
    def __init__(self, args, folder):
        import rayx

        if not hasattr(rayx, "resolve_rml") or not getattr(rayx, "selective_recording", False):
            raise RuntimeError("Use the native RayX fork with resolve_rml and selective recording")
        self.rayx = rayx
        self.args = args
        self.path = folder / "point.rml"
        self.root = ET.parse(args.rml).getroot()
        objects, self.i, self.pg, self.j, self.k = layout(self.root, args.m1, args.m3, args.slit)
        self.objects = objects
        self.source, self.m1, self.m3, self.slit = (objects[n] for n in (0, self.i, self.j, self.k))
        self.energy = args.energy if args.energy is not None else value(self.source, "photonEnergy")
        set_value(self.source, "photonEnergy", self.energy)
        set_value(self.source, "energySpread", 0)
        if args.cff is not None:
            set_value(objects[self.pg], "cFactor", args.cff)
        if abs(np.sin(np.deg2rad(value(self.slit, "azimuthalAngle")))) > 1e-6:
            raise ValueError("Expected a vertical openingHeight at the exit slit")
        self.angle = value(self.m1, "grazingIncAngle")
        self.key = vertical_radius(self.m3)
        vertical_radius(self.m1)
        self.radius = value(self.m3, self.key)
        self.height = value(self.slit, "openingHeight")
        if min(self.height, self.angle, self.radius, self.energy) <= 0:
            raise ValueError("Expected positive angle, radius, slit height and photon energy")
        for mirror in (self.m1, self.m3):
            for key in (
                ("shortRadius", "longRadius") if mirror.get("type") == "Toroid" else ("radius",)
            ):
                set_value(mirror, key, value(mirror, key))
        self.count = self.root.find("./tracing/param[@id='numberRays']")
        if self.count is None:
            self.count = field(self.source, "numberRays")
        self.rays, self.seed = args.rays, args.seed

    def trace(self, angle, radius, collimation=False, offset=0.0, real_slit=False):
        self.count.text = str(self.rays)
        set_value(self.m1, "grazingIncAngle", angle)
        set_value(self.m3, self.key, radius)
        set_value(self.slit, "openingHeight", self.height if real_slit else max(100.0, self.height))
        ET.ElementTree(self.root).write(self.path, encoding="utf-8")
        root = ET.fromstring(self.rayx.resolve_rml(str(self.path)))
        line = root.find("beamline")
        objects = line.findall("object")
        # Detune the source only AFTER geometry resolution to keep the PGM fixed.
        set_value(objects[0], "photonEnergy", self.energy + offset)
        idx = self.i if collimation else self.k
        for obj in objects[idx + 1 :]:
            line.remove(obj)
        ET.ElementTree(root).write(self.path, encoding="utf-8")
        beam = self.rayx.import_beamline(str(self.path))
        rays = beam.trace(
            sequential=True,
            seed=self.seed,
            device_type=self.rayx.DeviceType.Cpu,
            threads=self.args.threads,
            record_objects=[objects[idx].get("name")],
            record_attributes=["position", "direction", "electric_field", "energy", "event_type"],
        )
        keep = rays.event_type == 2
        if keep.any() and not np.allclose(
            rays.energy[keep], self.energy + offset, rtol=0, atol=1e-8
        ):
            raise ValueError("Source is not monochromatic at the requested energy")
        w = sum(abs(getattr(rays, "electric_field_" + k)[keep]) ** 2 for k in "xyz")
        if real_slit:
            return dict(
                offset_eV=offset, transmitted=int(keep.sum()), signal=float(w.sum() / self.rays)
            )
        if not np.isfinite(w).all() or w.sum() <= 0 or w.sum() ** 2 / (w @ w) < 100:
            raise ValueError("Too few effective rays. Increase --rays or check beamline alignment.")
        row = dict(angle_deg=angle, radius_mm=radius, accepted=int(keep.sum()))
        if collimation:

            def vectors(attr):
                return np.column_stack([getattr(rays, attr + "_" + k)[keep] for k in "xyz"])

            next_optic = next(o for o in objects[self.i + 1 :] if o.get("type") != "ImagePlane")
            gap = value(next_optic, "distancePreceding")
            if gap <= 0:
                raise ValueError("Expected a positive distance after M1")
            near, far = 0.1 * gap, 0.9 * gap
            y1, y2 = screens(
                vectors("position"),
                vectors("direction"),
                frame(objects[0]),
                frame(objects[idx]),
                (near, far),
            )
            slope = (y2 - y1) / (far - near)
            row.pop("accepted")
            row.update(
                m1_count=len(w),
                near_mm=near,
                far_mm=far,
                near_sigma_um=stats(y1, w)[1] * 1000,
                far_sigma_um=stats(y2, w)[1] * 1000,
                divergence_urad=stats(slope, w)[1] * 1e6,
            )
        else:
            # RayX uses internal XZ coordinates for XY slit planes.
            y = rays.position_z[keep]
            center, sigma = stats(y, w)
            row.update(
                center_um=center * 1000,
                sigma_um=sigma * 1000,
                in_slit_pct=float(100 * w[np.abs(y) <= self.height / 2].sum() / w.sum()),
            )
        return row


def response_width(offsets, signal):
    peak = int(np.argmax(signal))
    half = signal[peak] / 2
    if half <= 0 or min(signal[: peak + 1]) > half or min(signal[peak:]) > half:
        raise ValueError("Response does not bracket both half-height crossings")

    def edge(indices):
        for i, j in zip(indices[:-1], indices[1:], strict=True):
            if signal[j] <= half < signal[i]:
                return offsets[i] + (offsets[j] - offsets[i]) * (signal[i] - half) / (
                    signal[i] - signal[j]
                )
        raise ValueError("Missing half-height crossing")

    return float(edge(range(peak, len(signal))) - edge(range(peak, -1, -1)))


def response(study, check):
    # Estimate a useful scan range from the local dispersion and RMS width.
    a, r = check[0]["angle_deg"], check[0]["radius_mm"]
    delta = study.energy * 1e-5
    centers = [study.trace(a, r, offset=d)["center_um"] for d in (-delta, delta)]
    dispersion = abs(centers[1] - centers[0]) / (2 * delta)
    if dispersion < 1e-6:
        raise ValueError("No vertical dispersion. Check the grating and slit orientation.")
    half_range = 4 * np.hypot(check[0]["sigma_um"], study.height * 1000 / np.sqrt(12)) / dispersion
    offsets = np.linspace(-half_range, half_range, 33)
    rows = []
    for label, point in [("nominal", check[0]), ("tuned", check[-1])]:
        samples = [
            study.trace(point["angle_deg"], point["radius_mm"], offset=d, real_slit=True)
            for d in offsets
        ]
        width = response_width(offsets, [row["signal"] for row in samples])
        point.update(fwhm_eV=width, resolving_power=study.energy / width)
        rows.extend(dict(setting=label, **row) for row in samples)
    return rows


def save(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)


def plot(folder, metadata, angles, radii, check, samples):
    """Show scan minima, the two virtual screens and optional slit response."""
    from matplotlib.figure import Figure
    from matplotlib.ticker import ScalarFormatter

    fig = Figure(figsize=(11, 7.5), dpi=150, layout="constrained")
    nominal, _, tuned = check
    blue, orange = "#166379", "#bd4b15"
    fig.suptitle(
        f"{Path(metadata['source']).stem}   /   {metadata['energy_eV']:g} eV"
        f"   /   cff {metadata['cff']:g}",
        fontsize=16,
    )
    axes = fig.subplots(2, 2).ravel()
    for ax in axes:
        ax.grid(color="#e0e6ea")
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.set_major_formatter(ScalarFormatter(useOffset=False))
    for ax, rows, x, y, title, xlabel, ylabel in [
        (
            axes[0],
            angles,
            "angle_deg",
            "divergence_urad",
            "Vertical collimation",
            "M1 grazing angle (°)",
            "RMS divergence (µrad)",
        ),
        (
            axes[1],
            radii,
            "radius_mm",
            "sigma_um",
            "Monochromatic focus at exit slit",
            "Focusing radius (mm)",
            "Vertical RMS size (µm)",
        ),
    ]:
        ordered = sorted(rows, key=lambda r: r[x])
        ax.plot([row[x] for row in ordered], [row[y] for row in ordered], ".-", color=blue)
        ax.axvline(nominal[x], color="#666666", ls="--", label=f"Input {nominal[x]:.5g}")
        ax.axvline(tuned[x], color=orange, label=f"Fit {tuned[x]:.5g}")
        ax.set(title=title, xlabel=xlabel, ylabel=ylabel)
        ax.legend(frameon=False)
    for row, color in [(nominal, blue), (tuned, orange)]:
        axes[2].plot(
            [row["near_mm"] / 1000, row["far_mm"] / 1000],
            [row["near_sigma_um"], row["far_sigma_um"]],
            "o-",
            color=color,
            label=row["setting"],
        )
    axes[2].set(
        title="Two virtual screens after M1",
        xlabel="Distance from M1 (m)",
        ylabel="Vertical RMS size (µm)",
    )
    if samples:
        for label, color, ls in [("nominal", blue, "-"), ("tuned", orange, "--")]:
            data = [r for r in samples if r["setting"] == label]
            peak = max(r["signal"] for r in data)
            axes[3].plot(
                [r["offset_eV"] * 1000 for r in data],
                [r["signal"] / peak for r in data],
                ls,
                color=color,
                label=label,
            )
        axes[3].set(
            title=f"Fixed optics, {metadata['slit_height_mm']*1000:g} µm slit",
            xlabel="Photon energy offset (meV)",
            ylabel="Relative transmission",
        )
    else:
        axes[3].bar(
            [r["setting"] for r in check],
            [r["in_slit_pct"] for r in check],
            color=[blue, "#588b87", orange],
        )
        axes[3].set(title="Light within original slit height", ylabel="Fraction (%)")
    for ax in axes[2:]:
        if ax.lines:
            ax.legend(frameon=False)
    fig.savefig(folder / "tuning.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rml", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    for name in ("m1", "m3", "slit"):
        parser.add_argument("--" + name)
    for name, default in [("rays", 20000), ("seed", 42), ("threads", 6), ("verify", 100000)]:
        parser.add_argument("--" + name, type=int, default=default)
    parser.add_argument("--energy", type=float)
    parser.add_argument("--cff", type=float)
    parser.add_argument(
        "--span", type=float, default=0.02, help="Fractional half range for both scans"
    )
    parser.add_argument(
        "--response",
        action="store_true",
        help="Measure fixed-geometry resolving power at the real slit",
    )
    args = parser.parse_args()
    if not 0 < args.span < 1 or min(args.rays, args.verify, args.threads) <= 0:
        parser.error("Use positive counts and 0 < span < 1")
    if not args.response and (args.out / "response.csv").exists():
        parser.error("Choose a new output directory to avoid mixing old response data")
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        s = Study(args, Path(folder))
        best, angles = scan(
            lambda a: s.trace(a, s.radius, True), s.angle, args.span, "divergence_urad"
        )
        save(args.out / "m1.csv", angles)
        angle = best["angle_deg"]
        focus, radii = scan(lambda r: s.trace(angle, r), s.radius, args.span, "sigma_um")
        save(args.out / "m3.csv", radii)
        radius = focus["radius_mm"]
        s.rays, s.seed = args.verify, args.seed + 1
        check = []
        for a, r in [(s.angle, s.radius), (angle, s.radius), (angle, radius)]:
            check.append({**s.trace(a, r, True), **s.trace(a, r)})
        samples = response(s, check) if args.response else []
        if samples:
            save(args.out / "response.csv", samples)
        for label, row in zip(("nominal", "angle_only", "tuned"), check, strict=True):
            row["setting"] = label
        save(args.out / "validation.csv", check)
        metadata = dict(
            source=str(args.rml),
            energy_eV=s.energy,
            slit_height_mm=s.height,
            m1=s.m1.get("name"),
            m3=s.m3.get("name"),
            radius_field=s.key,
            slit=s.slit.get("name"),
            seed=args.seed,
            rays=args.rays,
            validation_rays=s.rays,
            cff=value(s.objects[s.pg], "cFactor"),
        )
        (args.out / "settings.json").write_text(json.dumps(metadata, indent=2))
        plot(args.out, metadata, angles, radii, check, samples)
        print(json.dumps(check, indent=2))


if __name__ == "__main__":
    main()
