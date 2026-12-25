"""Angles and optical frames for the RML SX700 plane-grating mount.

Angles alpha/beta are signed angles from the grating normal. Geometry uses the
RML mount's longitudinal and transverse offsets in millimetres. The grating
optical centre is fixed by that mount while the premirror intercept moves.
"""

import math
from dataclasses import dataclass
from numbers import Integral

import numpy as np

from .rml import ObjectElement, RMLFile

_HC_EV_MM = 0.0012398419843320026


@dataclass(frozen=True)
class PGMAngles:
    """Signed grating normal angles and premirror grazing angle in degrees."""

    alpha_deg: float
    beta_deg: float
    mirror_grazing_deg: float

    @property
    def grazing_alpha_deg(self):
        return 90.0 - self.alpha_deg

    @property
    def grazing_beta_deg(self):
        return 90.0 + self.beta_deg


@dataclass(frozen=True)
class PGMGeometry:
    """Positions in mm and local-axis matrices in the shared placement frame."""

    angles: PGMAngles
    mirror_position: np.ndarray
    grating_position: np.ndarray
    mirror_orientation: np.ndarray
    grating_orientation: np.ndarray
    distance_to_mirror_mm: float
    distance_mirror_grating_mm: float


def calculate_pgm_angles(energy_eV, line_density, cff, order=1):
    """Solve m*lambda*N = sin(alpha)+sin(beta), cff=cos(beta)/cos(alpha).

    ``line_density`` is in lines/mm, evaluated at the reference ray for VLS.
    The SX700 branch uses positive order with cff > 1 or negative order with
    0 < cff < 1. Zero order and cff=1 do not
    uniquely determine this mounting geometry.
    """
    energy_eV, line_density, cff = map(float, (energy_eV, line_density, cff))
    if not all(math.isfinite(x) and x > 0 for x in (energy_eV, line_density, cff)):
        raise ValueError("Energy, line density, and cff must be finite and positive")
    if isinstance(order, bool) or not isinstance(order, Integral) or order == 0:
        raise ValueError("Diffraction order must be a nonzero integer")
    a = (cff - 1) * (cff + 1)
    q = order * _HC_EV_MM * line_density / energy_eV
    if a == 0 or a * q <= 0:
        raise ValueError("This SX700 branch requires order*(cff**2 - 1) > 0")
    # Compute 1-sin(alpha) without subtracting nearly equal numbers at high E.
    root = math.hypot(a, cff * q)
    t = q / a - (cff * q) ** 2 / (abs(a) * (root + abs(a)))
    if not (0 < t <= 1 and 0 < t + q <= 1):
        raise ValueError("No physical grazing-incidence solution for these parameters")
    ga = math.degrees(2 * math.asin(math.sqrt(t / 2)))
    gb = math.degrees(2 * math.asin(math.sqrt((t + q) / 2)))
    return PGMAngles(90 - ga, gb - 90, (ga + gb) / 2)


def _constant_deviation_angles(energy_eV, line_density, deviation_deg, order):
    """Solve the grating equation at fixed sum of the two grazing angles."""
    context = f"SX700 constant deviation {deviation_deg:g}° at {energy_eV:g} eV"
    if not all(math.isfinite(x) and x > 0 for x in (energy_eV, line_density)):
        raise ValueError(f"{context}: energy and line density must be finite and positive")
    if isinstance(order, bool) or not isinstance(order, Integral) or order == 0:
        raise ValueError(f"{context}: diffraction order must be a nonzero integer")
    if not 90 < deviation_deg < 180:
        raise ValueError(f"{context}: expected a forward grazing-incidence mount")
    half_deviation = math.radians((180 - deviation_deg) / 2)
    sine = order * _HC_EV_MM * line_density / (2 * energy_eV * math.sin(half_deviation))
    if abs(sine) >= math.sin(half_deviation):
        raise ValueError(f"{context}: no solution with positive grazing angles")
    offset = math.asin(sine)
    ga = math.degrees(half_deviation - offset)
    gb = math.degrees(half_deviation + offset)
    return PGMAngles(90 - ga, gb - 90, math.degrees(half_deviation))


