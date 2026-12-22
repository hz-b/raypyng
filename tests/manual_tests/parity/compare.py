"""Generate point, element and runtime tables and paired distribution plots."""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from cases import FIXTURES, TOP
from workload import load
from raypyng.postprocessing import PostProcess

ENGINES = ("ray-ui", "rayx")
MIN_SHAPE_EFFECTIVE_RAYS = 20
PARITY_TOLERANCE = 0.01
AXES = {"EN": "energy (eV)", "OX": "local OX (mm)", "OY": "local OY (mm)"}
METRICS = (
    "SourcePhotonFlux",
    "PhotonFlux",
    "PercentageRaysSurvived",
    "Bandwidth",
    "HorizontalFocusFWHM",
    "VerticalFocusFWHM",
    "HorizontalCenter",
    "VerticalCenter",
)


def summarize(raw, element, source_rays, transmission):
    prefix = element + "_"
    frame = pd.read_csv(
        raw,
        sep="\t",
        skiprows=1,
        comment="#",
        usecols=lambda col: col in {prefix + axis for axis in (*AXES, "W")},
    )
    values = frame[[prefix + axis for axis in AXES]].to_numpy(dtype=float)
    weights = frame.get(prefix + "W", pd.Series(1.0, index=frame.index)).to_numpy(
        dtype=float
    )
    if (
        not np.isfinite(values).all()
        or not np.isfinite(weights).all()
        or (weights < 0).any()
    ):
        raise ValueError(f"{raw}: invalid coordinate or weight")
    n = len(weights)
    intensity = weights.sum()
    metrics = {
        "outgoing_rows": n,
        "raw_intensity": intensity,
        "raw_intensity_fraction": intensity / source_rays,
        "weight_column": prefix + "W" in frame,
    }
    if not metrics["weight_column"] and np.isclose(transmission, 100 * n / source_rays):
        # 97.5% Wilson interval for the native thinned counts, including n=0.
        z = 2.2414
        fraction = n / source_rays
        denominator = 1 + z**2 / source_rays
        center = (fraction + z**2 / (2 * source_rays)) / denominator
        radius = (
            z
            * np.sqrt(
                fraction * (1 - fraction) / source_rays + z**2 / (4 * source_rays**2)
            )
            / denominator
        )
        metrics["transmission_interval"] = (
            100 * max(0, center - radius) if n else 0.0,
            100 * min(1, center + radius),
        )
    if intensity <= 0:
        return metrics, None
    scale = transmission * source_rays / (100 * intensity)
    sum_squared = weights @ weights
    effective = intensity**2 / sum_squared
    variance = max(0, sum_squared - intensity**2 / source_rays)
    metrics.update(
        effective_sample=effective,
        transmission_se_pct=100 * scale * np.sqrt(variance) / source_rays,
    )
    if "transmission_interval" not in metrics and effective >= MIN_SHAPE_EFFECTIVE_RAYS:
        radius = 2.2414 * metrics["transmission_se_pct"]
        metrics["transmission_interval"] = (
            max(0, transmission - radius),
            min(100, transmission + radius),
        )
    for axis, vec in zip(AXES, values.T, strict=True):
        center = np.average(vec, weights=weights)
        residual = vec - center
        sigma = np.sqrt(np.average(residual**2, weights=weights))
        metrics[f"{axis}_mean"] = center
        metrics[f"{axis}_mean_se"] = np.linalg.norm(weights * residual) / intensity
        metrics[f"{axis}_sigma"] = sigma
        metrics[f"{axis}_sigma_se"] = (
            np.linalg.norm(weights * (residual**2 - sigma**2)) / (2 * sigma * intensity)
            if sigma
            else 0
        )
    return metrics, (values, weights)


def combined_histograms(left, right, path):
    fig, panels = plt.subplots(1, 4, figsize=(15, 3.5))
    n_eff = min(w.sum() ** 2 / (w @ w) for _, w in (left, right))
    marginal_bins = min(80, max(8, int(np.sqrt(n_eff))))
    spot_bins = min(36, max(4, int(n_eff**0.25)))
    indices = [
        ([0], marginal_bins),
        ([1], marginal_bins),
        ([2], marginal_bins),
        ([1, 2], spot_bins),
    ]
    if n_eff < MIN_SHAPE_EFFECTIVE_RAYS:
        fig.suptitle("Sparse detector sample; distribution comparison is inconclusive")
    result = {}
    for panel, (dims, bins) in zip(panels, indices, strict=True):
        edges = []
        for i in dims:
            low = min(data[:, i].min() for data, _ in (left, right))
            high = max(data[:, i].max() for data, _ in (left, right))
            if low == high:
                low, high = low - 0.5, high + 0.5
            edges.append(np.linspace(low, high, bins + 1))
        masses = [
            np.histogramdd(data[:, dims], bins=edges, weights=w)[0] / w.sum()
            for data, w in (left, right)
        ]
        label = list(AXES)[dims[0]] if len(dims) == 1 else "spot"
        result[f"{label}_hist_total_variation"] = (
            np.abs(masses[0] - masses[1]).sum() / 2
        )
        if len(dims) == 1:
            for hist, engine in zip(masses, ENGINES, strict=True):
                panel.stairs(hist, edges[0], label=engine)
            panel.set_xlabel(AXES[label])
            panel.set_ylabel("Fraction per bin")
        else:
            difference = masses[1] - masses[0]
            vmax = max(1e-12, np.abs(difference).max())
            image = panel.pcolormesh(
                *edges, difference.T, cmap="RdBu_r", vmin=-vmax, vmax=vmax
            )
            fig.colorbar(image, ax=panel, label="Rayx − Ray-UI fraction")
            panel.set(xlabel=AXES["OX"], ylabel=AXES["OY"])
    panels[0].legend()
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return result


