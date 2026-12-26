"""Read-only comparison of normal RayUI CDR exports and matching RayX scans."""

import argparse
import csv
from urllib.parse import quote
from pathlib import Path
import re

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def read(path):
    frame = pd.read_csv(path, index_col="Simulation Number").sort_index()
    if not frame.index.is_unique:
        raise ValueError(f"Duplicate simulation numbers in {path}")
    count = next(c for c in frame if c.endswith(".numberRays"))
    frame["EquivalentRaysSurvived"] = frame.PercentageRaysSurvived * frame[count] / 100
    frame["ResolvingPower"] = frame.PhotonEnergy / frame.Bandwidth.replace(0, np.nan)
    return frame


def aligned(reference, other, scan):
    return reference.index.equals(other.index) and all(
        c in other
        and np.allclose(reference[c], other[c], rtol=1e-10, atol=1e-12, equal_nan=True)
        for c in scan
    )


def match_subset(frames):
    """Match reduced replays by complete scan keys, never by row number."""
    ui, trial = frames["RayUI"], frames["RayX"]
    scan = [c for c in ui if "." in c]
    if not all(c in trial for c in scan):
        raise ValueError("Missing replay settings")
    # A reference may revisit a setting at a scan boundary. Use its first
    # occurrence consistently for both the live and saved reference.
    reference = ui[scan].drop_duplicates()
    coordinates = reference.to_numpy(dtype=float)
    positions = []
    for point in trial[scan].to_numpy(dtype=float):
        hits = np.flatnonzero(
            np.isclose(coordinates, point, rtol=1e-10, atol=1e-12, equal_nan=True).all(
                axis=1
            )
        )
        if not len(hits):
            raise ValueError("Replay contains settings outside the reference")
        if len(hits) != 1:
            raise ValueError("Ambiguous scan settings")
        positions.append(ui.index.get_loc(reference.index[hits[0]]))
    if len(set(positions)) != len(positions):
        raise ValueError("Ambiguous scan settings")
    if "Saved" in frames:
        if aligned(ui, frames["Saved"], scan):
            frames["Saved"] = frames["Saved"].iloc[positions]
        else:
            del frames["Saved"]
    frames["RayUI"] = ui.iloc[positions]
    frames["RayX"] = trial.set_axis(frames["RayUI"].index)


