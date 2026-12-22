"""Measure density sensitivity of a periodic GraxPy model for a prepared VLS point."""

import argparse
from hashlib import sha256
import json
import time
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from raypyng.graxpy_efficiency import export_efficiencies


def run(rml, output, positions):
    original = rml.read_bytes()
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for z_mm in positions:
        tree = ET.ElementTree(ET.fromstring(original))
        (grating,) = [
            obj for obj in tree.findall(".//object") if "Grating" in obj.get("type", "")
        ]
        params = {param.get("id"): param for param in grating.findall("param")}
        if params["lineSpacing"].text != "1" or params["vlsDefinition"].text != "0":
            raise ValueError("This diagnostic requires the RAY Standard VLS polynomial")
        coefficients = [float(params[f"vlsParameter{i}"].text) for i in range(1, 7)]
        reference_density = float(params["lineDensity"].text)
        # Standard RAY coefficients describe the integrated groove law.
        # Its derivative gives the density at meridional position z in mm.
        density = reference_density * (
            1
            + sum((i + 1) * coeff * z_mm**i for i, coeff in enumerate(coefficients, 1))
        )
        if not np.isfinite(density) or density <= 0:
            raise ValueError(f"{z_mm} mm yields an invalid groove density")
        params["lineSpacing"].text = "0"
        params["lineSpacing"].set("comment", "constant")
        params["lineDensity"].text = str(density)
        model = output / f"periodic_z_{z_mm:+g}mm.rml"
        tree.write(model, encoding="utf-8")
        record = {
            "z_mm": z_mm,
            "density_lines_per_mm": density,
            "solver_rml": model.name,
        }
        start = time.perf_counter()
        try:
            export_efficiencies(model)
            record["status"] = "converged"
        except (ValueError, RuntimeError) as exc:
            record.update(status="failed", error=str(exc))
        record["seconds"] = time.perf_counter() - start
        records.append(record)
    assert rml.read_bytes() == original
    (output / "local_models.json").write_text(
        json.dumps(
            {
                "prepared_input": str(rml),
                "prepared_input_sha256": sha256(original).hexdigest(),
                "incidence_angle_policy": "fixed at prepared nominal value; isolated density sensitivity",
                "models": records,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared_vls_rml", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--z-mm", type=float, nargs="+", required=True)
    args = parser.parse_args()
    run(args.prepared_vls_rml, args.output, args.z_mm)