def scalar_comparison(left, right):
    result = {}
    flux = sorted(
        name
        for name in set(left) | set(right)
        if name.startswith(("PhotonFlux", "SourcePhotonFlux")) and name not in METRICS
    )
    for metric in (
        *METRICS,
        *flux,
        "source_rays",
        "outgoing_rows",
        "raw_intensity_fraction",
        *(f"{axis}_{suffix}" for axis in AXES for suffix in ("mean", "sigma")),
    ):
        a, b = [values.get(metric, np.nan) for values in (left, right)]
        result[f"{metric}_ray_ui"] = a
        result[f"{metric}_rayx"] = b
        result[f"{metric}_difference"] = b - a
        result[f"{metric}_ratio"] = b / a if a != 0 and np.isfinite(a) else np.nan
        se = f"{metric}_se"
        if metric == "PercentageRaysSurvived" and all(
            "transmission_interval" in m for m in (left, right)
        ):
            lo_a, hi_a = left["transmission_interval"]
            lo_b, hi_b = right["transmission_interval"]
            result[f"{metric}_difference_ci95_low"] = lo_b - hi_a
            result[f"{metric}_difference_ci95_high"] = hi_b - lo_a
            if hi_a > 0:
                result[f"{metric}_ratio_ci95_low"] = lo_b / hi_a
            if lo_a > 0:
                result[f"{metric}_ratio_ci95_high"] = hi_b / lo_a
        elif (
            se in left
            and se in right
            and min(left["effective_sample"], right["effective_sample"])
            >= MIN_SHAPE_EFFECTIVE_RAYS
        ):
            error = 1.96 * np.hypot(left[se], right[se])
            result[f"{metric}_difference_ci95_low"] = b - a - error
            result[f"{metric}_difference_ci95_high"] = b - a + error
            if metric.endswith("_sigma") and a > 0:
                ratio = b / a
                radius = 1.96 * np.hypot(right[se], ratio * left[se]) / a
                result[f"{metric}_ratio_ci95_low"] = ratio - radius
                result[f"{metric}_ratio_ci95_high"] = ratio + radius
    result["shape_sampling"] = (
        "insufficient"
        if min(left.get("effective_sample", 0), right.get("effective_sample", 0))
        < MIN_SHAPE_EFFECTIVE_RAYS
        else "intervals reported"
    )
    return result


def detector_parity(elements):
    """Classify detector shifts and ratios against the 1% relative band."""
    for row in elements:
        if row["element"] != "DetectorAtFocus":
            continue
        transmission_key = "PercentageRaysSurvived"
        flux_metrics = [
            key.removesuffix("_ratio")
            for key, value in row.items()
            if key.startswith("PhotonFlux")
            and key.endswith("_ratio")
            and np.isfinite(value)
        ]
        for metric in (
            transmission_key,
            "EN_sigma",
            "OX_sigma",
            "OY_sigma",
            "OX_mean",
            "OY_mean",
            *flux_metrics,
        ):
            ratio = row[f"{metric}_ratio"]
            low = row.get(f"{metric}_ratio_ci95_low", np.nan)
            high = row.get(f"{metric}_ratio_ci95_high", np.nan)
            scale = "Ray-UI metric"
            if metric in ("OX_mean", "OY_mean"):
                axis, _ = metric.split("_")
                width = row[f"{axis}_sigma_ray_ui"]
                scale = "Ray-UI focus RMS width"
                if width > 0:
                    ratio = 1 + row[f"{metric}_difference"] / width
                    low = 1 + row.get(f"{metric}_difference_ci95_low", np.nan) / width
                    high = 1 + row.get(f"{metric}_difference_ci95_high", np.nan) / width
                else:
                    ratio = np.nan
            if metric in flux_metrics and row[transmission_key + "_ratio"] > 0:
                # Final photon flux is the transmission times the per-trace
                # source flux. The latter is fixed within a frozen point.
                factor = ratio / row[transmission_key + "_ratio"]
                low = factor * row.get(transmission_key + "_ratio_ci95_low", np.nan)
                high = factor * row.get(transmission_key + "_ratio_ci95_high", np.nan)
            if high < 1 - PARITY_TOLERANCE or low > 1 + PARITY_TOLERANCE:
                verdict = "outside 1%"
            elif not np.isfinite(ratio):
                verdict = "undefined"
            elif not (np.isfinite(low) and np.isfinite(high)):
                verdict = "inconclusive"
            elif low >= 1 - PARITY_TOLERANCE and high <= 1 + PARITY_TOLERANCE:
                verdict = "within 1%"
            else:
                verdict = "inconclusive"
            yield {
                **{key: row[key] for key in ("script", "scan", "index", "params")},
                "metric": metric,
                "ray_ui": row[f"{metric}_ray_ui"],
                "rayx": row[f"{metric}_rayx"],
                "relative_to": scale,
                "relative_difference_pct": 100 * (ratio - 1),
                "relative_ci95_low_pct": 100 * (low - 1),
                "relative_ci95_high_pct": 100 * (high - 1),
                "verdict": verdict,
            }