def summarize(x, y, energies, metric):
    finite = np.isfinite(x) & np.isfinite(y)
    # A local surface normal is zero at a planar intersection. Never turn
    # sub-picometre roundoff into a relative beam-size error.
    floor = 1e-12 if metric.endswith("FocusFWHM") else 0
    mismatch = finite & ((x.abs() <= floor) != (y.abs() <= floor))
    use = finite & (x > floor)
    delta = (100 * (y[use] / x[use] - 1)).to_numpy()
    result = dict(
        paired=len(delta),
        missing=int((x.notna() ^ y.notna()).sum()),
        zero_mismatch=int(mismatch.sum()),
        screen="INCONCLUSIVE",
    )
    if len(delta):
        result.update(
            bias_pct=np.median(delta),
            median_abs_pct=np.median(abs(delta)),
            p95_abs_pct=np.percentile(abs(delta), 95),
            worst_eV=energies[use].iloc[np.argmax(abs(delta))],
        )
        if len(delta) >= 5:
            # Keep opposing trends visible even when the overall bias cancels.
            bands = np.array_split(delta, min(3, len(delta) // 5))
            worst = max(abs(np.median(band)) for band in bands)
            result["max_band_bias_pct"] = worst
            result["screen"] = (
                "within 1%" if worst <= 1 else "within 5%" if worst <= 5 else "review"
            )
    elif finite.any() and floor and not mismatch.any():
        result["screen"] = "both negligible"
    if mismatch.any() or result["missing"]:
        result["screen"] = "review"
    return result


def compare(case, element, frames, dest, plot):
    ui = frames["RayUI"]
    scan = [c for c in ui if "." in c]
    energy = next(c for c in scan if c.endswith(".photonEnergy"))
    for name, frame in list(frames.items()):
        if not aligned(ui, frame, scan):
            if name == "Saved":
                del frames[name]
                continue
            raise ValueError(f"Scan mismatch: {case} {element}")
        wrong = frame.PhotonEnergy.notna() & ~np.isclose(
            frame.PhotonEnergy, frame[energy], rtol=0.005
        )
        if wrong.any():
            raise ValueError(
                f"Analyzed energy mismatch: {case} {element} {name} {list(frame.index[wrong])}"
            )
    facets = [
        c for c in scan if c != energy and ui.groupby(energy)[c].nunique().max() > 1
    ]
    groups = ui.groupby(facets, dropna=False) if facets else [((), ui)]
    flux = [c for c in ui if re.fullmatch(r"PhotonFlux\d*", c)]
    panels = [
        ("Flux (photons/s)", flux),
        ("Bandwidth (eV)", ["Bandwidth"]),
        ("Resolving power", ["ResolvingPower"]),
        ("Horizontal FWHM (mm)", ["HorizontalFocusFWHM"]),
        ("Vertical FWHM (mm)", ["VerticalFocusFWHM"]),
        ("Equivalent survivors", ["EquivalentRaysSurvived"]),
    ]
    metrics = [m for _, fields in panels for m in fields] + [
        "PercentageRaysSurvived",
        "NumberRaysSurvived",
        "HorizontalDivergenceFWHM",
        "VerticalDivergenceFWHM",
    ]
    for number, (_, group) in enumerate(groups):
        settings = ", ".join(f"{c}={group[c].iloc[0]}" for c in facets)
        ids = group.sort_values(energy).index
        energies = ui.loc[ids, energy]
        for left, right in [("RayUI", "RayX"), ("Saved", "RayUI")]:
            if left not in frames:
                continue
            for metric in metrics:
                if metric in frames[left] and metric in frames[right]:
                    yield dict(
                        case=case,
                        element=element,
                        settings=settings,
                        comparison=f"{right}/{left}",
                        metric=metric,
                        **summarize(
                            frames[left].loc[ids, metric],
                            frames[right].loc[ids, metric],
                            energies,
                            metric,
                        ),
                    )
        if plot:
            fig, axes = plt.subplots(2, 3, figsize=(14, 7), layout="constrained")
            for ax, (label, fields) in zip(axes.flat, panels, strict=True):
                for name, style, color in [
                    ("Saved", "-", "#323943"),
                    ("RayUI", "--", "#b44b20"),
                    ("RayX", ":", "#07818b"),
                ]:
                    if name in frames:
                        for i, field in enumerate(fields):
                            if field in frames[name]:
                                ax.plot(
                                    energies,
                                    frames[name].loc[ids, field],
                                    style,
                                    color=color,
                                    label=name if not i else None,
                                )
                ax.set(xlabel="Scan energy (eV)", ylabel=label)
                ax.grid(alpha=0.2)
            axes[0, 0].legend()
            fig.suptitle(f"{case} · {element} · {settings}")
            path = dest / "plots" / case / f"{element}-{number}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(path, dpi=115)
            plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--plots", action="store_true")
    parser.add_argument(
        "--replay",
        type=Path,
        action="append",
        default=[],
        help="Directory containing local replacement RAYPy_Simulation_* scans",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "output/normal-rayui/baseline",
    )
    parser.add_argument(
        "--require-replay",
        action="store_true",
        help="Reject fallback to original RayX scans",
    )
    args = parser.parse_args()
    root = args.root.resolve()
    dest = args.output.resolve()
    if dest.is_relative_to(root):
        parser.error("Choose output outside the read-only beamline repository")
    dest.mkdir(parents=True, exist_ok=True)
    rows = []
    coverage = []
    with (
        root / "CDR Figures/engine comparison/normal-rayui/parity_inputs.csv"
    ).open() as stream:
        for record in csv.DictReader(stream):
            case = record["case"]
            ref = root / record["rayui"]
            trial = root / record["rayx_run"] / ref.name
            replacements = [
                p if p.name == ref.name else p / ref.name
                for p in args.replay
                if (p.name == ref.name and p.is_dir()) or (p / ref.name).is_dir()
            ]
            if len(replacements) > 1:
                raise ValueError(f"Multiple replays for {case}")
            if args.require_replay and not replacements:
                raise ValueError(f"No replay for {case}")
            if replacements:
                trial = replacements[0]
            exports = sorted(ref.glob("*_RawRaysOutgoing.csv"))
            if not exports:
                raise ValueError(f"No reference exports for {case}")
            for file in exports:
                element = file.name.removesuffix("_RawRaysOutgoing.csv")
                files = {
                    "RayUI": file,
                    "RayX": trial / file.name,
                    "Saved": root / record["saved"] / file.name,
                }
                frames = {name: read(p) for name, p in files.items() if p.exists()}
                item = dict(
                    case=case,
                    element=element,
                    reference_points=len(frames["RayUI"]),
                    points=len(frames.get("RayX", [])),
                    source="replay" if replacements else "original",
                    status="missing RayX",
                )
                coverage.append(item)
                if "RayX" not in frames:
                    continue
                try:
                    if replacements:
                        match_subset(frames)
                    values = list(compare(case, element, frames, dest, args.plots))
                except ValueError as exc:
                    item["status"] = str(exc)
                    continue
                rows.extend(values)
                item["status"] = (
                    "matched" if "Saved" in frames else "matched engines only"
                )
    pd.DataFrame(coverage).to_csv(dest / "coverage.csv", index=False)
    pd.DataFrame(rows).to_csv(dest / "metrics.csv", index=False)
    print(pd.DataFrame(coverage).groupby("status").case.nunique())
    if args.plots:
        lines = [
            "# Normal RayUI and RayX comparisons",
            "",
            "Each plot uses matched scan settings. The last panel shows source count times transmission. See [coverage](coverage.csv) for reduced grids and [metrics](metrics.csv) for the numerical comparisons.",
            "",
            "The 1% and 5% screens use median bias across up to three consecutive energy bands with at least five pairs each. Review the 95th percentile and zero mismatches too. One round cannot establish statistical equivalence.",
            "",
        ]
        for item in coverage:
            case, element = item["case"], item["element"]
            if not item["status"].startswith("matched"):
                lines.append(f"- {case} · {element} · {item['status']}")
                continue
            plots = sorted((dest / "plots" / case).glob(f"{element}-*.png"))
            links = " · ".join(
                f"[{n + 1}]({quote(str(path.relative_to(dest)))})"
                for n, path in enumerate(plots)
            )
            lines.append(
                f"- {case} · {element} · {item['points']}/{item['reference_points']} points · {links}"
            )
        (dest / "index.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
