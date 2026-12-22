"""Resolve a symmetric crystal pair saved with straight-through RML frames."""

import math

import numpy as np


def _vector(element, parameter):
    node = getattr(element, parameter)
    return np.array([float(getattr(node, axis).cdata) for axis in "xyz"])


def _set_vector(element, parameter, vector):
    node = getattr(element, parameter)
    for axis, value in zip("xyz", vector, strict=True):
        getattr(node, axis).cdata = f"{value:.17g}"


def resolve_straight_crystal_pair(rml, reference=None):
    """Update an unrotated, symmetric and uninterrupted Si crystal pair in place."""
    elements = list(rml.beamline.objects())
    crystals = [
        i
        for i, element in enumerate(elements)
        if element.attributes().original().get("type") == "Crystal"
    ]
    if len(crystals) != 2 or crystals[0] == 0 or crystals[1] != crystals[0] + 1:
        return False

    first_index, second_index = crystals
    first, second = elements[first_index : second_index + 1]
    affected = elements[first_index:]
    if any(
        element._parent is not first._parent for element in [elements[first_index - 1], *affected]
    ):
        return False
    reference_elements = elements if reference is None else list(reference.beamline.objects())
    if [(el["name"], el["type"]) for el in reference_elements] != [
        (el["name"], el["type"]) for el in elements
    ]:
        return False
    ref_first, ref_second = reference_elements[first_index : second_index + 1]
    ref_affected = reference_elements[first_index:]
    upstream = reference_elements[first_index - 1]
    if any(element._find_parameter("worldPosition") is None for element in affected):
        return False
    if upstream.attributes().original().get("type") not in {
        "Toroid",
        "Plane Mirror",
        "Cylinder",
    }:
        return False

    paired_fields = (
        "crystalType",
        "firstMillerIndex",
        "secondMillerIndex",
        "thirdMillerIndex",
    )
    settings = (
        *paired_fields,
        "offsetAngle",
        "dSpacingGradientSwitch",
        "grazingIncAngle",
        "distancePreceding",
    )
    if any(crystal._find_parameter(key) is None for crystal in (first, second) for key in settings):
        return False
    if first.crystalType.cdata != "1":
        return False
    if any(getattr(first, key).cdata != getattr(second, key).cdata for key in paired_fields):
        return False
    if any(
        float(c.offsetAngle.cdata) != 0 or float(c.dSpacingGradientSwitch.cdata) != 0
        for c in (first, second)
    ):
        return False

    axes = tuple(f"world{axis}direction" for axis in "XYZ")
    if any(
        crystal._find_parameter(axis) is None for crystal in (first, *ref_affected) for axis in axes
    ):
        return False
    if any(el._find_parameter("worldPosition") is None for el in ref_affected):
        return False
    x, y, z = (_vector(ref_first, axis) for axis in axes)
    if not all(
        np.allclose(_vector(ref_second, axis), basis, atol=1e-8, rtol=0)
        and np.allclose(_vector(first, axis), basis, atol=1e-8, rtol=0)
        for axis, basis in zip(axes, (x, y, z), strict=True)
    ):
        return False

    first_pos = _vector(first, "worldPosition")
    reference_pos = _vector(ref_first, "worldPosition")
    second_pos = _vector(ref_second, "worldPosition")
    drift = float(second.distancePreceding.cdata)
    theta = math.radians(float(first.grazingIncAngle.cdata))
    if not (0 < theta < math.pi / 2 and drift > 0):
        return False
    if not math.isclose(theta, math.radians(float(second.grazingIncAngle.cdata)), abs_tol=1e-8):
        return False
    if not np.allclose(second_pos - reference_pos, drift * z, atol=0.01, rtol=0):
        return False
    if not np.allclose(
        reference_pos - _vector(upstream, "worldPosition"),
        float(first.distancePreceding.cdata) * z,
        atol=0.01,
        rtol=0,
    ):
        return False

    sine, cosine = math.sin(theta), math.cos(theta)
    normal = y * cosine - z * sine
    tangent = z * cosine + y * sine
    reflected = z - 2 * np.dot(z, normal) * normal
    translation = first_pos + drift * reflected - second_pos
    for crystal, sign in ((first, 1), (second, -1)):
        for axis, value in zip(axes, (sign * x, sign * normal, tangent), strict=True):
            _set_vector(crystal, axis, value)
    for element, ref in zip(affected[1:], ref_affected[1:], strict=True):
        _set_vector(element, "worldPosition", _vector(ref, "worldPosition") + translation)
    for element, ref in zip(affected[2:], ref_affected[2:], strict=True):
        for axis in axes:
            _set_vector(element, axis, _vector(ref, axis))
    return True
