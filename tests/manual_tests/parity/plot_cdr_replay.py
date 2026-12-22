"""Plot the CDR figure selections from a paired replay."""
import argparse
from dataclasses import replace
from functools import lru_cache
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


def draw_overlay(
    title, bounds, flux_unit, curves, series, refreshed=(), weighted=False,
    refresh_label="post-fix",
):
    fig, grid = plt.subplots(2, 1, figsize=(9.4, 7.4), sharex=True)
    styles = {"Ray-UI": ("-", "o", 2.2), "Rayx": ("--", "D", 1.4)}
    colors = {}
    handles = []
    count = 0
    for i, (label, reference) in enumerate(curves):
        if reference:
            color = ("#999999", "#626262")[i % 2]
        else:
            color = SIM_COLORS[count % len(SIM_COLORS)]
            count += 1
        colors[i] = color
        handles.append(
            Line2D([], [], color=color, ls=":" if reference else "-", label=label)
        )

    for ax, quantity in zip(grid, QUANTITIES, strict=True):
        ax.set_yscale("log")
        ax.set_xlim(bounds)
        ax.grid(which="major", linewidth=0.55, alpha=0.35)
        for energy in refreshed:
            ax.axvline(energy, color="#67798a", alpha=0.35, lw=0.85, zorder=1)
        missing = {engine: [] for engine in ENGINES}
        for i, (label, reference) in enumerate(curves):
            for engine in ("Reference",) if reference else ENGINES:
                line = series.get((i, quantity, engine))
                if line is None or not np.any(
                    np.isfinite(line[1]) & (line[1] > 0) & (line[0] >= bounds[0])
                    & (line[0] <= bounds[1])
                ):
                    if not reference:
                        missing[engine].append(label)
                    continue
                style, marker, width = styles.get(engine, (":", None, 1.2))
                ax.plot(
                    *line, color=colors[i], ls=style, lw=width, marker=marker, ms=3.5,
                    markerfacecolor="white" if engine == "Rayx" else colors[i],
                    zorder={"Reference": 2, "Ray-UI": 3, "Rayx": 4}[engine],
                )
        notes = [
            f"{engine}: no positive samples for {', '.join(labels)}"
            for engine, labels in missing.items() if labels
        ]
        if notes:
            ax.text(
                0.02, 0.05, "\n".join(notes), transform=ax.transAxes, fontsize=8,
                va="bottom", bbox={"facecolor": "white", "edgecolor": "#dddddd"},
            )

    grid[0].set_ylabel("Resolving power (E / ΔE)")
    grid[1].set_ylabel(flux_unit)
    grid[1].set_xlabel("Photon energy (eV)")
    fig.suptitle(title, y=0.98, fontsize=16, weight="bold")
    engine_handles = [
        Line2D([], [], color="#333333", ls=style, marker=marker, markerfacecolor=face,
               ms=4, lw=width, label=engine)
        for (engine, (style, marker, width)), face in zip(
            styles.items(), ("#333333", "white"), strict=True
        )
    ]
    fig.legend(handles=engine_handles, loc="upper center", ncols=2, frameon=False,
               bbox_to_anchor=(0.5, 0.935))
    fig.legend(handles=handles, loc="lower center", ncols=2, fontsize=8.5, frameon=False,
               bbox_to_anchor=(0.5, 0.018))
    notes = []
    if refreshed:
        energies = ", ".join(f"{energy / 1000:g}" for energy in refreshed)
        notes.append(f"Vertical guides mark {refresh_label} reruns at {energies} keV.")
    if weighted:
        notes.append("Rayx bandwidth uses intensity weights.")
    elif refreshed:
        notes.append("Resolving power uses the exported, unweighted ray-count bandwidth.")
    if notes:
        fig.text(
            0.5, 0.875, "\n".join(notes),
            ha="center", va="top", fontsize=9, color="#405464", linespacing=1.5,
        )
    fig.tight_layout(rect=(0.025, 0.13, 0.98, 0.84 if notes else 0.885))
    return fig