def resolved_geometry(folder, scan):
    (path,) = (folder / ("RAYPy_Simulation_" + scan["name"]) / "round_0").glob(
        "0_*.rml"
    )
    tree = ET.parse(path)
    result = {}
    scalars = (
        "cFactor",
        "deviationAngle",
        "grazingAlpha",
        "grazingBeta",
        "grazingIncAngle",
        "distancePreceding",
        "orderDiffraction",
        "designEnergyMounting",
    )
    for obj in tree.findall(".//object"):
        params = {p.get("id"): p for p in obj.findall("param")}
        mount = params.get("systemMount")
        if mount is None or mount.text != "1":
            continue
        result[obj.get("name")] = {
            **{name: float(params[name].text) for name in scalars if name in params},
            **{
                f"{name}_{xyz}": float(params[name].findtext(xyz))
                for name in (
                    "worldPosition",
                    "worldXdirection",
                    "worldYdirection",
                    "worldZdirection",
                )
                if name in params
                for xyz in ("x", "y", "z")
            },
        }
    return result


def collect(folder, scan, undulator):
    sim = folder / ("RAYPy_Simulation_" + scan["name"])
    round_dir = sim / "round_0"
    (rml,) = round_dir.glob("0_*.rml")
    tree = ET.parse(rml)
    nrays = tree.find(".//tracing/param[@id='numberRays']")
    if nrays is None:
        nrays = tree.find(".//object/param[@id='numberRays']")
    source_rays = float(nrays.text)
    result = {}
    for raw in round_dir.glob("0_*RawRaysOutgoing.csv"):
        element = raw.name[2 : -len("-RawRaysOutgoing.csv")]
        data = pd.read_csv(sim / f"{element}_RawRaysOutgoing.csv").iloc[0]
        metrics = {name: data.get(name, np.nan) for name in METRICS}
        metrics.update(
            {name: data[name] for name in data.index if name.startswith("PhotonFlux")}
        )
        if undulator is not None:
            energy = data["PhotonEnergy"]
            for harmonic in range(1, len(undulator.columns), 2):
                column = f"SourcePhotonFlux{harmonic}"
                metrics[column] = PostProcess()._calculate_flux_undulator_table(
                    energy, 100, undulator, harmonic
                )
                flux = f"PhotonFlux{harmonic}"
                if metrics["PercentageRaysSurvived"] == 0 and np.isfinite(
                    metrics[column]
                ):
                    metrics[flux] = 0.0
        stats, distribution = summarize(
            raw, element, source_rays, metrics["PercentageRaysSurvived"]
        )
        result[element] = (
            {"source_rays": source_rays, **metrics, **stats},
            distribution,
        )
    return result


def scan_trends(elements, output):
    if elements.empty:
        return
    detectors = elements[elements["element"] == "DetectorAtFocus"]
    for (script, scan), rows in detectors.groupby(["script", "scan"]):

        def energy(values):
            return float(
                next(
                    value
                    for key, value in json.loads(values).items()
                    if key.endswith(".photonEnergy")
                )
            )

        rows = rows.assign(energy_eV=rows["params"].map(energy)).sort_values(
            "energy_eV"
        )
        metrics = [
            ("PercentageRaysSurvived", "Transmission (%)"),
            (
                "PhotonFlux1" if "PhotonFlux1_rayx" in rows else "PhotonFlux",
                "Photon flux (ph/s)",
            ),
            ("EN_sigma", "Energy σ (eV)"),
            ("OX_sigma", "Horizontal σ (mm)"),
            ("OY_sigma", "Vertical σ (mm)"),
            ("OY_mean", "Vertical centroid (mm)"),
        ]
        fig, panels = plt.subplots(2, 3, figsize=(11, 6), sharex=True)
        for panel, (metric, label) in zip(panels.flat, metrics, strict=True):
            for engine, suffix in (("Ray-UI", "ray_ui"), ("Rayx", "rayx")):
                panel.plot(
                    rows["energy_eV"], rows[f"{metric}_{suffix}"], ".-", label=engine
                )
            panel.set_ylabel(label)
            panel.set_xlabel("Nominal energy (eV)")
            panel.grid(alpha=0.25)
        panels.flat[0].legend()
        fig.suptitle(scan)
        fig.tight_layout()
        target = output / "scan_trends"
        target.mkdir(exist_ok=True)
        name = str(Path(script).with_suffix("")).replace("/", "__")
        fig.savefig(target / f"{name}__{scan}.png", dpi=150)
        plt.close(fig)


