"""Nominal grating efficiency for the prepared Rayx simulation point."""

from __future__ import annotations

import hashlib
import math
from dataclasses import asdict, dataclass, replace
from functools import lru_cache, partial
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from pprint import pformat

import numpy as np
import pandas as pd

from .rml import RMLFile

_VLS_POSITIONS = 11
CONVERGENCE_POLICY = (2, 1e-4, 0.01, 96, 5)
_CSV_COLUMNS = [
    "grating_name",
    "energy_ev",
    "grazing_angle_deg",
    "line_density_l_per_mm",
    "density_model",
    "rayx_henke_materials",
    "diffraction_order",
    "efficiency_p",
    "graxpy_version",
    "solver",
    "polarization",
    "fourier_orders",
    "x_resolution_nm",
    "z_resolution_nm",
    "z_sampling",
    "step_phase",
    "convergence",
    "solve_count",
]
_OPT_OUT = "Set graxpy_efficiency=False to run with geometric grating throughput."


def graxpy_version():
    try:
        return version("graxpy")
    except PackageNotFoundError:
        return None


def _require_graxpy():
    try:
        import grax
    except ImportError as exc:
        raise ImportError('Install GraxPy with: pip install "raypyng[rayx]"') from exc
    return grax


def _is_grating(element):
    return "grating" in element["type"].casefold()


def _param(element, key):
    param = getattr(element, key, None)
    if param is None or getattr(param, "enabled", None) == "F":
        return None
    return str(param.cdata).strip() or None


def _number(element, key, default=None, *, valid=math.isfinite):
    raw = _param(element, key)
    if raw is None and default is not None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"missing or invalid {key}") from None
    if not math.isfinite(value) or not valid(value):
        raise ValueError(f"invalid {key}: {raw}")
    return value


def _positive(value):
    return value > 0


def _henke_bracket(directory, symbol, energy, density, mass):
    """Use the same two Henke n,k samples as RayX, including near absorption edges."""
    if not density or not mass or energy < 30 or not symbol.isalpha():
        return None
    path = directory / (symbol.lower() + ".nff")
    if not path.is_file():
        return None
    rows = np.loadtxt(path, skiprows=1, ndmin=2)
    if len(rows) < 2 or not rows[0, 0] <= energy <= rows[-1, 0]:
        return None
    # Match the native binary search, including which side of an edge is selected.
    lo, hi = 0, len(rows) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if energy < rows[mid, 0]:
            hi = mid
        else:
            lo = mid
    e, f1, f2 = rows[[lo, hi]].T
    if e[0] >= e[1] or (f1 == -9999).any():
        return None
    # RayX Material.cpp converts f1/f2 at the nodes before interpolation.
    factor = 415.252 * density / (mass * e**2)
    return tuple(tuple(col.tolist()) for col in (e, factor * f1, factor * f2))


def _table_args(symbol, bracket):
    digest = hashlib.sha256(repr(bracket).encode()).hexdigest()[:16]
    return (f"rayx-{symbol}-{digest}", symbol, "RayX Henke", "user")


