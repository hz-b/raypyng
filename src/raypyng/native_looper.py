"""Submit materialized sweep rows to Ray-UI's native Looper."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .postprocessing import PostProcess, _PointAnalysis
from .rml import GroupElement, ObjectElement
from .runner import RayUIAPI, RayUIRunner


def scan_columns(rml, params):
    """Use stable owner IDs when present and names for older beamlines."""
    columns = []
    for param in params:
        owner = param._parent
        while owner is not None and not isinstance(owner, (ObjectElement, GroupElement)):
            owner = owner._parent
        if owner is None and param["id"] == "numberRays" and param is rml.number_rays():
            owner = rml.sources()[0]
        if owner is None:
            raise ValueError(f"Unsupported native Looper target: {param.get_full_path()}")
        # RML's Python attribute access sanitizes spaces and hyphens; the
        # Looper needs the original wire names and UUIDs from the document.
        attrs = owner.attributes().original()
        param_attrs = param.attributes().original()
        column = {"elementName": attrs["name"], "parameterId": param_attrs["id"]}
        if param_attrs.get("unit"):
            column["unit"] = param_attrs["unit"]
        if isinstance(owner, GroupElement) and not attrs.get("uuid"):
            raise ValueError(f"Native Looper group {attrs['name']!r} has no UUID")
        if (
            not attrs.get("uuid")
            and sum(
                element.attributes().original().get("name") == attrs["name"]
                for element in rml.beamline.objects()
            )
            != 1
        ):
            raise ValueError(f"Native Looper needs a unique name or UUID for {attrs['name']!r}")
        if attrs.get("uuid"):
            column["target"] = {
                "ownerKind": "group" if isinstance(owner, GroupElement) else "element",
                "ownerUuid": attrs["uuid"],
                "parameterId": param_attrs["id"],
            }
        columns.append(column)
    if not all("target" in column for column in columns):
        # Version 1 accepts legacy element names, but cannot address groups.
        for column in columns:
            target = column.pop("target", {})
            if target.get("ownerKind") == "element":
                column["elementUuid"] = target["ownerUuid"]
            if target.get("ownerKind") == "group":
                raise ValueError("A native Looper scan with groups needs UUIDs for every target")
    return columns


def run_scan(sim, points, columns, rows, progress):
    first_rml = Path(points[0][0][0]).resolve()
    keys = [f"{element}:{dataset}" for element, dataset, _, _ in points[0][1]]
    # Keep outputs on the round's filesystem so publishing each file is atomic.
    with TemporaryDirectory(prefix=".rayui-scan-", dir=first_rml.parent) as stage:
        work = Path(stage).resolve()
        preset = {
            "schema": "rayui.looper.preset",
            "version": 2 if "target" in columns[0] else 1,
            "execution": {
                "inputMode": "table",
                "loopMode": "cartesian",
                "maxParallelJobs": 0,
            },
            "columns": columns,
            "rows": rows,
            "output": {
                "outputDir": str(work),
                "saveScanRmlFiles": True,
                "includeLooperColumns": False,
                "useParamValuesInFileNames": False,
                "writeLoopDataCsv": False,
            },
            "exporter": {
                "csvSeparator": "\t",
                "csvDecimalSeparator": ".",
                "enabledKeys": keys,
            },
        }
        preset_path = work / "sweep.rayloop.json"
        preset_path.write_text(json.dumps(preset), encoding="utf-8")
        runner = RayUIRunner(ray_path=sim.ray_path, hide=sim._hide)
        api = RayUIAPI(runner)
        try:
            runner.run()
            if not api.load(str(first_rml)):
                raise RuntimeError(f"Native Looper could not load {first_rml}")
            api.looper_validate(str(preset_path), timeout=60)

            def report_status(line):
                if line.startswith("looper run: "):
                    message = line.removeprefix("looper run: ")
                    sim.logger.info("Ray-UI Looper: %s", message)
                    progress.set_postfix_str(message)

            api.looper_run(str(preset_path), cbNewLine=report_status)
            api.quit()
        finally:
            runner.kill()

        pp = None
        if sim.raypyng_analysis:
            pp = PostProcess()
            pp._reuse_lookup_tables(sim.undulator_table, sim.efficiency)
        for index, (settings, exports) in enumerate(points):
            folder = work / f"scan_{index:04d}"
            rml = Path(settings[0])
            saved = folder / f"{folder.name}.rml"
            transfers = [(saved, rml)]
            # Table mode records one iteration index per input column.
            iter_ids = "_".join([str(index)] * len(columns))
            for element, dataset, dest, prefix in exports:
                suffix = f"{element}-{dataset}.csv"
                # Pool jobs export inside their scan directory. Sequential
                # execution (including a one-row scan) exports at the root.
                source = folder / f"loop_{iter_ids}_{suffix}"
                if not source.is_file():
                    source = work / f"loop_{iter_ids}_{suffix}"
                transfers.append((source, Path(dest) / f"{prefix}{suffix}"))
            for source, _ in transfers:
                if not source.is_file() or source.stat().st_size == 0:
                    raise RuntimeError(f"Native Looper produced no output for {source.name}")
            for source, target in transfers:
                os.replace(source, target)
            if pp is not None and exports:
                point = _PointAnalysis(pp, str(rml), sim.undulator_table, sim.efficiency)
                corrections = {}
                if sim.grating_efficiency_overrides:
                    from .graxpy_efficiency import grating_corrections

                    corrections = grating_corrections(str(rml), settings[-1], sim.efficiency)
                for export in exports:
                    point.analyze(export, corrections, sim.remove_rawrays)
                point.publish(exports)
            progress.update(1)
