"""Measure vertical collimation and monochromatic exit-slit focus in a PGM RML."""

import csv
import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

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
        self.root = (
            ET.fromstring(args.rml.xml())
            if hasattr(args.rml, "xml")
            else ET.parse(args.rml).getroot()
        )
        self.archive = getattr(args, "archive", None)
        self.runs = []
        self.configure(args)
        self.count = self.root.find("./tracing/param[@id='numberRays']")
        if self.count is None:
            self.count = field(self.source, "numberRays")
        self.rays, self.seed = args.rays, args.seed

    def configure(self, args):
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

    def sample_trace(self, detector):
        return self.trace(self.angle, self.radius, detector=detector)

    def prepare(self, angle, radius, real_slit, detector):
        set_value(self.m1, "grazingIncAngle", angle)
        set_value(self.m3, self.key, radius)
        set_value(
            self.slit,
            "openingHeight",
            self.height if real_slit or detector is not None else max(100.0, self.height),
        )

    def trace(self, angle, radius, collimation=False, offset=0.0, real_slit=False, detector=None):
        self.count.text = str(self.rays)
        self.prepare(angle, radius, real_slit, detector)
        ET.ElementTree(self.root).write(self.path, encoding="utf-8")
        root = ET.fromstring(self.rayx.resolve_rml(str(self.path)))
        line = root.find("beamline")
        objects = line.findall("object")
        for obj in objects[1:]:
            if obj.get("type") == "Ellipsoid" and value(obj, "figureRotation") == 2:
                set_value(
                    obj,
                    "parameter_a11",
                    (value(obj, "shortHalfAxisB") / value(obj, "shortHalfAxisC")) ** 2,
                )
        # Detune the source only AFTER geometry resolution to keep the PGM fixed.
        set_value(objects[0], "photonEnergy", self.energy + offset)
        idx = detector if detector is not None else (self.i if collimation else self.k)
        for obj in objects[idx + 1 :]:
            line.remove(obj)
        ET.ElementTree(root).write(self.path, encoding="utf-8")
        if self.archive:
            filename = f"point-{len(self.runs):04}.rml"
            (self.archive / filename).write_bytes(self.path.read_bytes())
            self.runs.append(
                dict(
                    file=filename,
                    target=objects[idx].get("name"),
                    seed=self.seed,
                    rays=self.rays,
                    angle_deg=angle,
                    radius_mm=radius,
                    offset_eV=offset,
                )
            )
        beam = self.rayx.import_beamline(str(self.path))
        rays = beam.trace(
            sequential=True,
            seed=self.seed,
            device_type=self.rayx.DeviceType.Cpu,
            threads=self.args.threads,
            record_objects=[objects[idx].get("name")],
            record_attributes=[
                "position",
                "direction",
                "electric_field",
                "energy",
                "event_type",
            ],
        )
        keep = rays.event_type == 2
        if keep.any() and not np.allclose(
            rays.energy[keep], self.energy + offset, rtol=0, atol=1e-8
        ):
            raise ValueError("Source is not monochromatic at the requested energy")
        w = sum(abs(getattr(rays, "electric_field_" + k)[keep]) ** 2 for k in "xyz")
        if real_slit:
            return dict(
                offset_eV=offset,
                transmitted=int(keep.sum()),
                signal=float(w.sum() / self.rays),
            )
        if not np.isfinite(w).all() or w.sum() <= 0 or w.sum() ** 2 / (w @ w) < 100:
            raise ValueError("Too few effective rays. Increase --rays or check beamline alignment.")
        if detector is not None:
            x, y = rays.position_x[keep] * 1000, rays.position_z[keep] * 1000
            self.spot = (x, y, w)
            cx, sx = stats(x, w)
            cy, sy = stats(y, w)
            return dict(
                horizontal_um=sx,
                vertical_um=sy,
                center_x_um=cx,
                center_y_um=cy,
                accepted=len(w),
                signal=float(w.sum() / self.rays),
            )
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


def measure_response(study, check):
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


