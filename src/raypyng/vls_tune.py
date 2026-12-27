"""Monochromatic focusing of plane VLS gratings."""

import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .pgm_tune import (
    Study,
    field,
    finish_report,
    focus_sample,
    save,
    scan,
    set_value,
    source_name,
    value,
)


class VLSStudy(Study):
    def configure(self, args):
        line = self.root.find("beamline")
        if line is None or line.find(".//group") is not None:
            raise ValueError("Expected an ungrouped beamline")
        self.objects = line.findall("object")

        def select(kind, start, name):
            hits = [
                i
                for i, o in enumerate(self.objects)
                if i >= start and o.get("type") == kind and (name is None or o.get("name") == name)
            ]
            if len(hits) != 1:
                raise ValueError(f"Select one {kind} by name")
            return hits[0]

        self.pg = select("Plane Grating", 1, args.grating)
        self.k = select("Slit", self.pg + 1, args.slit)
        self.grating = g = self.objects[self.pg]
        self.slit = self.objects[self.k]
        if (
            value(g, "lineSpacing") != 1
            or value(g, "vlsDefinition") != 0
            or value(g, "vlsUseDesignParameters") != 0
        ):
            raise ValueError("Expected a RAY Standard VLS grating with direct coefficients")
        roll = np.deg2rad(value(g, "azimuthalAngle"))
        if (
            abs(np.sin(2 * roll)) > 1e-6
            or abs(np.sin(np.deg2rad(value(self.slit, "azimuthalAngle")))) > 1e-6
        ):
            raise ValueError("Expected cardinal grating roll and unrotated slit")
        self.axis = "horizontal" if abs(np.sin(roll)) > 0.5 else "vertical"
        self.opening = "openingWidth" if self.axis == "horizontal" else "openingHeight"
        self.aperture = value(self.slit, self.opening)
        self.source = self.objects[0]
        self.energy = value(self.source, "photonEnergy") if args.energy is None else args.energy
        set_value(self.source, "energySpread", 0)
        set_value(self.source, "photonEnergy", self.energy)
        self.cff = value(g, "cFactor") if args.cff is None else args.cff
        self.coeff = value(g, "vlsParameter1")
        if min(self.energy, self.aperture, self.cff) <= 0 or not self.coeff:
            raise ValueError("Expected positive energy, slit and cff, and nonzero vlsParameter1")
        # A bundle describes multiple diagnostic planes. Keep its selected position only.
        for o in self.objects[self.k + 1 :]:
            if o.get("type") == "ImagePlaneBundle":
                distance = value(o, "currentPositionValue")
                o.set("type", "ImagePlane")
                p = field(o, "currentPositionValue")
                p.set("id", "distanceImagePlane")
                p.text = str(distance)

    def prepare(self, cff, coeff, real_slit, detector):
        set_value(self.grating, "cFactor", cff)
        set_value(self.grating, "vlsParameter1", coeff)
        set_value(
            self.slit,
            self.opening,
            max(100, self.aperture) if detector == self.k else self.aperture,
        )

    def point(self, cff, coeff, detector=None):
        row = self.trace(cff, coeff, detector=self.k if detector is None else detector)
        run = self.runs[-1]
        run["cff"] = run.pop("angle_deg")
        run["vlsParameter1"] = run.pop("radius_mm")
        row.update(cff=cff, vlsParameter1=coeff)
        if detector is None:
            x, y, w = self.spot
            u = x if self.axis == "horizontal" else y
            row["in_slit_pct"] = float(100 * w[abs(u) <= 500 * self.aperture].sum() / w.sum())
        return row

    def sample_trace(self, detector):
        return self.point(self.selected, self.coeff, detector)


def _bracket(fn, initial, span, metric):
    """Retry a boundary minimum with a broader local search."""
    while True:
        try:
            return scan(fn, initial, span, metric)
        except ValueError as exc:
            if "search boundary" not in str(exc) or span >= 0.08:
                raise
            span = min(0.08, 2 * span)


def tune_vls(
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
    grating=None,
    slit=None,
    sample=None,
    final_focus=True,
):
    """Fit cff and independently vlsParameter1 at zero bandwidth, then check sample focus.

    Return the report Path. Use a new directory and energy in eV. The physical
    grating stays unchanged for the sample study.
    """
    args = SimpleNamespace(**locals())
    if not 0 < span < 1 or min(rays, verify, threads) <= 0:
        raise ValueError("Use positive counts and 0 < span < 1")
    args.out = Path(out)
    args.out.mkdir(exist_ok=True, parents=True)
    if any(args.out.iterdir()):
        raise FileExistsError("Choose an empty directory")
    args.archive = args.out / "simulations"
    args.archive.mkdir()
    with tempfile.TemporaryDirectory() as folder:
        s = VLSStudy(args, Path(folder))
        metric = s.axis + "_um"
        c, b = s.cff, s.coeff
        op, cs = _bracket(lambda x: s.point(x, b), c, span, metric)
        design, bs = _bracket(lambda x: s.point(c, x), b, span, metric)
        save(args.out / "cff.csv", cs)
        save(args.out / "vlsParameter1.csv", bs)
        s.rays, s.seed = verify, seed + 1
        rows = []
        for label, x, y in [
            ("input", c, b),
            ("cff", op["cff"], b),
            ("design", c, design["vlsParameter1"]),
        ]:
            row = s.point(x, y)
            rows.append(dict(setting=label, **row))
        save(args.out / "validation.csv", rows)

        def better(r):
            return (
                r[metric] < rows[0][metric] * 0.999
                and r["in_slit_pct"] >= 0.99 * rows[0]["in_slit_pct"]
                and r["signal"] >= 0.99 * rows[0]["signal"]
            )

        s.selected = op["cff"] if better(rows[1]) else c
        s.redesign = better(rows[2])
        result = focus_sample(s, sample) if final_focus else None
        save(args.archive / "index.csv", s.runs)
        return summarize(s, rows, cs, bs, result)


