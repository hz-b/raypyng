"""Plot the CDR figure selections from a paired replay."""
import argparse
from dataclasses import replace
from html import escape
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

ENGINES = ("Ray-UI", "Rayx")
SIM_COLORS = ("#0072b2", "#d55e00", "#009e73", "#a14c9a", "#8d6600")
QUANTITIES = ("rp", "flux")
STITCH = {
    "flux": ("DELIXIRS_1200_cdr_108_200_flux", "DELIXIRS_1200"),
    "rp": ("DELIXIRS_1200_cdr_108_200_rp", "DELIXIRS_1200_rp"),
}


def figure_specs(root):
    module = runpy.run_path(str(root / "CDR Figures/generate_cdr_figures.py"))
    main = module["generate_final_figures"]
    namespace = main.__globals__
    specs = {}

    def capture(_root, _out, spec, filename, **kwargs):
        # The generator edits one figure's curve list before requesting the next.
        specs[Path(filename).stem] = replace(spec, curves=list(spec.curves))
        return {"warnings": []}

    namespace["export_final_figure"] = capture
    # The final CDR uses theoretical bandwidth for two crystal figures.
    # Preserve the measured bandwidth in the backend comparison.
    namespace["refined_theoretical_bandwidth"] = lambda _root, _crystal: None
    with TemporaryDirectory(prefix="cdr-figure-selection-") as directory:
        main(root, Path(directory))
    delixirs = module["load_delixirs"](root)
    specs["SI2_XPCS"] = replace(
        delixirs,
        curves=[curve for curve in delixirs.curves if curve.panel == "xpcs"],
        ranges={"xpcs": delixirs.ranges["xpcs"]},
        flux_units={"xpcs": delixirs.flux_units["xpcs"]},
    )
    specs["SI3"] = module["load_qmap"](root)
    return module, specs


def replay_data(run):
    records = {}
    plan = json.loads(Path(__file__).with_name("points.json").read_text())
    exports = {
        (script, scan["name"]): [element for export in scan["exports"] for element in export]
        for script, scans in plan.items()
        for scan in scans
    }
    points = pd.read_csv(run / "points.csv")
    for point in points.to_dict("records"):
        case = str(Path(point["script"]).with_suffix("")).replace("/", "__")
        scan = point["scan"]
        params = {name: float(value) for name, value in json.loads(point["params"]).items()}
        energy, = [value for name, value in params.items() if name.endswith(".photonEnergy")]
        for label, engine in zip(ENGINES, ("ray-ui", "rayx"), strict=True):
            folder = run / case / scan / str(point["index"]) / engine / f"RAYPy_Simulation_{scan}"
            for element in exports[point["script"], scan]:
                data = {}
                if point[f"{engine}_status"] == "complete":
                    item = folder / f"{element}_RawRaysOutgoing.csv"
                    data, = pd.read_csv(item).to_dict("records")
                records.setdefault((label, scan, element), []).append(
                    {**data, **params, "energy_eV": energy}
                )
    return {key: pd.DataFrame(rows) for key, rows in records.items()}


def select(frame, settings, bounds):
    for column, value in settings.filters:
        frame = frame.loc[np.isclose(frame[column], value, atol=1e-10, rtol=0)]
    lo, hi = settings.energy_range
    frame = frame.loc[frame["energy_eV"].between(
        max(lo if lo is not None else -np.inf, bounds[0]),
        min(hi if hi is not None else np.inf, bounds[1]),
    )].sort_values("energy_eV")
    if frame["energy_eV"].duplicated().any():
        raise ValueError(f"{settings.path} has multiple selected configurations at one energy")
    return frame


def select_replay(data, engine, settings, quantity, bounds):
    path = Path(settings.path)
    element = path.name.removesuffix("_RawRaysOutgoing.csv")
    if path.parent.name == "stitched":
        low, high = STITCH[quantity]
        element = "DetectorAtFocus" if quantity == "flux" else "ExitSlit"
        low_rows = data[engine, low, element]
        high_rows = data[engine, high, element]
        frame = pd.concat([low_rows.loc[low_rows["energy_eV"] < 200],
                           high_rows.loc[high_rows["energy_eV"] >= 200]])
        settings = replace(settings, filters=(("PG.cFactor", 2.25),))
    else:
        scan = path.parent.name.removeprefix("RAYPy_Simulation_")
        if scan == "QMAP_rp":
            element = "DetectorAtFocus"
        frame = data[engine, scan, element]
    return select(frame, settings, bounds)


