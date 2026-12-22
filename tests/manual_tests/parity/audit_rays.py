"""Audit per-stage ray identities and losses on a prepared beamline."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from raypyng.rayx_runner import RayXAPI


def rayx_audit(rml, output, seed, exports=()):
    api = RayXAPI(seed=seed, prepared=True)
    api.load(rml)
    api.trace()
    events = api._rays_df
    names = [obj.name for obj in [*api._beamline.sources, *api._beamline.elements]]
    source_count = len(api._beamline.sources)
    if source_count != 1:
        raise ValueError("This sequential CDR audit requires exactly one source")

    previous = None
    samples = {}
    counts = []
    for index, name in enumerate(names):
        hits = events.loc[events["object_id"] == index]
        raw = api.outgoing(name)
        paths = raw[f"{name}_RN"].to_numpy()
        recorded = hits["path_id"].unique()
        terminal = hits.loc[~hits["event_type"].isin([1, 2])]
        missing = np.setdiff1d(previous, recorded) if previous is not None else []
        unexpected = np.setdiff1d(recorded, previous) if previous is not None else []
        if len(missing):
            samples.setdefault(int(missing[0]), f"no event at {name}")
        for event, rows in terminal.groupby("event_type"):
            samples.setdefault(int(rows["path_id"].iloc[0]), f"event {event} at {name}")
        counts.append(
            {
                "element": name,
                "previous_outgoing_paths": len(previous)
                if previous is not None
                else None,
                "recorded_paths": len(recorded),
                "duplicate_records": len(hits) - len(recorded),
                "absorbed": int((terminal["event_type"] == 4).sum()),
                "beyond_horizon": int((terminal["event_type"] == 5).sum()),
                "other_terminal": int((~terminal["event_type"].isin([4, 5])).sum()),
                "no_event_after_previous_stage": len(missing),
                "unexpected_paths": len(unexpected),
                "outgoing_paths": len(paths),
                "zero_weight_outgoing": int((raw[f"{name}_W"] == 0).sum()),
                "outgoing_weight": raw[f"{name}_W"].sum(),
            }
        )
        previous = paths
    if len(previous):
        samples.setdefault(int(previous[0]), "reached final element")
    output.mkdir(parents=True, exist_ok=True)
    (output / "trace.json").write_text(
        json.dumps(
            {
                "prepared_rml": str(rml.resolve()),
                "rml_sha256": hashlib.sha256(rml.read_bytes()).hexdigest(),
                "rayx_seed": seed,
                "device": "CPU",
                "sequential": True,
            },
            indent=2,
        )
        + "\n"
    )
    pd.DataFrame(counts).to_csv(output / "rayx-stages.csv", index=False)
    sample_events = events.loc[
        events["path_id"].isin(samples),
        ["path_id", "path_event_id", "object_id", "event_type", "energy"],
    ].copy()
    sample_events["element"] = sample_events["object_id"].map(dict(enumerate(names)))
    sample_events["selected_because"] = sample_events["path_id"].map(samples)
    sample_events.sort_values(["path_id", "path_event_id"]).to_csv(
        output / "rayx-example-paths.csv", index=False
    )
    for name in exports:
        api.export(name, "RawRaysOutgoing", output, "0_")
    return names


def rayui_audit(exports, names, output):
    rows = []
    previous = None
    last_name = None
    for name in names:
        export = exports / f"0_{name}-RawRaysOutgoing.csv"
        if not export.is_file():
            continue
        column = f"{name}_RN"
        raw = pd.read_csv(export, sep="\t", skiprows=1, comment="#", usecols=[column])
        paths = raw[column].unique()
        rows.append(
            {
                "element": name,
                "previous_export": last_name,
                "rows": len(raw),
                "outgoing_paths": len(paths),
                "previous_outgoing_paths": len(previous)
                if previous is not None
                else None,
                "absent_since_previous_export": len(np.setdiff1d(previous, paths))
                if previous is not None
                else None,
                "unexpected_paths": len(np.setdiff1d(paths, previous))
                if previous is not None
                else None,
            }
        )
        previous = paths
        last_name = name
    pd.DataFrame(rows).to_csv(output / "rayui-stages.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared_rml", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rayui-round", type=Path)
    parser.add_argument("--export", action="append", default=[], metavar="ELEMENT")
    args = parser.parse_args()
    element_order = rayx_audit(args.prepared_rml, args.output, args.seed, args.export)
    if args.rayui_round is not None:
        rayui_audit(args.rayui_round, element_order, args.output)
