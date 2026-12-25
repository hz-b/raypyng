"""Freeze and execute CDR regression points through RayPyNG's public run path."""

import argparse
import contextlib
import csv
import hashlib
from importlib import metadata
import json
import logging
import multiprocessing
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import traceback

from cases import FIXTURES, TOP, cdr_curve
from workload import distinct_points, frozen_selection, load, parameter_name


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def describe(arguments, sim, run_args):
    elements = list(sim.rml.beamline.objects())
    fields = (
        "photonEnergy",
        "energySpread",
        "energySpreadUnit",
        "numberRays",
        "linearPol_0",
        "linearPol_45",
        "circularPol",
        "sigmaType",
        "lineDensity",
        "lineSpacing",
        "lineProfile",
        "surfaceCoating",
        "materialSubstrate",
        "materialCoating1",
        "materialCoating2",
        "reflectivityType",
        "gratingEfficiency",
        "fullEfficiency",
        "systemMount",
        "cFactor",
        "orderDiffraction",
        "designEnergyMounting",
        "lineDirection",
    )
    return {
        "name": sim.simulation_name,
        "arguments": arguments,
        "rml": str(Path(sim.rml.template).resolve().relative_to(FIXTURES)),
        "original_rounds": sim.repeat,
        "original_run": run_args,
        "native_analysis": sim.analyze,
        "python_analysis": sim.raypyng_analysis,
        "exports": [
            {obj["name"]: types}
            for export in sim.exports
            for obj, types in export.items()
        ],
        "efficiency_table_rows": None
        if sim.efficiency is None
        else len(sim.efficiency),
        "undulator_table_rows": None
        if sim.undulator_table is None
        else len(sim.undulator_table),
        "elements": [
            {
                "name": el["name"],
                "type": el["type"],
                "settings": {
                    key: {
                        "value": str(getattr(el, key).cdata),
                        "attributes": getattr(el, key).attributes().original(),
                    }
                    for key in fields
                    if hasattr(el, key)
                },
            }
            for el in elements
        ],
    }


def plan(configs):
    result = {}
    for script, items in configs.items():
        selections = frozen_selection(items)
        subscans = []
        for (arguments, sim, run_args), indices in zip(items, selections, strict=True):
            points = distinct_points(sim)
            info = describe(arguments, sim, run_args)
            info["original_distinct_points"] = len(points)
            info["points"] = [
                {
                    "index": i,
                    "values": {parameter_name(p): str(v) for p, v in points[i].items()},
                }
                for i in indices
            ]
            subscans.append(info)
        result[script] = subscans
    return result


def grating_control(sim, mode):
    """Match native scalar grating loss against GraxPy or run an ideal grating control."""
    for el in sim.rml.beamline.objects():
        if "grating" not in el["type"].casefold():
            continue
        if mode == "ideal-grating":
            # Geometry control keeps mirror loss settings; remove both grating models
            # and any user throughput curve to isolate geometry at the grating.
            for field in ("gratingEfficiency", "fullEfficiency"):
                if hasattr(el, field):
                    param = getattr(el, field)
                    param.cdata = "0"
                    param._attributes["comment"] = "off"
            if hasattr(el, "reflectivityType"):
                el.reflectivity_enabled = False
            if hasattr(el, "surfaceCoating"):
                el.surfaceCoating.cdata = "0"
                el.surfaceCoating._attributes["comment"] = "No coating"
        if mode == "native-vs-grax" and sim.efficiency is None:
            # Keep profile and material enabled through native RML preparation.
            # The Rayx tracer handles diffraction geometry and GraxPy adds loss.
            if hasattr(el, "gratingEfficiency"):
                el.gratingEfficiency.enabled = "T"
                el.gratingEfficiency.cdata = "1"
            if hasattr(el, "fullEfficiency"):
                el.fullEfficiency.cdata = "0"
                el.fullEfficiency._attributes["comment"] = "off"
            if hasattr(el, "reflectivityType"):
                el.reflectivity_enabled = True