def add_crystal_reruns(data, reruns):
    """Replace matching samples using the same definitions as the original figures."""
    spectrum, = Path(__file__).with_name("fixtures").rglob("IVUE24-HL-1.csv")
    source = pd.read_csv(spectrum)
    harmonic_ranges = {
        f"PhotonFlux{harmonic}": (
            source[f"Energy{harmonic}[eV]"].min(), source[f"Energy{harmonic}[eV]"].max()
        )
        for harmonic in range(1, 10, 2)
        if f"Energy{harmonic}[eV]" in source
    }
    cases = (
        ("SI6", "si6-verified", "AI-XPRESS_Si111_1st_hutch", "AI-XPRESS Si111", (0,)),
        ("SI6", "si6-verified", "AI-XPRESS_Si311_1st_hutch", "AI-XPRESS Si311", (0,)),
        ("SI8", "si8", "matname_dcm_Si111", "MatName Si111", (30, 37, 45)),
    )
    updated = []
    for figure, folder, scan, curve, indices in cases:
        for index in indices:
            for label, backend in zip(ENGINES, ("ray-ui", "rayx"), strict=True):
                point, = (reruns / folder).glob(f"*/{scan}/{index}/{backend}")
                if json.loads((point / "status.json").read_text())["status"] != "complete":
                    raise ValueError(f"{point} did not complete")
                result = point / f"RAYPy_Simulation_{scan}"
                detector = pd.read_csv(result / "DetectorAtFocus_RawRaysOutgoing.csv").iloc[0]
                energy = detector["PhotonEnergy"]
                if figure == "SI6":
                    bandwidth = detector["Bandwidth"]
                    flux = 3 * detector["PhotonFlux"]
                else:
                    bandwidth = pd.read_csv(result / "ExitSlit_RawRaysOutgoing.csv").iloc[0]["Bandwidth"]
                    flux = max(
                        (detector[column] for column, (lo, hi) in harmonic_ranges.items()
                         if column in detector and lo <= energy <= hi
                         and np.isfinite(detector[column])),
                        default=np.nan,
                    )
                for quantity, value in (("rp", energy / bandwidth if bandwidth > 0 else np.nan),
                                        ("flux", flux)):
                    updated.append(dict(figure=figure, curve=curve, quantity=quantity,
                                        engine=label, energy_eV=energy,
                                        value=value if value > 0 else np.nan,
                                        source="post-fix rerun"))
    keys = ["figure", "curve", "quantity", "engine", "energy_eV"]
    return (
        pd.concat([data.assign(source="original replay"), pd.DataFrame(updated)])
        .drop_duplicates(keys, keep="last")
    )


def overlay_bandwidth_input(figure, curve, energy, quantity):
    """Locate the energy export used by each frozen CDR curve."""
    detector = "DetectorAtFocus"
    slit = "ExitSlit"
    filters = {}
    if figure == "SI1":
        focus = curve.split()[0].lower()
        grating = curve.split(", ")[1].split()[0]
        scan = f"harmonyx_{grating}-{focus}_rp"
        element = slit if focus == "micro" else "IntermediateFocus"
    elif figure == "SI2":
        if "2400" in curve:
            scan = "DELIXIRS_2400_rp"
        else:
            scan = "DELIXIRS_1200_cdr_108_200_rp" if energy < 200 else "DELIXIRS_1200_rp"
            filters["PG.cFactor"] = 2.25
        element = slit
    elif figure == "SI2_XPCS":
        scan = "vls1_toroid_coherent" if curve.startswith("VLS1") else "vls2_toroid_coherent"
        element = slit
    elif figure == "SI3":
        scan, element = "QMAP_rp", detector
    elif figure.startswith("SI4_"):
        grating = curve.split()[0]
        scan, element = f"HRRIXS_100m_{grating}lpmm_KB_rp", slit
        if grating == "1200":
            filters["PG.cFactor"] = float(curve.split("cff=")[1])
        elif grating == "6000":
            filters["ExitSlit.openingHeight"] = 0.002
    elif figure == "SI5":
        scan, element = f"vls_refocused_{curve.split()[0].lower()}_rp", detector
    elif figure == "SI6":
        scan, element = f"AI-XPRESS_{curve.split()[-1]}_1st_hutch", detector
    elif figure == "SI7":
        scan = "STXM_600_PGM_BIII_Rh" if "QUANTUM" in curve else "STXM_600_PGM_BIII_Cryo_Rh"
        if quantity == "rp":
            scan += "_rp"
        element = slit if quantity == "rp" else detector
        filters["ExitSlit.openingHeight"] = 0.04
    elif figure == "SI8":
        grating = curve.split()[1]
        scan, element = f"matname_{'dcm_Si111' if grating == 'Si111' else grating}", slit
    else:
        raise ValueError(f"No bandwidth input for {figure}, {curve}")
    return scan, element, filters


