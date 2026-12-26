"""Small independent CDR checks. Use separate invocations for each engine."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import traceback

from cases import FIXTURES, TOP


def prepare(root, rays):
    from workload import load, distinct_points
    from raypyng.rml import RMLFile
    from io import StringIO

    frozen = json.loads((TOP / "points.json").read_text())
    manifest = []
    for script, configs in load(FIXTURES).items():
        for number, (_, sim, _) in enumerate(configs):
            scan = frozen[script][number]
            points = distinct_points(sim)
            energies = {}
            for entry in scan["points"]:
                i = entry["index"]
                point = points[i]
                energy = next(
                    float(v) for p, v in point.items() if p["id"] == "photonEnergy"
                )
                energies.setdefault(energy, i)
            values = sorted(energies)
            for energy in sorted({values[0], values[len(values) // 2], values[-1]}):
                i = energies[energy]
                doc = RMLFile(template=StringIO(sim.rml.xml()))
                objects = {o["name"]: o for o in doc.beamline.objects()}
                for param, value in points[i].items():
                    target = objects[param._parent["name"]]._find_parameter(param["id"])
                    sim.sp._write_value_to_param(target, value)
                doc.sources()[0].numberRays.cdata = str(rays)
                folder = root / f"{len(manifest):03}"
                folder.mkdir(parents=True, exist_ok=False)
                doc.write(str(folder / "authored.rml"))
                manifest.append(
                    dict(
                        script=script,
                        scan=scan["name"],
                        index=i,
                        energy=energy,
                        rays=rays,
                        exports=[e["name"] for d in sim.exports for e in d],
                        folder=folder.name,
                    )
                )
    (root / "cases.json").write_text(json.dumps(manifest, indent=2))
    print(len(manifest), "CDR points")


def reference(root, jobs):
    from raypyng.runner import RayUIAPI, RayUIRunner
    from raypyng.rml import RMLFile

    app = Path.home() / "Applications/Ray-UI"
    binary = app / "Ray-UI.app/Contents/MacOS/Ray-UI"
    (root / "development.sha256").write_text(
        hashlib.sha256(binary.read_bytes()).hexdigest()
    )
    runner = RayUIRunner(ray_path=str(app), hide=True)
    try:
        runner.run()
        api = RayUIAPI(runner)
        for job in jobs:
            folder = root / job["folder"]
            dest = folder / "development"
            dest.mkdir(exist_ok=True)
            path = dest / "input.rml"
            shutil.copyfile(folder / "authored.rml", path)
            try:
                if not api.load(str(path)):
                    raise RuntimeError("reference load failed")
                # Legacy RMLs can retain the design-energy premirror frame on
                # load. Trigger a real energy edit in development before tracing.
                (source,) = RMLFile(str(path)).sources()
                energy = float(source.photonEnergy.cdata)
                if energy != job["energy"]:
                    raise ValueError(f"Unexpected source energy {energy}")
                api.setparam(source["name"], "photonEnergy", energy + 1.0)
                api.setparam(source["name"], "photonEnergy", energy)
                if not api.trace(analyze=False):
                    raise RuntimeError("reference trace failed")
                if not api.save(str(dest / "resolved.rml")):
                    raise RuntimeError("reference save failed")
                for name in job["exports"]:
                    if not api.export(name, "RawRaysOutgoing", str(dest), "ui_"):
                        raise RuntimeError(f"export failed for {name}")
                (dest / "error.txt").unlink(missing_ok=True)
                print(folder.name, job["scan"], job["energy"], flush=True)
            except Exception:
                (dest / "error.txt").write_text(traceback.format_exc())
                traceback.print_exc()
    finally:
        runner.kill()


def candidate(root, jobs, output):
    import rayx
    from raypyng.rml import RMLFile
    from raypyng.pgm import update_pgms
    from raypyng.rayx_runner import RayXAPI

    info = rayx.get_info()
    info["sha256"] = hashlib.sha256(Path(info["cpp_module"]).read_bytes()).hexdigest()
    (root / f"{output}.json").write_text(json.dumps(info, indent=2))
    for job in jobs:
        folder = root / job["folder"]
        dest = folder / output
        dest.mkdir(exist_ok=True)
        path = dest / "resolved.rml"
        try:
            if output == "baseline":
                doc = RMLFile(str(folder / "authored.rml"))
                update_pgms(doc)
                doc.write(str(path))
            else:
                path.write_text(rayx.resolve_rml(str(folder / "authored.rml")))
            api = RayXAPI(seed=8675309 + job["index"])
            api.load(str(path))
            api.trace()
            for name in job["exports"]:
                api.outgoing(name).to_csv(dest / f"{name}.csv", index=False)
            (dest / "error.txt").unlink(missing_ok=True)
            print(folder.name, job["scan"], job["energy"], flush=True)
        except Exception:
            (dest / "error.txt").write_text(traceback.format_exc())
            traceback.print_exc()


def worker(root, jobs, seed=8675309):
    """Exercise the default point preparation, GraxPy and tracing with Ray-UI blocked."""
    import logging
    from unittest.mock import patch
    import pandas as pd
    from cases import cdr_curve
    from workload import load
    from raypyng.simulate import Simulate, run_rml_func_rayx
    import rayx

    scans = json.loads((TOP / "points.json").read_text())
    curves = {
        (script, scans[script][i]["name"]): sim.efficiency
        for script, configs in load(FIXTURES).items()
        for i, (_, sim, _) in enumerate(configs)
    }
    info = rayx.get_info()
    info["sha256"] = hashlib.sha256(Path(info["cpp_module"]).read_bytes()).hexdigest()
    info["base_seed"] = seed
    (root / "worker.json").write_text(json.dumps(info, indent=2))
    with patch(
        "raypyng.runner.RayUIRunner.run", side_effect=AssertionError("Ray-UI launch")
    ) as launch:
        for job in jobs:
            folder = root / job["folder"]
            dest = folder / "worker"
            results = dest / "round_0"
            results.mkdir(parents=True, exist_ok=True)
            try:
                sim = Simulate(
                    str(folder / "authored.rml"),
                    engine="rayx",
                    rayx_seed=seed + job["index"],
                )
                sim.sim_path = str(dest)
                sim.simulation_name = "sample"
                sim.logger = logging.getLogger(__name__)
                sim.raypyng_analysis = False
                sim.remove_rawrays = False
                sim.overwrite_rml = True
                objects = {o["name"]: o for o in sim.rml.beamline.objects()}
                sim.exports = [
                    {objects[n]: ["RawRaysOutgoing"]} for n in job["exports"]
                ]
                curve = curves[job["script"], job["scan"]]
                if curve is not None:
                    (grating,) = [
                        n for n, o in objects.items() if "grating" in o["type"].lower()
                    ]
                    sim.grating_efficiency_overrides = {
                        grating: cdr_curve(curve, job["energy"])
                    }
                params = sim._prepare_point({}, 0, 0)
                _, path = run_rml_func_rayx(params)
                shutil.copyfile(path, dest / "resolved.rml")
                for name in job["exports"]:
                    pd.read_csv(
                        results / f"0_{name}-RawRaysOutgoing.csv", skiprows=1, sep="\t"
                    ).to_csv(dest / f"{name}.csv", index=False)
                (dest / "error.txt").unlink(missing_ok=True)
                print(folder.name, job["scan"], job["energy"], flush=True)
            except Exception:
                (dest / "error.txt").write_text(traceback.format_exc())
                traceback.print_exc()
            launch.assert_not_called()


def poses(path):
    import xml.etree.ElementTree as ET
    import numpy as np

    keys = ["worldPosition", "worldXdirection", "worldYdirection", "worldZdirection"]
    return {
        o.attrib["name"]: np.array(
            [
                [float(o.find(f".//param[@id='{key}']/{axis}").text) for axis in "xyz"]
                for key in keys
            ]
        )
        for o in ET.parse(path).iter("object")
    }


def shape_screen(ui, rx, name, record):
    """Approximate pointwise 95% intervals for independent weighted ray samples."""
    import numpy as np

    def moments(values, weights):
        p = weights / weights.sum()
        mean = p @ values
        residual = values - mean
        sigma = np.sqrt(p @ (residual**2))
        mean_se = np.linalg.norm(p * residual)
        width_se = (
            np.linalg.norm(p * (residual**2 - sigma**2)) / (2 * sigma) if sigma else 0
        )
        return mean, sigma, mean_se, width_se

    record["shape"] = "inconclusive"
    weights = rx[name + "_W"].to_numpy()
    if ui.empty or rx.empty or weights.sum() <= 0:
        return
    effective = min(len(ui), weights.sum() ** 2 / (weights @ weights))
    record["min_effective"] = effective
    outside = []
    inside = 0
    for key in ["OX", "OY", "DX", "DY", "EN"]:
        column = name + "_" + key
        a, sa, ea, wa = moments(ui[column].to_numpy(), np.ones(len(ui)))
        b, sb, eb, wb = moments(rx[column].to_numpy(), weights)
        if sa <= np.finfo(float).eps * max(1, abs(a)) * 10:
            continue
        for metric, diff, se in [
            ("offset_sigma", b - a, np.hypot(ea, eb)),
            ("width_delta", sb - sa, np.hypot(wa, wb)),
        ]:
            label = key + "_" + metric
            record[label] = diff / sa
            record[label + "_95_halfwidth"] = 1.96 * se / sa
            if effective >= 30:
                if abs(diff) - 1.96 * se > 0.02 * sa:
                    outside.append(label)
                if abs(diff) + 1.96 * se <= 0.02 * sa:
                    inside += 1
    if outside:
        record["shape"] = "outside"
        record["outside_metrics"] = " ".join(outside)
    elif inside == 10:
        record["shape"] = "within"


def transmission_screen(dest, ui, rx, name, n, record):
    """Compare focus survival with automatic GraxPy corrections when applicable."""
    import numpy as np
    import pandas as pd

    if name != "DetectorAtFocus":
        return
    base = dest / "round_0"
    if (base / "0_sample.grating-overrides.csv").exists():
        # Raw development output does not include producer post-processing.
        record["transmission"] = "external curve"
        return
    csv = base / "0_sample_graxpy_efficiency.csv"
    factor = pd.read_csv(csv).efficiency_p.prod() if csv.exists() else 1.0
    w = rx[name + "_W"].to_numpy() * factor
    a = len(ui) / n
    b = w.sum() / n
    record.update(ui_fraction=a, native_fraction=b, transmission="inconclusive")
    if len(ui) < 30 or not w.any() or w.sum() ** 2 / (w @ w) < 30:
        return
    # Zero contributions from lost rays are included in the sampling variance.
    se = np.sqrt((a * (1 - a) + max(0, (w @ w) / n - b * b)) / (n - 1))
    record["transmission_95_halfwidth"] = 1.96 * se
    if abs(b - a) - 1.96 * se > 0.02 * a:
        record["transmission"] = "outside"
    elif abs(b - a) + 1.96 * se <= 0.02 * a:
        record["transmission"] = "within"


def report(root, jobs):
    """Screen poses and exported rays. Counts are diagnostic, not flux."""
    import numpy as np
    import pandas as pd

    rows = []
    for job in jobs:
        folder = root / job["folder"]
        dest = folder / "worker"
        ref = folder / "development"
        row = dict(scan=job["scan"], energy_eV=job["energy"])
        if (ref / "error.txt").exists():
            raise RuntimeError((ref / "error.txt").read_text())
        if (dest / "error.txt").exists():
            rows.append(
                dict(
                    row,
                    status=(dest / "error.txt").read_text().strip().splitlines()[-1],
                )
            )
            continue
        a, b = poses(dest / "resolved.rml"), poses(ref / "resolved.rml")
        if a.keys() != b.keys() or not a:
            raise ValueError(f"Object mismatch in {folder}")
        delta = np.array([np.linalg.norm(a[n] - b[n], axis=1) for n in a])
        pos, axis = delta[:, 0].max(), delta[:, 1:].max()
        row.update(
            status="pose pass" if pos <= 1e-6 and axis <= 1e-9 else "pose mismatch",
            max_mm=pos,
            max_axis=axis,
        )
        for name in job["exports"]:
            ui = pd.read_csv(
                ref / f"ui_{name}-RawRaysOutgoing.csv", sep="\t", skiprows=[0, 2]
            )
            rx = pd.read_csv(dest / f"{name}.csv")
            record = dict(row, export=name, ui_rows=len(ui), native_rows=len(rx))
            rows.append(record)
            shape_screen(ui, rx, name, record)
            transmission_screen(dest, ui, rx, name, job["rays"], record)
    pd.DataFrame(rows).to_csv(root / "cdr_smoke.csv", index=False, float_format="%.8g")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=["prepare", "reference", "baseline", "native", "worker", "report"],
    )
    parser.add_argument("root", type=Path)
    parser.add_argument("--rays", type=int, default=20000)
    parser.add_argument(
        "--seed", type=int, default=8675309, help="RAYX worker base seed"
    )
    args = parser.parse_args()
    root = args.root.resolve()
    if args.mode == "prepare":
        prepare(root, args.rays)
    elif args.mode == "worker":
        worker(root, json.loads((root / "cases.json").read_text()), args.seed)
    elif args.mode == "report":
        report(root, json.loads((root / "cases.json").read_text()))
    elif args.mode == "reference":
        reference(root, json.loads((root / "cases.json").read_text()))
    else:
        candidate(root, json.loads((root / "cases.json").read_text()), args.mode)