def replay_series(data, engine, curve, quantity, bounds, reader, module):
    settings = getattr(curve, quantity)
    frame = select_replay(data, engine, settings, quantity, bounds)
    x = frame["energy_eV"].to_numpy()
    if quantity == "rp":
        bandwidth = frame["Bandwidth"].to_numpy()
        y = np.divide(x, bandwidth, out=np.full(x.shape, np.nan), where=bandwidth > 0)
    elif curve.source is None:
        y = frame["PhotonFlux"].to_numpy(copy=True)
    else:
        source = reader.read(curve.source)
        harmonics = []
        for harm in range(1, curve.max_harmonic + 1, 2):
            col = f"PhotonFlux{harm}"
            if col not in frame or f"Energy{harm}[eV]" not in source:
                continue
            energies = source[f"Energy{harm}[eV]"].dropna()
            harmonics.append(np.where(
                (x >= energies.min()) & (x <= energies.max()), frame[col], np.nan
            ))
        y = np.fmax.reduce(harmonics) if harmonics else np.full(x.shape, np.nan)
    if quantity == "flux":
        y *= settings.scale
        if settings.normalize_bandwidth:
            bandwidth = frame["Bandwidth"].to_numpy()
            y *= np.divide(0.001 * x, bandwidth, out=np.full(x.shape, np.nan), where=bandwidth > 0)
        if settings.efficiency:
            table = reader.read(module["EFFICIENCY"]).sort_values("Energy")
            y *= np.interp(x, table["Energy"], table[settings.efficiency])
    y[~np.isfinite(y) | (y <= 0)] = np.nan
    return x, y


def reference_series(reader, module, curve, quantity, bounds):
    frame = reader.prepare(getattr(curve, quantity), quantity)
    energy = module["resolve_energy_column"](frame)
    if quantity == "rp":
        x = frame[energy].to_numpy()
        bandwidth = frame["Bandwidth"].to_numpy()
        return x, np.divide(x, bandwidth, out=np.full(x.shape, np.nan), where=bandwidth > 0)
    source = reader.read(curve.source) if curve.source else None
    result = module["prepare_flux"](frame, curve, source, bounds)
    line, = result["envelope" if source is not None else "dipole"]
    return line.x, line.y


def collect(specs, module, root, data):
    reader = module["InputReader"](root)
    figures, issues, exported = {}, [], []
    for name, spec in specs.items():
        bounds, = spec.ranges.values()
        series = {}
        for index, curve in enumerate(spec.curves):
            for quantity in QUANTITIES:
                for engine in ("Reference",) if curve.reference else ENGINES:
                    try:
                        if curve.reference:
                            x, y = reference_series(reader, module, curve, quantity, bounds)
                        else:
                            x, y = replay_series(data, engine, curve, quantity, bounds, reader, module)
                    except (OSError, KeyError, ValueError) as exc:
                        issues.append({"figure": name, "curve": curve.label, "quantity": quantity,
                                       "engine": engine, "error": str(exc)})
                        continue
                    series[index, quantity, engine] = x, y
                    exported.extend({"figure": name, "curve": curve.label, "quantity": quantity,
                                     "engine": engine, "energy_eV": energy, "value": value}
                                    for energy, value in zip(x, y, strict=True))
        figures[name] = spec, bounds, series
    return figures, issues, pd.DataFrame(exported)