def summarize(s, rows, cs, bs, result):
    from matplotlib.figure import Figure

    args = s.args
    metric = s.axis + "_um"
    src = source_name(args.rml)
    meta = dict(
        source=str(src),
        threads=args.threads,
        final_focus=args.final_focus,
        energy_eV=s.energy,
        energy_spread_eV=0,
        axis=s.axis,
        grating=s.grating.get("name"),
        slit=s.slit.get("name"),
        slit_um=s.aperture * 1000,
        seed=args.seed,
        rays=args.rays,
        validation_rays=args.verify,
        selected_cff=s.selected,
        vlsParameter1=s.coeff,
        span=args.span,
    )
    (args.out / "settings.json").write_text(json.dumps(meta, indent=2))
    fig = Figure(figsize=(11, 6.8), dpi=150, layout="constrained")
    fig.suptitle(f"{Path(str(src)).stem}   /   {s.energy:g} eV   /   zero bandwidth", fontsize=15)
    axes = fig.subplots(2, 2)
    for i, (key, data, title) in enumerate(
        [("cff", cs, "Fixed grating"), ("vlsParameter1", bs, "Fixed cff")]
    ):
        ordered = sorted(data, key=lambda d: d[key])
        x = [d[key] for d in ordered]
        for j, ax in enumerate(axes[:, i]):
            ax.plot(x, [d[metric] for d in ordered], ".-", color="#166379")
            ax.axvline(rows[0][key], ls="--", color="#666", label="Input")
            ax.axvline(rows[i + 1][key], color="#bd4b15", label="Fit")
            ax.set(
                xlabel=key,
                ylabel=f"{s.axis.title()} RMS (µm)",
                title=title + (" · detail" if j else ""),
            )
            ax.grid(alpha=0.25)
            ax.legend(frameon=False)
            ax.ticklabel_format(useOffset=False)
            ax.tick_params(axis="x", labelsize=8)
            if j:
                detail = sorted(data, key=lambda d: abs(d[key] - rows[i + 1][key]))[:9]
                ax.set_xlim(min(d[key] for d in detail), max(d[key] for d in detail))
                ax.set_ylim(
                    min(d[metric] for d in detail) * 0.9999,
                    max(d[metric] for d in detail) * 1.0001,
                )
    fig.savefig(args.out / "vls.png")
    lines = [
        f"# VLS focus · {Path(str(src)).stem}",
        "",
        (
            f"{s.energy:g} eV · zero bandwidth · {s.axis} dispersion · {s.aperture*1000:g}"
            " µm slit"
        ),
        "",
        (
            f"Native RayX traced {args.rays:,} rays per scan point and {args.verify:,} per"
            f" independent validation. The {s.axis} opening at {meta['slit']} was widened"
            " for the spot measurement."
        ),
        "",
        (
            f"Grating **{meta['grating']}** · slit **{meta['slit']}** · seeds {args.seed}"
            f" and {args.seed+1}"
        ),
        "",
        "## Exit slit validation",
        "",
        "| Trial | cff | vlsParameter1 | RMS (µm) | Inside slit |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['setting']} | {row['cff']:.8f} | {row['vlsParameter1']:.10g} |"
            f" {row[metric]:.5f} | {row['in_slit_pct']:.3f}% |"
        )
    lines.extend(
        [
            "",
            f"**Use cff {s.selected:.8g} with the original grating.**",
            (
                "The two fits are alternatives. Changing vlsParameter1 requires a different"
                " grating design. Higher coefficients are fixed."
            ),
            (
                f"At fixed cff, test vlsParameter1 = {rows[2]['vlsParameter1']:.10g} in a"
                " redesign."
                if s.redesign
                else "Keep the original VLS coefficient."
            ),
            (
                "A change needs at least 0.1% RMS improvement and less than 1% relative loss of"
                " signal or slit fraction. This monochromatic study measures focus only."
            ),
            "",
            "![VLS focus scans](vls.png)",
            "",
            (
                "[Operating scan](cff.csv) · [Design scan](vlsParameter1.csv) ·"
                " [Validation](validation.csv)"
            ),
            "",
        ]
    )
    return finish_report(s, lines, result)