def run_point(sim, point, folder, args, index):
    folder.mkdir(parents=True, exist_ok=True)
    sim._engine = args.engine
    sim.ray_path = str(args.ray_path)
    sim.rayx_seed = 8675309 + index
    sim.repeat = 1
    sim.path = str(folder)
    sim.graxpy_efficiency = False if args.mode == "ideal-grating" else None
    if sim.efficiency is not None and (
        args.mode == "native-vs-grax" or (args.mode == "normal-cdr" and args.engine == "rayx")
    ):
        (grating,) = [
            el
            for el in sim.rml.beamline.objects()
            if "grating" in el["type"].casefold()
        ]
        # These particular producer tables are absolute grating efficiencies.
        curve = sim.efficiency
        if args.mode == "normal-cdr":
            energy = next(float(v) for p, v in point.items() if p["id"] == "photonEnergy")
            curve = cdr_curve(curve, energy)
        sim.grating_efficiency_overrides = {grating["name"]: curve}
        sim._efficiency = None
    if args.mode == "ideal-grating":
        sim._efficiency = None
    grating_control(sim, args.mode)
    sim.params = [{p: str(v)} for p, v in point.items()]
    if args.stages or args.stage:
        chosen = [
            el
            for el in sim.rml.beamline.objects()
            if args.stages or el["name"] in args.stage
        ]
        if set(args.stage) - {el["name"] for el in chosen}:
            raise ValueError(f"Unknown intermediate element in {args.stage}")
        sim.exports = [{el: ["RawRaysOutgoing"]} for el in chosen]
    # Ray-UI library use and GraxPy can initialize native threaded libraries.
    sim._select_process_pool_context = lambda: multiprocessing.get_context("spawn")
    root_logger = logging.getLogger()
    initial_handlers = set(root_logger.handlers)
    initial_level = root_logger.level
    start = time.perf_counter()
    status = {"point_index": index, "engine": args.engine, "mode": args.mode}
    with (
        (folder / "run.log").open("w") as log,
        contextlib.redirect_stdout(log),
        contextlib.redirect_stderr(log),
    ):
        try:
            sim.run(
                multiprocessing=args.workers,
                force=True,
                remove_rawrays=False,
                remove_round_folders=False,
            )
            status["status"] = "complete"
        except Exception as exc:
            traceback.print_exc()
            status.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            for handler in set(root_logger.handlers) - initial_handlers:
                root_logger.removeHandler(handler)
                handler.close()
            root_logger.setLevel(initial_level)
    status["seconds"] = time.perf_counter() - start
    write_json(folder / "status.json", status)
    print(
        f"{folder.relative_to(args.output)} {status['status']} {status['seconds']:.1f}s",
        flush=True,
    )


def environment(args):
    import grax
    import numpy
    import pandas
    import raypyng
    import rayx

    root = TOP.parents[2]
    rayx_info = rayx.get_info()
    binary = args.ray_path / "Ray-UI.app/Contents/MacOS/Ray-UI"
    return {
        "revision": subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
        ).strip(),
        "tracked_diff_sha256": hashlib.sha256(
            subprocess.check_output(
                ["git", "-C", str(root), "diff", "HEAD", "--binary"]
            )
        ).hexdigest(),
        "source_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in Path(raypyng.__file__).parent.glob("*.py")
        },
        "machine": platform.platform(),
        "python": sys.version,
        "executable": sys.executable,
        "packages": {
            key: {"version": metadata.version(key), "module": module.__file__}
            for key, module in [
                ("raypyng", raypyng),
                ("rayx", rayx),
                ("graxpy", grax),
                ("numpy", numpy),
                ("pandas", pandas),
            ]
        },
        "rayx": rayx_info,
        "rayx_extension_sha256": hashlib.sha256(
            Path(rayx_info["cpp_module"]).read_bytes()
        ).hexdigest(),
        "ray_ui_binary": str(binary),
        "ray_ui_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "workers": args.workers,
        "rayx_device": "CPU",
        "rayx_prepare": "native",
        "thread_env": {
            key: os.environ.get(key)
            for key in (
                "OMP_NUM_THREADS",
                "OPENBLAS_NUM_THREADS",
                "VECLIB_MAXIMUM_THREADS",
                "MKL_NUM_THREADS",
                "RAYON_NUM_THREADS",
            )
        },
        "cache_policy": "fresh spawned worker for each point; OS filesystem cache uncontrolled",
        "rounds": 1,
    }


