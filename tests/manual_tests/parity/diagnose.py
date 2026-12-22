"""Probe native source emission and localize RML import errors before optics."""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import rayx
from raypyng.rayx_runner import _patch_source_params

from cases import FIXTURES, TOP


def trace_source(tree, beamline, other_objects, filename, sample_rays):
    for obj in other_objects:
        beamline.remove(obj)
    nrays = tree.find(".//tracing/param[@id='numberRays']")
    if nrays is None:
        nrays = tree.find(".//object/param[@id='numberRays']")
    nrays.text = str(sample_rays)
    tree.write(filename, encoding="utf-8")
    _patch_source_params(filename, preserve_flux=True)
    beam = rayx.import_beamline(str(filename))
    trace = beam.trace(sequential=True, seed=8675309, device_type=rayx.DeviceType.Cpu)
    rays = rayx.rays_to_df(trace)
    emitted = rays.loc[rays["event_type"] == 1]
    result = {"source_rows": len(emitted)}
    for key in (
        "position_x",
        "position_y",
        "direction_x",
        "direction_y",
        "direction_z",
        "energy",
    ):
        result[f"{key}_finite"] = int(np.isfinite(emitted[key]).sum())
    return result


def import_prefixes(template, filename):
    tree = ET.parse(template)
    beamline = tree.find(".//beamline")
    objects = beamline.findall("object")
    for obj in objects:
        beamline.remove(obj)
    for position, obj in enumerate(objects):
        beamline.append(obj)
        tree.write(filename, encoding="utf-8")
        try:
            rayx.import_beamline(str(filename))
        except Exception as exc:
            return {
                "first_import_error_element": obj.get("name"),
                "first_import_error_type": obj.get("type"),
                "first_import_error_index": position,
                "import_error": f"{type(exc).__name__}: {exc}",
            }
    return {}


def run(output, sample_rays):
    dataset = json.loads((TOP / "points.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(dir=output) as temp:
        filename = Path(temp) / "probe.rml"
        for script, scans in dataset.items():
            for scan in scans:
                template = FIXTURES / scan["rml"]
                original = ET.parse(template)
                result = import_prefixes(template, filename)
                for point in scan["points"]:
                    tree = copy.deepcopy(original)
                    beamline = tree.find(".//beamline")
                    source, *optics = beamline.findall("object")
                    source_params = {p.get("id"): p for p in source.findall("param")}
                    for field, value in point["values"].items():
                        name, key = field.split(".", 1)
                        if name == source.get("name") and key in source_params:
                            source_params[key].text = value
                    summary = {
                        "script": script,
                        "scan": scan["name"],
                        "index": point["index"],
                        "rml": scan["rml"],
                        "source": source.get("name"),
                        "source_type": source.get("type"),
                        "energy_eV": source_params["photonEnergy"].text,
                        "requested_diagnostic_rays": sample_rays,
                        "first_import_error_element": None,
                        "first_import_error_type": None,
                        "first_import_error_index": None,
                        "import_error": None,
                        **result,
                    }
                    try:
                        summary.update(
                            trace_source(tree, beamline, optics, filename, sample_rays)
                        )
                    except Exception as exc:
                        summary["source_diagnostic_error"] = (
                            f"{type(exc).__name__}: {exc}"
                        )
                    rows.append(summary)
    frame = pd.DataFrame(rows)
    frame.to_csv(output / "source_and_import.csv", index=False)
    extension = Path(rayx.get_info()["cpp_module"])
    (output / "preflight.json").write_text(
        json.dumps(
            {
                "extension_sha256": hashlib.sha256(extension.read_bytes()).hexdigest(),
                "points_sha256": hashlib.sha256(
                    (TOP / "points.json").read_bytes()
                ).hexdigest(),
                "diagnostic_rays": sample_rays,
            },
            indent=2,
        )
        + "\n"
    )
    print(
        frame.groupby(["source_type", "first_import_error_type"], dropna=False).size()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=TOP / "output" / "preflight")
    parser.add_argument("--sample-rays", type=int, default=64)
    args = parser.parse_args()
    run(args.output, args.sample_rays)