def _read_grating(element, energy_ev, henke_dir=None):
    if element["type"].replace(" ", "").casefold() != "planegrating":
        raise ValueError(f"unsupported grating type {element['type']!r}")
    if energy_ev is None or not math.isfinite(energy_ev) or energy_ev <= 0:
        raise ValueError("the RML needs one source with a valid photonEnergy")

    profile = element.lineProfile if _param(element, "lineProfile") is not None else None
    profile_type = (
        profile.attributes().original().get("comment", "").strip().casefold()
        if profile is not None
        else ""
    )
    if profile_type == "blazed":
        profile_type = "blaze"
    if profile_type not in {"blaze", "laminar"}:
        raise ValueError(f"unsupported or missing lineProfile: {profile_type!r}")

    spacing = _param(element, "lineSpacing")
    if spacing not in (None, "0", "1"):
        raise ValueError("unsupported lineSpacing: expected constant density or standard VLS")
    if spacing == "1" and _param(element, "vlsDefinition") != "0":
        raise ValueError("unsupported VLS definition: expected the RAY Standard groove law")
    period = _number(element, "lineDensity", valid=_positive)
    alpha = _number(element, "alpha", valid=lambda value: 0 < value < 90)
    grazing = _number(element, "grazingAlpha", default=90 - alpha)
    if not math.isclose(grazing, 90 - alpha, abs_tol=1e-6):
        raise ValueError("grazingAlpha is inconsistent with prepared alpha")

    order = int(_number(element, "orderDiffraction", valid=float.is_integer))
    substrate = _param(element, "materialSubstrate")
    if not substrate:
        raise ValueError("missing materialSubstrate")
    substrate_density = _number(element, "densitySubstrate", default=0, valid=_positive)
    roughness = _number(element, "roughnessSubstrate", default=0, valid=lambda x: x >= 0)
    coating = _param(element, "materialCoating1")
    mode = _param(element, "surfaceCoating")
    if mode not in (None, "0", "1") or _param(element, "materialCoating2"):
        raise ValueError("unsupported surfaceCoating: expected bare substrate or one coating")
    if mode == "0" and coating:
        raise ValueError("materialCoating1 conflicts with bare surfaceCoating")
    if mode == "1" and not coating:
        raise ValueError("missing materialCoating1")
    if coating and _number(element, "roughnessCoating1", default=0, valid=lambda x: x >= 0):
        raise ValueError("unsupported nonzero roughnessCoating1")

    params = dict(
        name=element["name"],
        profile_type=profile_type,
        period_lpermm=period,
        density_model="vls_uniform_aperture" if spacing == "1" else "constant_density",
        alpha_deg=alpha,
        diffraction_order=order,
        substrate_material=substrate,
        substrate_density=substrate_density,
        layer_material=coating or substrate,
        layer_density=(
            _number(element, "densityCoating1", default=0, valid=_positive)
            if coating
            else substrate_density
        ),
        layer_thickness_nm=(
            _number(element, "thicknessCoating1", valid=_positive) if coating else 0.0
        ),
        roughness_sigma_nm=roughness or None,
        energy_ev=energy_ev,
    )
    if henke_dir is not None:
        for key, suffix in (
            ("substrate", "Substrate"),
            ("layer", "Coating1" if coating else "Substrate"),
        ):
            bracket = _henke_bracket(
                henke_dir,
                params[key + "_material"],
                energy_ev,
                params[key + "_density"],
                _number(element, "atomicWeight" + suffix, default=0, valid=_positive),
            )
            if bracket:
                params[key + "_material_table"] = bracket
    if spacing == "1":
        params["vls_length_mm"] = _number(element, "totalLength", valid=_positive)
        params["vls_coefficients"] = tuple(
            _number(element, f"vlsParameter{i}", default=0.0) for i in range(1, 7)
        )
    if profile_type == "laminar":
        params.update(
            depth_nm=_number(element, "grooveDepth", valid=_positive),
            width_to_period_ratio=_number(element, "grooveRatio", valid=lambda x: 0 < x < 1),
        )
    else:
        blaze = _number(element, "blazeAngle", valid=lambda x: 0 < x < 90)
        anti_blaze = None
        if _param(element, "aspectAngle") is not None:
            anti_blaze = 180.0 - blaze - _number(element, "aspectAngle")
            if math.isclose(anti_blaze, 90.0, rel_tol=0.0, abs_tol=1e-10):
                # GraxPy represents a vertical falling facet by its sawtooth reset.
                anti_blaze = None
            elif not 0 < anti_blaze < 90:
                raise ValueError("aspectAngle and blazeAngle give an invalid second facet")
        params.update(blaze_angle_deg=blaze, anti_blaze_angle_deg=anti_blaze)
    return params


def read_grating_params(rml_path: str | Path, *, skip=(), henke_dir=None) -> list[dict]:
    """Read supported profiles from the exact RML prepared for this Rayx point."""
    elements = list(RMLFile(str(rml_path)).beamline.objects())
    sources = [element for element in elements if hasattr(element, "numberRays")]
    try:
        energy = float(_param(sources[0], "photonEnergy")) if len(sources) == 1 else None
    except (TypeError, ValueError):
        energy = None
    gratings = []
    for element in elements:
        if _is_grating(element) and element["name"] not in skip:
            # Ray-UI's 100% reflectivity mode traces diffraction geometry
            # while disabling the groove-efficiency calculation.
            if _param(element, "reflectivityType") == "0" and _param(element, "fullEfficiency") in (
                None,
                "0",
            ):
                continue
            try:
                gratings.append(_read_grating(element, energy, henke_dir))
            except ValueError as exc:
                raise ValueError(
                    f"{rml_path}: grating {element['name']!r}: {exc}. {_OPT_OUT}"
                ) from exc
    return gratings