def preflight_blocks(path, environment_info):
    provenance = json.loads(path.with_name("preflight.json").read_text())
    if (
        provenance["extension_sha256"] != environment_info["rayx_extension_sha256"]
        or provenance["points_sha256"]
        != hashlib.sha256((TOP / "points.json").read_bytes()).hexdigest()
    ):
        raise ValueError(
            "Preflight belongs to a different Rayx extension or frozen point list"
        )
    result = {}
    with path.open(newline="") as stream:
        for record in csv.DictReader(stream):
            reasons = []
            if record.get("source_diagnostic_error"):
                reasons.append(record["source_diagnostic_error"])
            elif min(
                int(record[key])
                for key in (
                    "position_x_finite",
                    "position_y_finite",
                    "direction_x_finite",
                    "direction_y_finite",
                    "direction_z_finite",
                )
            ) < int(record["requested_diagnostic_rays"]):
                reasons.append(
                    f"Non-finite emission from {record['source']} ({record['source_type']})"
                )
            if record["import_error"]:
                reasons.append(
                    f"Importer fails at {record['first_import_error_element']} "
                    f"({record['first_import_error_type']}): {record['import_error']}"
                )
            if reasons:
                result[record["script"], record["scan"], int(record["index"])] = (
                    ". ".join(reasons)
                )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--engine", choices=("ray-ui", "rayx"))
    parser.add_argument("--match", default="")
    parser.add_argument("--scan", default="")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--index", type=int)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--stages", action="store_true")
    parser.add_argument(
        "--stage",
        action="append",
        default=[],
        help="Export one named element; repeat to select several",
    )
    parser.add_argument(
        "--preflight", type=Path, help="Record points blocked by matching native probes"
    )
    parser.add_argument("--output", type=Path, default=TOP / "output" / "primary")
    parser.add_argument(
        "--ray-path", type=Path, default=Path.home() / "Applications/Ray-UI"
    )
    parser.add_argument(
        "--mode",
        choices=("native-vs-grax", "ideal-grating", "as-configured", "normal-cdr"),
        default="native-vs-grax",
    )
    args = parser.parse_args()
    if args.mode == "normal-cdr" and args.ray_path.name == "Ray-UI_stable":
        parser.error("normal-cdr requires --ray-path pointing to normal Ray-UI")
    args.output = args.output.resolve()
    configs = load(FIXTURES, args.match)
    if not configs:
        parser.error("--match selected no CDR script")
    selected = plan(configs)
    if args.freeze:
        if args.match:
            parser.error("--freeze requires the full workload")
        write_json(TOP / "points.json", selected)
        return
    if not args.engine:
        parser.error("--engine is required")
    frozen = json.loads((TOP / "points.json").read_text())
    for script in selected:
        if frozen[script] != selected[script]:
            raise ValueError(f"{script}: configuration drift from frozen selection")
    args.output.mkdir(parents=True, exist_ok=True)
    info = environment(args)
    blocked = preflight_blocks(args.preflight, info) if args.preflight else {}
    write_json(args.output / f"environment-{args.engine}.json", info)
    for script, items in configs.items():
        for number, (arguments, sim, _) in enumerate(items):
            scan = selected[script][number]
            if args.scan not in scan["name"]:
                continue
            template = sim.rml.xml()
            for item in scan["points"][: args.limit]:
                index = item["index"]
                if args.index is not None and index != args.index:
                    continue
                case = str(Path(script).with_suffix("")).replace("/", "__")
                folder = args.output / case / scan["name"] / str(index) / args.engine
                if (folder / "status.json").exists():
                    continue
                reason = blocked.get((script, scan["name"], index))
                if reason:
                    folder.mkdir(parents=True, exist_ok=True)
                    write_json(
                        folder / "status.json",
                        {
                            "point_index": index,
                            "engine": args.engine,
                            "mode": args.mode,
                            "status": "blocked_preflight",
                            "error": reason,
                        },
                    )
                    continue
                # Reload producer state for every point, including its non-scanned
                # geometry, analysis settings, lookup tables and original exports.
                fresh_args, fresh, _ = load(FIXTURES, script)[script][number]
                assert fresh_args == arguments and fresh.rml.xml() == template
                run_point(fresh, distinct_points(fresh)[index], folder, args, index)


if __name__ == "__main__":
    main()