def _vector(value, name):
    value = np.asarray(value, dtype=float)
    if value.shape != (3,) or not np.isfinite(value).all():
        raise ValueError(f"{name} must contain three finite coordinates")
    return value


def calculate_pgm_geometry(
    energy_eV,
    line_density,
    cff,
    order=1,
    *,
    incoming_origin,
    incoming_direction,
    grating_position,
):
    """Construct both optical frames for a fixed-exit SX700 mount.

    All positions use one common coordinate frame and millimetres. The incoming
    origin is upstream of the premirror. Orientation matrices contain the local
    X, Y, Z axes as columns, matching the RML world-direction convention.
    """
    return _geometry_from_angles(
        calculate_pgm_angles(energy_eV, line_density, cff, order),
        incoming_origin,
        incoming_direction,
        grating_position,
    )


def _geometry_from_angles(
    angles, incoming_origin, incoming_direction, grating_position, *, psi_deg=0.0
):
    origin = _vector(incoming_origin, "incoming_origin")
    direction = _vector(incoming_direction, "incoming_direction")
    norm = np.linalg.norm(direction)
    if norm == 0:
        raise ValueError("The incoming direction must be nonzero")
    direction = direction / norm
    grating = _vector(grating_position, "grating_position")
    displacement = grating - origin
    longitudinal = float(displacement @ direction)
    transverse = displacement - longitudinal * direction
    height = np.linalg.norm(transverse)
    if height <= 1e-12:
        raise ValueError("The grating must have a nonzero offset from the incoming beam")
    up = transverse / height
    # The outgoing SX700 beam can be inclined to the incoming beam.
    # A mirror rotation deflects the beam twice as far. The grating
    # tangent follows the full offset to preserve both diffraction angles.
    if psi_deg:
        angles = PGMAngles(
            angles.alpha_deg, angles.beta_deg, angles.mirror_grazing_deg + psi_deg / 2
        )
    theta = math.radians(angles.mirror_grazing_deg)
    beta = math.radians(angles.grazing_beta_deg + psi_deg)
    if not math.isfinite(theta) or theta <= 0:
        raise ValueError("SX700 offset requires a positive premirror grazing angle")
    if 2 * theta >= math.pi / 2:
        raise ValueError("This forward SX700 mount requires mirror deflection below 90 degrees")
    distance = longitudinal - height / math.tan(2 * theta)
    if distance <= 0:
        raise ValueError("The premirror would lie upstream of the supplied incoming origin")
    mirror = origin + distance * direction
    x = np.cross(up, direction)
    x /= np.linalg.norm(x)
    up = np.cross(direction, x)
    mirror_frame = np.column_stack(
        (
            x,
            up * math.cos(theta) - direction * math.sin(theta),
            direction * math.cos(theta) + up * math.sin(theta),
        )
    )
    grating_frame = np.column_stack(
        (
            -x,
            -up * math.cos(beta) + direction * math.sin(beta),
            direction * math.cos(beta) + up * math.sin(beta),
        )
    )
    return PGMGeometry(
        angles,
        mirror,
        grating.copy(),
        mirror_frame,
        grating_frame,
        distance,
        float(height / math.sin(2 * theta)),
    )