@dataclass(frozen=True)
class _Numerics:
    fourier_orders: int
    x_resolution_nm: float
    z_resolution_nm: float
    step_phase: float


def _grating_arguments(params, settings):
    period = params["period_lpermm"]
    common = dict(
        period_lpermm=int(period) if period.is_integer() else period,
        substrate_material=params["substrate_material"],
        layer_material=params["layer_material"],
        layer_thickness_nm=params["layer_thickness_nm"],
        x_resolution_nm=settings.x_resolution_nm,
        z_resolution_nm=settings.z_resolution_nm,
    )
    for material, density in (
        ("substrate_material", "substrate_density"),
        ("layer_material", "layer_density"),
    ):
        if params[density]:
            common[material] = (common[material], params[density])
    if params["profile_type"] == "laminar":
        return "LaminarGrating", dict(
            common,
            depth_nm=params["depth_nm"],
            width_to_period_ratio=params["width_to_period_ratio"],
            left_wall_angle_deg=90.0,
            right_wall_angle_deg=90.0,
        )
    return "BlazedGrating", dict(
        common,
        blaze_angle_deg=params["blaze_angle_deg"],
        anti_blaze_angle_deg=params["anti_blaze_angle_deg"],
    )


def _solver_arguments(params, settings):
    return dict(
        energy_ev=params["energy_ev"],
        grazing_angle_deg=90 - params["alpha_deg"],
        diffraction_order=params["diffraction_order"],
        fourier_orders=settings.fourier_orders,
        polarization="p",
        solver="neviere",
        roughness_sigma_nm=params["roughness_sigma_nm"],
        solver_options={"z_sampling": "textures", "step_phase": settings.step_phase},
    )


def _selected_efficiency(result, order):
    for candidate, efficiency in zip(result.orders, result.efficiency_all, strict=True):
        if candidate == order:
            value = float(efficiency)
            if not math.isfinite(value) or not -1e-8 <= value <= 1:
                raise ValueError(f"nonphysical efficiency {value} for diffraction order {order}")
            return max(0.0, value)
    raise ValueError(f"GraxPy did not return diffraction order {order}")


def _converge(evaluate, initial, fixed):
    _, absolute, relative, order_limit, levels = CONVERGENCE_POLICY
    current = initial
    eta = evaluate(current)

    def close(a, b):
        return abs(a - b) <= absolute + relative * max(abs(a), abs(b))

    for _ in range(levels):
        refined = dict(
            fourier_orders=min(order_limit, math.ceil(current.fourier_orders * 1.5)),
            x_resolution_nm=current.x_resolution_nm / 2,
            z_resolution_nm=current.z_resolution_nm / 2,
        )
        changes = {key: value for key, value in refined.items() if key not in fixed}
        if "fourier_orders" in changes and changes["fourier_orders"] == current.fourier_orders:
            break
        candidate = replace(current, **changes)
        checks = [evaluate(replace(current, **{key: value})) for key, value in changes.items()]
        next_eta = evaluate(candidate)
        if all(close(eta, value) for value in (*checks, next_eta)):
            tighter = replace(candidate, step_phase=candidate.step_phase / 2)
            tighter_eta = evaluate(tighter)
            if close(next_eta, tighter_eta):
                return tighter, tighter_eta
            candidate, next_eta = tighter, tighter_eta
        delta = max(abs(value - eta) for value in (*checks, next_eta))
        current, eta = candidate, next_eta

    raise ValueError(
        f"Nevière efficiency did not converge (last efficiency {eta:.6g}, "
        f"last change {delta:.6g}, settings {current})"
    )