def tune_pgm(
    rml,
    out,
    *,
    energy=None,
    cff=None,
    rays=20000,
    verify=100000,
    seed=42,
    threads=6,
    span=0.02,
    response=True,
    m1=None,
    m3=None,
    slit=None,
    sample=None,
    final_focus=True,
):
    """Run monochromatic PGM and sample scans on a path or RMLFile. Return the report Path.

    Supply an empty output directory. Energy is in eV, span is the fractional search
    half-width. Set sample to an ImagePlane name to override the last detector.
    """
    args = SimpleNamespace(**locals())
    args.out = Path(out)
    if not 0 < span < 1 or min(rays, verify, threads) <= 0:
        raise ValueError("Use positive counts and 0 < span < 1")
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        raise FileExistsError("Choose an empty directory for the study")
    args.archive = args.out / "simulations"
    args.archive.mkdir()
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
        samples = measure_response(s, check) if args.response else []
        if samples:
            save(args.out / "response.csv", samples)
        for label, row in zip(("nominal", "angle_only", "tuned"), check, strict=True):
            row["setting"] = label
        save(args.out / "validation.csv", check)
        metadata = dict(
            source=source_name(rml),
            span=span,
            threads=threads,
            response=response,
            final_focus=final_focus,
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
        result = focus_sample(s, sample) if final_focus else None
        save(args.archive / "index.csv", s.runs)
        return report(s, metadata, check, result)


def controls(obj):
    """Map tangential and sagittal curvature to laboratory axes for cardinal rolls."""
    roll = np.deg2rad(value(obj, "azimuthalAngle"))
    if abs(np.sin(2 * roll)) > 1e-6:
        raise ValueError(f"{obj.get('name')} has coupled axes (oblique roll)")
    t, s = ("horizontal", "vertical") if abs(np.sin(roll)) > 0.5 else ("vertical", "horizontal")
    kind = obj.get("type")
    if kind == "Toroid":
        return [(t, "longRadius"), (s, "shortRadius")]
    if kind == "Cylinder":
        return [(s if value(obj, "bendingRadius") == 1 else t, "radius")]
    if kind == "Ellipsoid":
        if value(obj, "figureRotation") == 2:
            return [(t, "exitArmLength"), (s, "shortHalfAxisC")]
        if value(obj, "figureRotation") != 1:
            raise ValueError("Only cylindrical KB ellipsoids are supported")
        return [(t, "exitArmLength")]
    if kind == "Sphere":
        return [("both", "radius")]
    raise ValueError(f"Unsupported mirror {kind}")


def focus_sample(study, sample):
    a = study.args
    objects = study.objects
    planes = [
        i
        for i, o in enumerate(objects)
        if i > study.k
        and o.get("type") == "ImagePlane"
        and (sample is None or o.get("name") == sample)
    ]
    if not planes:
        if sample is not None:
            raise ValueError(f"No image plane named {sample} after slit")
        return None
    detector = planes[-1]
    mirrors = [
        o
        for o in objects[study.k + 1 : detector]
        if o.get("type") in ("Cylinder", "Toroid", "Ellipsoid", "Sphere")
    ][-2:]
    if not mirrors:
        return None
    knobs = [(o, axis, key, value(o, key)) for o in mirrors for axis, key in controls(o)]
    for o, _axis, key, x in knobs:
        if key == "exitArmLength":
            if any(field(o, k).get("auto") != "T" for k in ("longHalfAxisA", "shortHalfAxisB")):
                raise ValueError("KB design arm requires automatic ellipsoid half axes")
        set_value(o, key, x)

    def point():
        row = study.sample_trace(detector)
        row["both_um"] = float(np.hypot(row["horizontal_um"], row["vertical_um"]))
        for o, _, key, _ in knobs:
            study.runs[-1][o.get("name") + "." + key] = value(o, key)
        return row

    study.rays, study.seed = a.rays, a.seed
    curves = []
    for i, (o, axis, key, x) in enumerate(knobs):

        def evaluate(v, mirror=o, param=key):
            set_value(mirror, param, v)
            return dict(parameter_mm=v, **point())

        try:
            best, rows = scan(evaluate, x, a.span, axis + "_um")
            candidate = best["parameter_mm"]
            reason = ""
        except ValueError as exc:
            if "boundary" not in str(exc) and "insensitive" not in str(exc):
                raise
            rows = [evaluate(v) for v in np.linspace(x * (1 - a.span), x * (1 + a.span), 9)]
            candidate = x
            reason = str(exc)
        set_value(o, key, candidate)
        save(a.out / f"focus-{i+1}.csv", rows)
        curves.append(
            dict(
                name=o.get("name"),
                axis=axis,
                key=key,
                initial=x,
                fit=candidate,
                reason=reason,
                rows=rows,
            )
        )
    study.rays, study.seed = a.verify, a.seed + 1
    for o, _, key, x in knobs:
        set_value(o, key, x)
    checks = [dict(setting="nominal", **point())]
    original = study.spot
    for (o, axis, key, x), curve in zip(knobs, curves, strict=True):
        set_value(o, key, curve["fit"])
        row = point()
        prev = checks[-1]
        metric = axis + "_um"
        accept = (
            row[metric] < prev[metric] * 0.999
            and row["both_um"] <= prev["both_um"]
            and row["signal"] >= prev["signal"] * 0.99
            and all(row[k] <= prev[k] * 1.01 for k in ("horizontal_um", "vertical_um"))
        )
        curve["use"] = accept
        checks.append(dict(setting=o.get("name") + "." + key, adopted=accept, **row))
        if not accept:
            set_value(o, key, x)
            checks.append(dict(setting="retained", **point()))
    # Both curvatures of an ellipsoid are coupled. Validate the pair as well.
    if any(key == "shortHalfAxisC" for _, _, key, _ in knobs):
        previous = checks[-1]
        for (o, _, key, _), curve in zip(knobs, curves, strict=True):
            set_value(o, key, curve["fit"])
        joint = point()
        adopt = (
            joint["both_um"] < previous["both_um"] * 0.999
            and joint["signal"] >= checks[0]["signal"] * 0.99
            and all(joint[k] <= checks[0][k] * 1.01 for k in ("horizontal_um", "vertical_um"))
        )
        checks.append(dict(setting="combined", adopted=adopt, **joint))
        for (o, _, key, x), curve in zip(knobs, curves, strict=True):
            if adopt:
                curve["use"] = curve["fit"] != x
            elif not curve["use"]:
                set_value(o, key, x)
    checks.append(dict(setting="recommended", **point()))
    save(a.out / "focus-validation.csv", checks)
    plot_focus(a.out, curves, original, study.spot, checks)
    return objects[detector].get("name"), curves, checks


def plot_focus(folder, curves, original, final, checks):
    from matplotlib.figure import Figure

    fig = Figure(figsize=(11, 4 * ((len(curves) + 1) // 2 + 1)), dpi=140, layout="constrained")
    axes = fig.subplots((len(curves) + 1) // 2 + 1, 2).ravel()
    for ax, c in zip(axes[: len(curves)], curves, strict=True):
        data = sorted(c["rows"], key=lambda r: r["parameter_mm"])
        ax.plot(
            [r["parameter_mm"] for r in data],
            [r[c["axis"] + "_um"] for r in data],
            ".-",
            color="#166379",
        )
        ax.axvline(c["initial"], ls="--", color="grey", label="Input")
        ax.axvline(c["fit"], color="#bd4b15", label="Candidate")
        ax.set(
            title=c["name"] + " · " + c["axis"],
            xlabel=c["key"] + " (mm)",
            ylabel="RMS size (µm)",
        )
        ax.legend()
    if len(curves) % 2:
        axes[-3].set_visible(False)
    limits = [max(np.percentile(abs(p[i]), 99.8) for p in (original, final)) for i in range(2)]
    for ax, (x, y, w), r in zip(axes[-2:], (original, final), (checks[0], checks[-1]), strict=True):
        ax.hist2d(x, y, bins=90, weights=w, range=[[-v, v] for v in limits], cmap="inferno")
        ax.set(
            title=(
                f"{r['setting'].title()} · RMS {r['horizontal_um']:.3f} ×"
                f" {r['vertical_um']:.3f} µm"
            ),
            xlabel="Horizontal (µm)",
            ylabel="Vertical (µm)",
        )
    fig.savefig(folder / "focus.png")


def report(study, meta, checks, result):
    first, angle, last = checks
    lines = [
        f"# PGM study · {Path(meta['source']).stem}",
        "",
        (
            f"{study.energy:g} eV · cff {meta['cff']:g} · {study.height*1000:g} µm exit"
            " slit · zero source bandwidth"
        ),
        "",
        (
            f"Native RayX used {meta['rays']:,} rays per fit and"
            f" {meta['validation_rays']:,} per validation with independent seeds"
            f" {meta['seed']} and {meta['seed']+1}."
        ),
        "",
        "## Collimation and exit slit",
        "",
        (
            f"| Setting | {meta['m1']} grazing angle (°) | {meta['m3']} radius (mm) |"
            " Divergence (µrad RMS) | Vertical RMS (µm) | E/ΔE |"
        ),
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in checks:
        power = f"{row['resolving_power']:,.0f}" if "resolving_power" in row else "—"
        lines.append(
            f"| {row['setting']} | {row['angle_deg']:.6f} | {row['radius_mm']:.5f} |"
            f" {row['divergence_urad']:.5f} | {row['sigma_um']:.5f} | {power} |"
        )
    lines.extend(
        [
            "",
            (
                f"{meta['m1']} uses two virtual screens. {meta['m3']} uses"
                f" {meta['radius_field']} to minimize the vertical spot at {meta['slit']} with"
                " the slit opened vertically."
            ),
            "",
        ]
    )
    if "resolving_power" in first:
        gain = 100 * (last["resolving_power"] / first["resolving_power"] - 1)
        lines.append(
            "With the original aperture and fixed optics the geometric resolving power"
            f" changed by {gain:+.2f}%. The model assumes locally flat grating efficiency."
        )
        if gain > 1 and last["sigma_um"] < first["sigma_um"]:
            lines.append(
                "Test the fitted pair across the intended energy range before adoption. The"
                " angle scan repositions downstream optics."
            )
        else:
            lines.append(
                "Keep the input PGM settings. This run did not show both a smaller spot and"
                " more than 1% resolution gain."
            )
    else:
        lines.append("Keep the input PGM settings pending an energy response scan.")
    if last["sigma_um"] >= angle["sigma_um"] * 0.999:
        lines.append("The radius adjustment alone added less than 0.1% spot reduction.")
    lines.extend(
        [
            "",
            "![PGM scans](tuning.png)",
            "",
            "[PGM validation](validation.csv) · [M1](m1.csv) · [M3](m3.csv)",
            "",
        ]
    )
    if result:
        lines.append("The sample scan uses the input PGM settings.")
    return finish_report(study, lines, result)


def source_name(rml):
    source = getattr(rml, "filename", None) or getattr(rml, "template", rml)
    return Path(source).name if isinstance(source, (str, Path)) else "in-memory.rml"


def archive_traces(out):
    """Bundle the resolved inputs for portable reports, keeping individual files in the run."""
    from zipfile import ZIP_DEFLATED, ZipFile

    with ZipFile(out / "traces.zip", "w", compression=ZIP_DEFLATED) as archive:
        for directory in ("simulations", "spectra"):
            for path in sorted((out / directory).glob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(out))


def finish_report(study, lines, result):
    if result:
        name, curves, rows = result
        plane = next(o for o in study.objects if o.get("name") == name)
        distance = value(plane, "distanceImagePlane")
        design_note = ""
        if any(c["key"] == "exitArmLength" for c in curves):
            design_note = (
                "An ellipsoid exit arm specifies the mirror figure. Changing it models a"
                " redesigned mirror at fixed sample position."
            )
        lines.extend(
            [
                f"## Final focus at {name}",
                "",
                (
                    "The sample study keeps the upstream settings described above, physical"
                    " slit and detector position. Each scan varies one design parameter at a"
                    " time."
                ),
                "",
                "| Mirror | Axis | Parameter | Input (mm) | Fit (mm) | Recommendation (mm) |",
                "|---|---|---|---:|---:|---:|",
            ]
        )
        for i, c in enumerate(curves, 1):
            action = "Test" if c["use"] else "Keep"
            x = c["fit"] if c["use"] else c["initial"]
            fit = "Unresolved" if c["reason"] else f"{c['fit']:.5f}"
            lines.append(
                f"| [{c['name']}](focus-{i}.csv) | {c['axis']} | {c['key']} |"
                f" {c['initial']:.5f} | {fit} | **{action} {x:.5f}** |"
            )
        lines.append("")
        for c in curves:
            if c["reason"]:
                lines.append(f"{c['name']} · {c['reason']}")
        for axis in ("horizontal", "vertical"):
            x, y = [r[axis + "_um"] for r in (rows[0], rows[-1])]
            lines.extend(
                [
                    "",
                    (
                        f"**{axis.title()} RMS** changed from {x:.4f} to {y:.4f} µm"
                        f" ({100*(y/x-1):+.2f}%)."
                    ),
                ]
            )
        lines.extend(
            [
                "",
                (
                    "A candidate needs at least 0.1% RMS improvement on validation (quadrature"
                    " sum for paired fits), no increase in combined RMS and no more than 1%"
                    " signal loss or worsening of either axis. These are screening thresholds,"
                    " not confidence intervals. Repeat with other seeds before changing"
                    " hardware."
                ),
                "",
                f"The detector distanceImagePlane is {distance:g} mm. {design_note}",
                "",
                "![Sample scans and spots](focus.png)",
                "",
                "[Sample validation](focus-validation.csv)",
                "",
            ]
        )
    elif study.args.final_focus:
        lines.append(
            "No supported post-slit focusing mirror followed by an image plane was found."
            " Sample checks skipped."
        )
    lines.extend(
        [
            "",
            "## Simulation files",
            "",
            "[Resolved RML files and trace index](traces.zip) · [Settings](settings.json)",
            "",
            (
                "Each trace ends at its measurement plane. For energy offsets use the resolved"
                " geometry directly without recomputing the grating angles."
            ),
        ]
    )
    archive_traces(study.args.out)
    path = study.args.out / "report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