def draw(spec, bounds, series, engines):
    fig, grid = plt.subplots(2, len(engines), figsize=(6.3 * len(engines), 7.3),
                             sharex=True, sharey="row", squeeze=False)
    colors = [curve.color or SIM_COLORS[i % len(SIM_COLORS)] for i, curve in enumerate(spec.curves)]
    legend = []
    for i, curve in enumerate(spec.curves):
        if not any(index == i for index, _, _ in series):
            continue
        style = ":" if curve.reference else curve.linestyle or "-"
        legend.append(Line2D([], [], color=colors[i], ls=style,
                             marker=None if curve.reference else "o", ms=4, label=curve.label))
    for column, engine in enumerate(engines):
        for row, quantity in enumerate(QUANTITIES):
            ax = grid[row, column]
            ax.set_yscale("log")
            ax.set_xlim(bounds)
            ax.grid(which="major", linewidth=0.55, alpha=0.35)
            missing = []
            positive = []
            for i, curve in enumerate(spec.curves):
                key = (i, quantity, "Reference" if curve.reference else engine)
                if key not in series:
                    if not curve.reference:
                        missing.append(curve.label)
                    continue
                x, y = series[key]
                seen = np.isfinite(y) & (y > 0) & (x >= bounds[0]) & (x <= bounds[1])
                row_has_values = seen.any()
                if not row_has_values:
                    missing.append(curve.label)
                    continue
                ax.plot(x, y, color=colors[i], ls=":" if curve.reference else curve.linestyle or "-",
                        lw=1.5, marker=None if curve.reference else "o", ms=3.6)
            # Derive the same limits for the standalone and paired versions.
            for (i, metric, _), (x, y) in series.items():
                if metric == quantity:
                    positive.extend(y[np.isfinite(y) & (y > 0) & (x >= bounds[0]) & (x <= bounds[1])])
            if len(positive):
                low, high = np.log10([min(positive), max(positive)])
                pad = max(0.14, 0.06 * (high - low))
                ax.set_ylim(10 ** (low - pad), 10 ** (high + pad))
            if missing:
                ax.text(0.02, 0.04, "No positive samples\n" + "\n".join(missing),
                        transform=ax.transAxes, fontsize=8, va="bottom",
                        bbox={"facecolor": "white", "edgecolor": "#dddddd", "alpha": 0.95})
        grid[0, column].set_title(engine, weight="bold")
        grid[1, column].set_xlabel("Photon energy (eV)")
    grid[0, 0].set_ylabel("Resolving power (E / ΔE)")
    grid[1, 0].set_ylabel(next(iter(spec.flux_units.values())).replace("Flux ", ""))
    title = spec.title + (" · XPCS branch" if "xpcs" in spec.ranges else "")
    fig.suptitle(title, fontsize=16, weight="bold")
    fig.legend(handles=legend, loc="lower center", ncols=2 if len(engines) == 1 else 3,
               fontsize=8, frameon=False, bbox_to_anchor=(0.5, 0.025))
    fig.text(0.5, 0.019, "Markers show frozen replay points. Curves without markers use the CDR archives.",
             ha="center", fontsize=8, color="#555555")
    fig.tight_layout(rect=(0.02, 0.14, 0.99, 0.94))
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("cdr_root", type=Path)
    args = parser.parse_args()
    output = args.run / "cdr-figures"
    output.mkdir(parents=True, exist_ok=True)
    module, specs = figure_specs(args.cdr_root.resolve())
    figures, issues, plotted_data = collect(specs, module, args.cdr_root.resolve(), replay_data(args.run))
    plotted_data.to_csv(output / "figure_data.csv", index=False)
    (output / "issues.json").write_text(json.dumps(issues, indent=2) + "\n")
    links = []
    with PdfPages(output / "CDR-Rayx-vs-Ray-UI.pdf") as pdf:
        for name, (spec, bounds, series) in figures.items():
            row = []
            for engines, variant in ((ENGINES, "paired"), (("Ray-UI",), "ray-ui"), (("Rayx",), "rayx")):
                fig = draw(spec, bounds, series, engines)
                filename = f"{name}-{variant}.png"
                fig.savefig(output / filename, dpi=185, facecolor="white")
                if variant == "paired":
                    pdf.savefig(fig)
                plt.close(fig)
                row.append(f'<a href="{filename}">{variant}</a>')
            links.append(f"<li>{escape(name)} · {' · '.join(row)}</li>")
    trends = [f'<li><a href="../scan_trends/{p.name}">{escape(p.stem.split("__")[-1])}</a></li>'
              for p in sorted((args.run / "scan_trends").glob("*.png"))]
    (output / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>CDR figure replay</title>'
        '<style>body{max-width:52rem;margin:3rem auto;padding:0 1rem;font:16px/1.6 system-ui}a{color:#00659c}</style>'
        '<h1>CDR figure replay</h1><p><a href="CDR-Rayx-vs-Ray-UI.pdf">Paired PDF</a> · '
        '<a href="figure_data.csv">Plotted data</a> · <a href="issues.json">Data issues</a></p>'
        '<p>The figures use the frozen one-round replay. QMAP resolving power uses detector '
        'bandwidth because the replay exports only the detector for QMAP. SI6 and SI8 resolving '
        'power uses the analyzed simulation bandwidth. The final CDR generator substitutes theory '
        'for its crystal curves. The SI6 MySpot Si311 reference was omitted because its scan energies '
        'disagree with its analyzed energies.</p>'
        '<h2>CDR and companion figures</h2><ul>' + "".join(links) +
        '</ul><h2>Paired scan plots</h2><ul>' + "".join(trends) + '</ul>\n'
    )
    print(f"Wrote {len(figures)} paired figures and {2 * len(figures)} standalone figures")
    for issue in issues:
        print(issue)


if __name__ == "__main__":
    main()