def _solve(grax, grax_version, optical_inputs, fourier_orders, x_resolution_nm, z_resolution_nm):
    params = dict(optical_inputs)
    order = params["diffraction_order"]
    overrides = dict(
        fourier_orders=fourier_orders,
        x_resolution_nm=x_resolution_nm,
        z_resolution_nm=z_resolution_nm,
    )
    fixed = {key for key, value in overrides.items() if value is not None}
    if fourier_orders is not None and (
        isinstance(fourier_orders, bool)
        or int(fourier_orders) != fourier_orders
        or not max(1, abs(order)) <= fourier_orders <= 100
    ):
        raise ValueError("fourier_orders must be an integer from max(1, abs(order)) to 100")
    for spacing in (x_resolution_nm, z_resolution_nm):
        if spacing is not None and (not math.isfinite(spacing) or spacing <= 0):
            raise ValueError("x_resolution_nm and z_resolution_nm must be positive and finite")
    if fourier_orders is None and 2 * abs(order) + 1 >= CONVERGENCE_POLICY[3]:
        raise ValueError("diffraction order exceeds the automatic Fourier refinement range")
    initial = _Numerics(
        (int(fourier_orders) if fourier_orders is not None else max(12, 2 * abs(order) + 1)),
        x_resolution_nm if x_resolution_nm is not None else 1.0,
        z_resolution_nm if z_resolution_nm is not None else 0.5,
        grax.NeviereOptions().step_phase,
    )

    @lru_cache
    def evaluate(settings):
        constructor, grating_args = _grating_arguments(params, settings)
        for key in ("substrate_material", "layer_material"):
            value = grating_args[key]
            bracket = params.get(key + "_table")
            if bracket:
                symbol = value[0]
                table = grax.OpticalTable(*_table_args(symbol, bracket), *map(np.asarray, bracket))
                grating_args[key] = grax.MaterialSpec(symbol, table=table)
            elif isinstance(value, tuple):
                grating_args[key] = grax.MaterialSpec(value[0], density_g_cm3=value[1])
        if not params["layer_thickness_nm"]:
            grating_args["coating_stack"] = grax.BareStack(
                substrate_material=grating_args["substrate_material"]
            )
        try:
            grating = getattr(grax, constructor)(**grating_args)
        except (TypeError, ValueError) as exc:
            if not params["period_lpermm"].is_integer():
                raise ValueError(
                    f"cannot represent lineDensity {params['period_lpermm']}: {exc}"
                ) from exc
            raise
        if getattr(grating, "period_lpermm", params["period_lpermm"]) != params["period_lpermm"]:
            raise ValueError(f"GraxPy changed lineDensity {params['period_lpermm']}")
        solver_args = _solver_arguments(params, settings)
        if "vls_coefficients" in params:
            if not hasattr(grax, "VLS"):
                raise ValueError("VLS efficiency requires GraxPy 0.6.4rc2 or later")
            law = grax.VLS.from_ray_standard(
                params["period_lpermm"], params["vls_length_mm"], *params["vls_coefficients"]
            )
            positions, weights = law.samples(
                "integrated", illumination="uniform", count=_VLS_POSITIONS
            )
            return math.fsum(
                weight
                * _selected_efficiency(
                    grax.run_simulation(grating=law.at_position(grating, x), **solver_args), order
                )
                for x, weight in zip(positions, weights, strict=True)
            )
        result = grax.run_simulation(grating=grating, **solver_args)
        return _selected_efficiency(result, order)

    settings, eta = _converge(evaluate, initial, fixed)
    args = _solver_arguments(params, settings)
    return dict(
        energy_ev=args["energy_ev"],
        grazing_angle_deg=args["grazing_angle_deg"],
        line_density_l_per_mm=params["period_lpermm"],
        density_model=params["density_model"],
        rayx_henke_materials=",".join(
            sorted(
                {
                    params[key]
                    for key in ("substrate_material", "layer_material")
                    if params.get(key + "_table")
                }
            )
        ),
        diffraction_order=order,
        efficiency_p=eta,
        graxpy_version=grax_version,
        solver=args["solver"],
        polarization=args["polarization"],
        **asdict(settings),
        z_sampling=args["solver_options"]["z_sampling"],
        convergence="integration_checked" if len(fixed) == 3 else "converged",
        solve_count=evaluate.cache_info().misses
        * (_VLS_POSITIONS if "vls_coefficients" in params else 1),
    )