def reanalyze_overlay_bandwidth(data, run, crystal_reruns):
    from raypyng.postprocessing import PostProcess

    points = {}
    for point in pd.read_csv(run / "points.csv").to_dict("records"):
        params = json.loads(point["params"])
        energy, = [float(v) for key, v in params.items() if key.endswith(".photonEnergy")]
        points.setdefault(point["scan"], []).append((energy, params, point))
    pp = PostProcess()

    @lru_cache(maxsize=None)
    def bandwidth(folder, element):
        csv = folder / "round_0" / f"0_{element}-RawRaysOutgoing.csv"
        energy, weight = f"{element}_EN", f"{element}_W"
        frame = pd.read_csv(csv, sep="\t", skiprows=1, comment="#", usecols=[energy, weight])
        return pp._extract_rayx_fwhm(frame[energy], frame[weight])

    data = data.reset_index(drop=True).copy()
    data["rayx_bandwidth_eV"] = np.nan
    needs_bandwidth = data["engine"].eq("Rayx") & (
        data["quantity"].eq("rp") | data["figure"].eq("SI7")
    )
    for index, row in data.loc[needs_bandwidth].iterrows():
        scan, element, filters = overlay_bandwidth_input(
            row.figure, row.curve, row.energy_eV, row.quantity
        )
        point, = [
            point for energy, params, point in points[scan]
            if np.isclose(energy, row.energy_eV, rtol=0, atol=1e-8)
            and all(np.isclose(float(params[key]), value, atol=1e-10, rtol=0)
                    for key, value in filters.items())
        ]
        case = str(Path(point["script"]).with_suffix("")).replace("/", "__")
        base = run
        if row.get("source") == "post-fix rerun":
            base = crystal_reruns / ("si6-verified" if row.figure == "SI6" else "si8")
        elif point["rayx_status"] != "complete":
            continue
        folder = base / case / scan / str(point["index"]) / "rayx" / f"RAYPy_Simulation_{scan}"
        corrected = bandwidth(folder, element)
        data.at[index, "rayx_bandwidth_eV"] = corrected
        if not np.isfinite(corrected) or corrected <= 0:
            data.at[index, "value"] = np.nan
        elif row.quantity == "rp":
            data.at[index, "value"] = row.energy_eV / corrected
        else:
            original = pd.read_csv(folder / f"{element}_RawRaysOutgoing.csv").iloc[0]["Bandwidth"]
            data.at[index, "value"] = row.value * original / corrected
    return data


def add_kb_reruns(data, reruns):
    """Replace the two first-hutch SI6 points with the coated KB validation results."""
    data = data.copy()
    for crystal, rays in (("Si111", 1_000_000), ("Si311", 250_000)):
        for label, backend in zip(ENGINES, ("ray-ui", "rayx"), strict=True):
            point = reruns / f"{crystal}-{rays}-coated" / backend
            status = json.loads((point / "status.json").read_text())
            if status["status"] != "complete":
                raise ValueError(f"{point} did not complete")
            directory = point / f"RAYPy_Simulation_AI-XPRESS_{crystal}_1st_hutch"
            detector, = pd.read_csv(
                directory / "DetectorAtFocus_RawRaysOutgoing.csv"
            ).to_dict("records")
            energy = detector["PhotonEnergy"]
            bandwidth = detector["Bandwidth"]
            match = (
                data["figure"].eq("SI6") & data["curve"].eq(f"AI-XPRESS {crystal}")
                & data["engine"].eq(label) & data["energy_eV"].eq(energy)
            )
            for quantity, value in (("rp", energy / bandwidth), ("flux", 3 * detector["PhotonFlux"])):
                selection = match & data["quantity"].eq(quantity)
                if selection.sum() != 1 or not np.isfinite(value) or value <= 0:
                    raise ValueError(f"Invalid {label} {crystal} KB rerun for {quantity}")
                data.loc[selection, ["value", "source"]] = [value, "KB-fix rerun"]
                if quantity == "rp" and label == "Rayx":
                    data.loc[selection, "rayx_bandwidth_eV"] = bandwidth
    return data