def compare(output):
    points = json.loads((TOP / "points.json").read_text())
    rows, elements, geometry = [], [], []
    configs = {}
    for script, scans in points.items():
        case = str(Path(script).with_suffix("")).replace("/", "__")
        for scan in scans:
            for point in scan["points"]:
                base = output / case / scan["name"] / str(point["index"])
                row = {
                    "script": script,
                    "scan": scan["name"],
                    "index": point["index"],
                    "rml": scan["rml"],
                    "params": json.dumps(point["values"]),
                }
                complete = True
                for engine in ENGINES:
                    path = base / engine / "status.json"
                    status = (
                        json.loads(path.read_text())
                        if path.exists()
                        else {"status": "pending"}
                    )
                    row.update(
                        {
                            f"{engine}_{key}": status.get(key)
                            for key in ("status", "seconds", "error")
                        }
                    )
                    complete &= status["status"] == "complete"
                rows.append(row)
                if not complete:
                    continue
                try:
                    if script not in configs:
                        configs[script] = {
                            sim.simulation_name: sim
                            for _, sim, _ in load(FIXTURES, script)[script]
                        }
                    undulator = configs[script][scan["name"]].undulator_table
                    left, right = [
                        collect(base / engine, scan, undulator) for engine in ENGINES
                    ]
                    for engine in ENGINES:
                        geometry.extend(
                            {
                                "script": script,
                                "scan": scan["name"],
                                "index": point["index"],
                                "engine": engine,
                                "element": element,
                                **params,
                            }
                            for element, params in resolved_geometry(
                                base / engine, scan
                            ).items()
                        )
                    if set(left) != set(right) or not left:
                        raise ValueError(
                            f"Different or empty raw export sets: {set(left)}, {set(right)}"
                        )
                    for element in left:
                        a, dist_a = left[element]
                        b, dist_b = right[element]
                        metrics = scalar_comparison(a, b)
                        metrics.update(
                            {
                                f"{name}_{engine}": side.get(name)
                                for engine, side in zip(ENGINES, (a, b), strict=True)
                                for name in ("effective_sample", "weight_column")
                            }
                        )
                        if dist_a is not None and dist_b is not None:
                            metrics.update(
                                combined_histograms(
                                    dist_a, dist_b, base / "plots" / f"{element}.png"
                                )
                            )
                        elements.append({**row, "element": element, **metrics})
                except (ValueError, KeyError, OSError) as exc:
                    row["comparison_error"] = str(exc)
    frame = pd.DataFrame(rows)
    frame.to_csv(output / "points.csv", index=False)
    element_frame = pd.DataFrame(elements)
    element_frame.to_csv(output / "elements.csv", index=False)
    parity = pd.DataFrame(detector_parity(elements))
    parity.to_csv(output / "detector_parity.csv", index=False)
    if not parity.empty:
        parity.groupby(["script", "metric", "verdict"]).size().unstack(
            fill_value=0
        ).to_csv(output / "detector_parity_by_script.csv")
    scan_trends(element_frame, output)
    pd.DataFrame(geometry).to_csv(output / "geometry.csv", index=False)
    totals = []
    for script, group in frame.groupby("script", sort=False):
        paired = group[
            (group["ray-ui_status"] == "complete")
            & (group["rayx_status"] == "complete")
        ]
        ui = paired["ray-ui_seconds"].sum()
        rx = paired["rayx_seconds"].sum()
        totals.append(
            {
                "script": script,
                "planned": len(group),
                "paired_complete": len(paired),
                "ray_ui_successes": sum(group["ray-ui_status"] == "complete"),
                "rayx_successes": sum(group["rayx_status"] == "complete"),
                "ray_ui_paired_seconds": ui,
                "rayx_paired_seconds": rx,
                "paired_speedup": ui / rx if rx else np.nan,
            }
        )
    pd.DataFrame(totals).to_csv(output / "runtime.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    compare(parser.parse_args().output)