def _object(rml, value):
    objects = rml.beamline.objects()
    if isinstance(value, ObjectElement) and value in objects:
        return value
    matches = [
        obj
        for obj in objects
        if value in (obj.get_attribute("name"), obj.attributes().original().get("name"))
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one beamline object named {value!r}")
    return matches[0]


def _scalar(owner, key):
    return float(getattr(owner, key).cdata)


def _coordinates(owner, key):
    param = getattr(owner, key)
    return np.array([float(getattr(param, axis).cdata) for axis in "xyz"])


def update_pgm(rml, premirror, grating, *, energy_eV=None, cff=None, order=None, line_density=None):
    """Update an RML SX700 premirror/grating pair and return its geometry.

    Names or ObjectElements are accepted. Energy defaults to the single source's
    photonEnergy. The grating's active mount input selects fixed cff or constant
    deviation. An explicit cff overrides the RML mount input for this call.
    Both elements and the preceding object must share a placement frame.

    The grating centre is reconstructed from pimpaleX0/pimpaleY0 and the incoming
    beam basis. The helper writes both world positions, both complete frames,
    distances, and derived angles. Call rml.write(...) to persist the result.
    """
    if not isinstance(rml, RMLFile):
        raise TypeError("rml must be an RMLFile")
    mirror, grating = _object(rml, premirror), _object(rml, grating)
    objects = rml.beamline.objects()
    index = objects.index(mirror)
    if index == 0 or index + 1 >= len(objects) or objects[index + 1] is not grating:
        raise ValueError("The premirror and grating must be adjacent, with an upstream object")
    preceding = objects[index - 1]
    if not (mirror._parent is grating._parent is preceding._parent):
        raise ValueError("The PGM and its preceding object must share a placement frame")
    if (
        mirror.attributes().original().get("type") != "Plane Mirror"
        or grating.attributes().original().get("type") != "Plane Grating"
    ):
        raise ValueError("This helper requires a plane premirror and plane grating")
    if _scalar(mirror, "systemMount") != 1 or _scalar(grating, "systemMount") != 1:
        raise ValueError("This helper requires the RML SX700 mount")
    sources = rml.sources()
    if len(sources) != 1:
        raise ValueError("The PGM helper requires one source")
    source = sources[0]
    for owner, key in [
        (source, "photonEnergy"),
        (grating, "lineDensity"),
        (grating, "orderDiffraction"),
    ]:
        if owner._find_parameter(key) is None:
            raise ValueError(f"The PGM input requires parameter {key}")
    energy = _scalar(source, "photonEnergy") if energy_eV is None else float(energy_eV)
    density = _scalar(grating, "lineDensity") if line_density is None else float(line_density)
    if order is None:
        value = _scalar(grating, "orderDiffraction")
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError("Diffraction order must be an integer")
        order = int(value)
    cff_parameter = grating._find_parameter("cFactor")
    fixed_deviation = cff is None and (cff_parameter is None or cff_parameter.enabled == "F")
    origin = _coordinates(preceding, "worldPosition")
    mirror_x = _coordinates(mirror, "worldXdirection")
    longitudinal = _scalar(grating, "pimpaleX0")
    height = _scalar(grating, "pimpaleY0")
    if fixed_deviation:
        deviation = grating._find_parameter("deviationAngle")
        if deviation is None or deviation.enabled == "F" or getattr(deviation, "auto", None) == "T":
            raise ValueError("SX700 requires an active cFactor or constant deviationAngle")
        angles = _constant_deviation_angles(energy, density, float(deviation.cdata), order)
        cff = math.sin(math.radians(angles.grazing_beta_deg)) / math.sin(
            math.radians(angles.grazing_alpha_deg)
        )
        # A saved premirror may be at an arbitrary point off the current
        # chief ray. Recover the incoming direction from the fixed grating
        # centre and the two mounting offsets instead.
        displacement = _coordinates(grating, "worldPosition") - origin
        mirror_x_norm = np.linalg.norm(mirror_x)
        if mirror_x_norm == 0:
            raise ValueError("The premirror X axis must be nonzero")
        mirror_x /= mirror_x_norm
        direction = longitudinal * displacement - height * np.cross(displacement, mirror_x)
    else:
        cff = _scalar(grating, "cFactor") if cff is None else float(cff)
        angles = calculate_pgm_angles(energy, density, cff, order)
        direction = _coordinates(mirror, "worldPosition") - origin
    norm = np.linalg.norm(direction)
    if norm == 0:
        raise ValueError("The premirror and preceding object must have distinct origins")
    direction /= norm
    up = np.cross(direction, mirror_x)
    norm = np.linalg.norm(up)
    if norm <= 1e-12:
        raise ValueError("The premirror X axis must be transverse to the incoming beam")
    up /= norm
    target = origin + longitudinal * direction + height * up
    offset = grating._find_parameter("premirrorMountPsi0")
    psi = float(offset.cdata) if offset is not None and offset.enabled != "F" else 0.0
    geometry = _geometry_from_angles(angles, origin, direction, target, psi_deg=psi)
    # Resolve every output parameter before assigning any values so malformed
    # frames cannot leave the input RML partially transformed.
    updates = []
    for owner, position, frame in [
        (mirror, geometry.mirror_position, geometry.mirror_orientation),
        (grating, geometry.grating_position, geometry.grating_orientation),
    ]:
        for key, vector in [
            ("worldPosition", position),
            *[(f"world{axis}direction", frame[:, i]) for i, axis in enumerate("XYZ")],
        ]:
            param = getattr(owner, key)
            updates.extend(
                (getattr(param, axis), f"{value:.17g}")
                for axis, value in zip("xyz", vector, strict=False)
            )
    ga, gb = geometry.angles.grazing_alpha_deg, geometry.angles.grazing_beta_deg
    for owner, values in [
        (source, {"photonEnergy": energy}),
        (
            mirror,
            {
                "grazingIncAngle": geometry.angles.mirror_grazing_deg,
                "alpha1": math.radians(geometry.angles.mirror_grazing_deg),
                "beta1": math.radians(geometry.angles.mirror_grazing_deg),
                "distancePreceding": geometry.distance_to_mirror_mm,
                "distancePremirrorGrating": geometry.distance_mirror_grating_mm,
            },
        ),
        (
            grating,
            {
                "cFactor": cff,
                "lineDensity": density,
                "orderDiffraction": order,
                "alpha": geometry.angles.alpha_deg,
                "beta": geometry.angles.beta_deg,
                "grazingAlpha": ga,
                "grazingBeta": gb,
                "deviationAngle": 180 - ga - gb,
                "grazingDeviationAngle": ga + gb,
                "distancePreceding": geometry.distance_mirror_grating_mm,
                "calculatedPhotonEnergy": energy,
                "designEnergyMounting": energy,
            },
        ),
    ]:
        for key, value in values.items():
            param = owner._find_parameter(key)
            if param is not None:
                if isinstance(param, list):
                    raise ValueError(f"Ambiguous PGM parameter {key}")
                updates.append((param, f"{value:.17g}"))
    for param, value in updates:
        param.cdata = value
    return geometry


def _sx700_pairs(rml):
    """Find marked premirror/grating neighbours in RML trace order."""
    objects = rml.beamline.objects()
    pairs = []
    paired = set()
    marked_mirrors = []
    for index, obj in enumerate(objects):
        kind = obj.attributes().original().get("type", "")
        if kind != "Plane Mirror" and not kind.endswith("Grating"):
            continue
        mount = obj._find_parameter("systemMount")
        if mount is None or float(mount.cdata) != 1:
            continue
        if kind == "Plane Mirror":
            marked_mirrors.append(obj)
            continue
        if kind != "Plane Grating":
            raise ValueError(f"Unsupported SX700 grating type {kind!r}")
        if index == 0:
            raise ValueError("An SX700 grating requires a preceding premirror")
        mirror = objects[index - 1]
        if mirror not in marked_mirrors:
            raise ValueError("An SX700 grating must immediately follow its marked premirror")
        pairs.append((mirror, obj))
        paired.add(id(mirror))
    if any(id(mirror) not in paired for mirror in marked_mirrors):
        raise ValueError("An SX700 premirror has no adjacent marked grating")
    return pairs


def update_pgms(rml):
    """Detect SX700 pairs by their systemMount=1 markers and update their geometry.

    This is called automatically when RayX simulation RMLs are prepared. Manual
    mounts have no matching markers and require no update. Incomplete marked
    pairs raise an error before a simulation is launched.
    """
    if not isinstance(rml, RMLFile):
        raise TypeError("rml must be an RMLFile")
    return [update_pgm(rml, mirror, grating) for mirror, grating in _sx700_pairs(rml)]