def export_overlay(output, crystal_reruns=None, weighted=False, kb_reruns=None):
    """Render the saved replay samples, with optional post-fix measurements."""
    layouts = {
        "SI1": ("SI1 HARMONY-X", (500, 8000)),
        "SI2": ("SI2 DELIXIRS", (108, 6000)),
        "SI4_with_6000": ("SI4 HR-RIXS with 6000 l/mm", (200, 2100)),
        "SI4_without_6000": ("SI4 HR-RIXS without 6000 l/mm", (200, 2100)),
        "SI5": ("SI5 CSI", (300, 2200)),
        "SI6": ("SI6 AI-XPRESS", (2500, 40000)),
        "SI7": ("SI7 10cubed", (200, 3600)),
        "SI8": ("SI8 MatName", (700, 10000)),
        "SI2_XPCS": ("SI2 DELIXIRS XPCS", (500, 4000)),
        "SI3": ("SI3 QMAP", (100, 950)),
    }
    units = {
        "SI2_XPCS": "Coherent flux [ph/s/0.3 A/TBW]",
        "SI7": "Flux [ph/s/0.3 A/0.1% BW]",
    }
    if kb_reruns is None:
        data = pd.read_csv(output / "figure_data.csv")
    else:
        data = pd.read_csv(
            output / "CDR-Rayx-vs-Ray-UI-overlay-crystal-fixes-weighted-bandwidth.csv"
        )
    if set(data["figure"]) != set(layouts):
        raise ValueError("The plotted data does not contain the 10 CDR and companion figures")
    filename = "CDR-Rayx-vs-Ray-UI-overlay"
    if crystal_reruns is not None:
        data = add_crystal_reruns(data, crystal_reruns)
        layouts["SI6"] = (layouts["SI6"][0], (1500, 40000))
        filename += "-crystal-fixes"
    if weighted:
        data = reanalyze_overlay_bandwidth(data, output.parent, crystal_reruns)
        filename += "-weighted-bandwidth"
    if kb_reruns is not None:
        data = add_kb_reruns(data, kb_reruns)
        layouts["SI6"] = (layouts["SI6"][0], (1500, 40000))
        filename += "-SI6-KB-fix"
        weighted = True
    if crystal_reruns is not None or weighted:
        data.to_csv(output / f"{filename}.csv", index=False)
    with PdfPages(output / f"{filename}.pdf") as pdf:
        for name in layouts:
            figure = data.loc[data["figure"].eq(name)]
            curves = []
            series = {}
            for index, (label, rows) in enumerate(figure.groupby("curve", sort=False)):
                curves.append((label, rows["engine"].eq("Reference").all()))
                for (quantity, engine), samples in rows.groupby(["quantity", "engine"]):
                    samples = samples.sort_values("energy_eV", kind="stable")
                    series[index, quantity, engine] = (
                        samples["energy_eV"].to_numpy(), samples["value"].to_numpy()
                    )
            title, bounds = layouts[name]
            refreshed = ()
            refresh_label = "KB-fix" if kb_reruns is not None and name == "SI6" else "post-fix"
            if "source" in figure:
                refreshed = sorted(
                    figure.loc[figure["source"].eq(f"{refresh_label} rerun"), "energy_eV"].unique()
                )
            fig = draw_overlay(
                title, bounds, units.get(name, "Flux [ph/s/0.3 A/TBW]"), curves, series,
                refreshed, weighted, refresh_label
            )
            pdf.savefig(fig)
            plt.close(fig)
    print(f"Wrote {len(layouts)} overlaid figures")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("cdr_root", type=Path, nargs="?")
    parser.add_argument("--overlay", action="store_true", help="Overlay the existing plotted data")
    parser.add_argument("--crystal-reruns", type=Path, help="Include completed crystal-fix reruns in the overlay")
    parser.add_argument("--weighted-bandwidth", action="store_true", help="Recompute Rayx bandwidth from raw rays")
    parser.add_argument("--kb-reruns", type=Path, help="Update the saved weighted overlay with coated SI6 KB results")
    args = parser.parse_args()
    output = args.run / "cdr-figures"
    if args.overlay:
        if args.kb_reruns is not None and (args.crystal_reruns is not None or args.weighted_bandwidth):
            parser.error("--kb-reruns already uses the saved crystal-fix weighted data")
        export_overlay(output, args.crystal_reruns, args.weighted_bandwidth, args.kb_reruns)
        return
    if args.crystal_reruns is not None or args.weighted_bandwidth or args.kb_reruns is not None:
        parser.error("--crystal-reruns, --weighted-bandwidth, and --kb-reruns require --overlay")
    if args.cdr_root is None:
        parser.error("cdr_root is required to generate the original plots")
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
