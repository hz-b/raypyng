"""Small checks that do not require access to the external CDR workspace."""

import pandas as pd
import pytest

from audit_normal import match_subset, summarize
from cases import cdr_curve


def test_reduced_scans_match_complete_settings():
    full = pd.DataFrame(
        {"SU.photonEnergy": [300, 300, 400, 400], "PG.cFactor": [5, 10, 5, 10]}
    )
    frames = {"RayUI": full, "RayX": full.iloc[[3, 0]].reset_index(drop=True)}
    match_subset(frames)
    assert list(frames["RayX"].index) == [3, 0]
    frames["RayX"].iloc[0, 1] = 7
    with pytest.raises(ValueError, match="outside"):
        match_subset(frames)


def test_zero_plane_does_not_hide_real_missing_width():
    zero = pd.Series([0.0] * 6)
    energy = pd.Series(range(6))
    result = summarize(zero + 6e-16, zero, energy, "VerticalFocusFWHM")
    assert result["screen"] == "both negligible"
    assert (
        summarize(zero, zero + 0.001, energy, "VerticalFocusFWHM")["screen"] == "review"
    )


def test_reversing_bias_is_visible():
    x = pd.Series([1.0] * 15)
    y = pd.Series([0.9] * 5 + [1.0] * 5 + [1.1] * 5)
    result = summarize(x, y, pd.Series(range(15)), "PhotonFlux")
    assert result["bias_pct"] == 0 and result["screen"] == "review"


def test_cdr_endpoint_is_local_to_replay():
    curve = pd.DataFrame({"Energy[eV]": [2000, 1000], "Efficiency": [0.01, 0.5]})
    result = cdr_curve(curve, 2050)
    assert result.iloc[-1].tolist() == [2050, 0.01]
    assert len(curve) == 2


def test_repeated_reference_boundary_and_float_roundoff():
    full = pd.DataFrame({"SU.photonEnergy": [300, 400, 400], "value": [1, 2, 3]})
    trial = pd.DataFrame({"SU.photonEnergy": [400 + 1e-11]})
    frames = {"RayUI": full, "Saved": full.copy(), "RayX": trial}
    match_subset(frames)
    assert frames["Saved"].value.tolist() == frames["RayUI"].value.tolist() == [2]
    with pytest.raises(ValueError, match="Ambiguous"):
        match_subset({"RayUI": full, "RayX": pd.concat([trial, trial])})