def compute_grating_efficiency(
    rml_path: str | Path,
    *,
    fourier_orders=None,
    x_resolution_nm=None,
    z_resolution_nm=None,
    graxpy_cache=True,
) -> dict[str, dict]:
    """Compute one converged nominal efficiency for each grating in the prepared point."""
    return _compute(
        rml_path,
        read_grating_params(rml_path),
        fourier_orders,
        x_resolution_nm,
        z_resolution_nm,
        graxpy_cache=graxpy_cache,
    )


def _compute(
    rml_path,
    params,
    fourier_orders=None,
    x_resolution_nm=None,
    z_resolution_nm=None,
    *,
    graxpy_cache=True,
):
    if not params:
        return {}
    try:
        grax = _require_graxpy()
        if not hasattr(grax, "NeviereOptions"):
            raise ImportError(
                'Install GraxPy 0.6.4rc2 or later with: pip install -U "raypyng[rayx]"'
            )
    except ImportError as exc:
        names = ", ".join(grating["name"] for grating in params)
        raise ImportError(f"{rml_path}: grating {names}: {exc}. {_OPT_OUT}") from exc
    grax_version = graxpy_version()
    identity = None
    if graxpy_cache and grax_version and getattr(grax, "__file__", None):
        from ._graxpy_cache import get_or_solve, solver_identity

        try:
            identity = solver_identity(grax)
        except OSError:
            pass
    results = {}
    for grating in params:
        name = grating["name"]
        inputs = tuple((key, value) for key, value in grating.items() if key != "name")
        try:
            args = (grax_version, inputs, fourier_orders, x_resolution_nm, z_resolution_nm)
            solve = partial(_solve, grax, *args)
            # Bump the schema for changes to RayPyNG's solver or result semantics.
            key = (1, identity, CONVERGENCE_POLICY, _VLS_POSITIONS, args)
            results[name] = get_or_solve(key, solve) if identity else solve()
        except Exception as exc:
            raise RuntimeError(
                f"graxpy failed for grating {name} in {rml_path}: {exc}. {_OPT_OUT}"
            ) from exc
    return results


def export_efficiencies(
    rml_path, *, required=True, user_efficiency=None, overrides=None, **solver_options
):
    """Solve the point and build cumulative incoming and outgoing corrections."""
    factors = dict(overrides or {})
    try:
        import rayx
    except ImportError:
        rayx = None
    options = {"skip": factors} if factors else {}
    if getattr(rayx, "material_priority", None) == "henke":
        options["henke_dir"] = Path(rayx.get_info()["module_path"]) / "share/RAYX/Data/nff"
    params = read_grating_params(rml_path, **options)
    if not params and not factors and required:
        raise ValueError(f"No grating for requested efficiency in {rml_path}. {_OPT_OUT}")
    if params:
        results = _compute(rml_path, params, **solver_options)
        write_grating_snippet(rml_path, params, results)
        write_efficiency_csv(rml_path, results)
        factors.update({name: row["efficiency_p"] for name, row in results.items()})
    return grating_corrections(rml_path, factors, user_efficiency)


def grating_corrections(rml_path, factors, user_efficiency):
    """Apply each grating factor to its outgoing rays and all later exports."""
    if not factors:
        return {}
    rml = RMLFile(str(rml_path))
    energy = float(rml.sources()[0].photonEnergy.cdata)
    corrections = {}
    cumulative = 1.0
    table = None
    for element in rml.beamline.objects():
        name = element["name"]
        if table is not None:
            corrections[name, "RawRaysIncoming"] = table
        if name in factors:
            cumulative *= factors[name]
            if user_efficiency is None:
                table = pd.DataFrame({"Energy[eV]": [energy], "Efficiency": [cumulative]})
            else:
                table = user_efficiency.assign(
                    Efficiency=user_efficiency["Efficiency"] * cumulative
                )
        if table is not None:
            corrections[name, "RawRaysOutgoing"] = table
    return corrections


def elements_after_first_grating(rml_path: str | Path) -> set[str]:
    """Return the names of beamline elements at or after the first qualifying grating.

    Used to decide which exported elements should have grating efficiency applied.
    Elements upstream of the grating (e.g. the source) are excluded.

    Args:
        rml_path: Path to the RML file.

    Returns:
        Set of element names at or after the first PlaneGrating in beamline order.
        Empty set if no PlaneGrating is found.
    """
    rml = RMLFile(str(rml_path))
    elements = list(rml.beamline.objects())
    grating_idx = next(
        (i for i, oe in enumerate(elements) if oe["type"] in ("PlaneGrating", "Plane Grating")),
        None,
    )
    if grating_idx is None:
        return set()
    return {oe["name"] for oe in elements[grating_idx:]}


def write_efficiency_csv(rml_path: str | Path, efficiencies: dict[str, dict]) -> Path:
    rml_path = Path(rml_path)
    out_path = rml_path.with_name(f"{rml_path.stem}_graxpy_efficiency.csv")
    rows = [{"grating_name": name, **values} for name, values in efficiencies.items()]
    pd.DataFrame(rows, columns=_CSV_COLUMNS).to_csv(out_path, index=False)
    return out_path


def write_grating_snippet(rml_path, grating_params_list, results):
    """Write a standalone GraxPy reproduction using the accepted settings."""
    rml_path = Path(rml_path)
    out_path = rml_path.with_name(f"{rml_path.stem}_graxpy_snippet.py")
    lines = ["import grax", "import numpy as np", ""]
    for params in grating_params_list:
        name = params["name"]
        result = results[name]
        settings = _Numerics(**{key: result[key] for key in _Numerics.__annotations__})
        constructor, grating_args = _grating_arguments(params, settings)
        solver_args = _solver_arguments(params, settings)
        lines.extend(
            [
                f"# {name!r}, GraxPy {result['graxpy_version']}",
                f"# Density model: {params.get('density_model', 'constant_density')}",
                f"grating_args = {pformat(grating_args)}",
            ]
        )
        for key in ("substrate_material", "layer_material"):
            value = grating_args[key]
            bracket = params.get(key + "_table")
            if bracket:
                args = _table_args(value[0], bracket)
                lines.extend(
                    [
                        f"table = grax.OpticalTable(*{args!r}, *map(np.asarray, {bracket!r}))",
                        f"grating_args[{key!r}] = grax.MaterialSpec({value[0]!r}, table=table)",
                    ]
                )
            elif isinstance(value, tuple):
                lines.append(
                    f"grating_args[{key!r}] = grax.MaterialSpec("
                    f"{value[0]!r}, density_g_cm3={value[1]!r})"
                )
        if not params["layer_thickness_nm"]:
            lines.append(
                'grating_args["coating_stack"] = grax.BareStack('
                'substrate_material=grating_args["substrate_material"])'
            )
        lines.append(f"grating = grax.{constructor}(**grating_args)")
        lines.append(f"solver_args = {pformat(solver_args)}")
        lines.append(f"order = {params['diffraction_order']!r}")
        if "vls_coefficients" in params:
            lines.extend(
                [
                    f"law = grax.VLS.from_ray_standard({params['period_lpermm']!r}, "
                    f"{params['vls_length_mm']!r}, *{params['vls_coefficients']!r})",
                    'positions, weights = law.samples("integrated", illumination="uniform", '
                    f"count={_VLS_POSITIONS})",
                    "efficiency = 0.0",
                    "for x, weight in zip(positions, weights, strict=True):",
                    "    result = grax.run_simulation(grating=law.at_position(grating, x), "
                    "**solver_args)",
                    "    efficiency += weight * max(0.0, "
                    "result.efficiency_all[result.orders == order].item())",
                ]
            )
        else:
            lines.extend(
                [
                    "result = grax.run_simulation(grating=grating, **solver_args)",
                    "efficiency = result.efficiency_all[result.orders == order].item()",
                ]
            )
        lines.extend([f"print({name!r}, max(0.0, efficiency))", ""])
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def aggregate_graxpy_results(sim_path: str | Path) -> Path | None:
    """Combine point CSVs when the run produced grating results."""
    sim_path = Path(sim_path)
    csv_files = sorted(sim_path.glob("round_*/*_graxpy_efficiency.csv"))
    if not csv_files:
        return None
    df = pd.concat([pd.read_csv(f) for f in csv_files], ignore_index=True)
    out_path = sim_path / "graxpy_efficiency.csv"
    df.to_csv(out_path, index=False)
    return out_path
