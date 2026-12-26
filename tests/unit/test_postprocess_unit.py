"""Unit tests for PostProcess helper methods.

No RAY-UI installation required — all inputs are constructed in-memory.
"""

import numpy as np
import pandas as pd
import pytest
from pathlib import Path

from raypyng.postprocessing import PostProcess, PostProcessAnalyzed

_RML = Path(__file__).parent.parent / "data" / "rml" / "dipole.rml"


@pytest.fixture
def pp():
    return PostProcess()


def test_postprocess_raw_rays_incoming_creates_analyzed_file(tmp_path):
    raw = tmp_path / "0_Dipole-RawRaysIncoming.csv"
    raw.write_text(
        "sep=\t\n"
        "Dipole_RN\tDipole_RS\tDipole_RO\tDipole_OX\tDipole_OY\tDipole_OZ\t"
        "Dipole_DX\tDipole_DY\tDipole_DZ\tDipole_EN\tDipole_PL\n"
        "#\t#\t#\tmm\tmm\tmm\tmm\tmm\tmm\teV\tmm\n"
        "0\t1\t1\t0\t0\t0\t0\t0\t1\t500\t0\n",
        encoding="utf-8",
    )

    PostProcess().postprocess_RawRays(
        "Dipole",
        "RawRaysIncoming",
        str(tmp_path),
        "0_",
        str(_RML),
        suffix="RawRaysIncoming",
    )

    analyzed = tmp_path / "0_Dipole_analyzed_rays_RawRaysIncoming.dat"
    assert analyzed.is_file()

    res = pd.read_csv(analyzed)
    assert res.loc[0, "NumberRaysSurvived"] == 1
    assert not np.isnan(res.loc[0, "PhotonEnergy"])


def test_postprocess_raw_rays_skips_units_row(tmp_path):
    """The '#  #  mm  eV' units row must not be counted as a ray.

    RAY-UI writes it as the third preamble line.  A loader that ingests it both
    inflates NumberRaysSurvived and turns every column into object dtype, which
    would silently NaN out the whole analysis.
    """
    raw = tmp_path / "0_Dipole-RawRaysIncoming.csv"
    raw.write_text(
        "sep=\t\n"
        "Dipole_RN\tDipole_RS\tDipole_RO\tDipole_OX\tDipole_OY\tDipole_OZ\t"
        "Dipole_DX\tDipole_DY\tDipole_DZ\tDipole_EN\tDipole_PL\n"
        "#\t#\t#\tmm\tmm\tmm\tmm\tmm\tmm\teV\tmm\n"
        "0\t1\t1\t0\t0\t0\t0\t0\t1\t500\t0\n"
        "1\t1\t1\t0\t0\t0\t0\t0\t1\t500\t0\n"
        "2\t1\t1\t0\t0\t0\t0\t0\t1\t500\t0\n",
        encoding="utf-8",
    )

    PostProcess().postprocess_RawRays(
        "Dipole",
        "RawRaysIncoming",
        str(tmp_path),
        "0_",
        str(_RML),
        suffix="RawRaysIncoming",
    )

    res = pd.read_csv(tmp_path / "0_Dipole_analyzed_rays_RawRaysIncoming.dat")
    # Three data rows, not four -- the units row is preamble, not a ray.
    assert res.loc[0, "NumberRaysSurvived"] == 3


# ── _extract_intensity ────────────────────────────────────────────────────────


def test_extract_intensity_dataframe_rowcount(pp):
    """DataFrame without a _W column → row count (postprocess_RawRays' input type)."""
    df = pd.DataFrame({"El_OX": np.zeros(7), "El_OY": np.zeros(7)})
    assert pp._extract_intensity(df) == 7


def test_extract_intensity_dataframe_weight_column(pp):
    """DataFrame with a _W column → sum of weights."""
    df = pd.DataFrame({"El_OX": np.zeros(3), "El_W": [10.0, 15.5, 17.0]})
    assert abs(pp._extract_intensity(df) - 42.5) < 1e-9


def test_extract_intensity_rowcount(pp):
    """Plain ndarray (no named columns) → returns row count."""
    rays = np.zeros((17, 3))
    assert pp._extract_intensity(rays) == 17


def test_extract_intensity_weight_column(pp):
    """Structured array with a _W column → returns sum of weights."""
    dtype = np.dtype([("MyElement_OX", float), ("MyElement_W", float)])
    weights = np.array([10.0, 15.5, 17.0])
    rays = np.array(
        list(zip(np.zeros(3), weights)),
        dtype=dtype,
    )
    result = pp._extract_intensity(rays)
    assert abs(result - 42.5) < 1e-9


def test_extract_intensity_ignores_non_W_columns(pp):
    """Structured array without a _W column → falls back to row count."""
    dtype = np.dtype([("MyElement_OX", float), ("MyElement_OY", float)])
    rays = np.zeros(5, dtype=dtype)
    assert pp._extract_intensity(rays) == 5


def test_extract_intensity_single_row(pp):
    """Single ray with weight column → returns that weight."""
    dtype = np.dtype([("Det_W", float)])
    rays = np.array([(3.14,)], dtype=dtype)
    result = pp._extract_intensity(rays)
    assert abs(result - 3.14) < 1e-9


# ── _calculate_percentage_rays ────────────────────────────────────────────────


def test_calculate_percentage_no_efficiency(pp):
    assert pp._calculate_percentage_rays(500, 1000) == pytest.approx(50.0)


def test_calculate_percentage_full_transmission(pp):
    assert pp._calculate_percentage_rays(1000, 1000) == pytest.approx(100.0)


def test_calculate_percentage_zero(pp):
    assert pp._calculate_percentage_rays(0, 1000) == pytest.approx(0.0)


def test_calculate_percentage_with_efficiency(pp):
    """Efficiency table is interpolated and applied correctly."""
    efficiency_df = pd.DataFrame(
        {"Energy[eV]": [400.0, 600.0], "Efficiency": [0.10, 0.20]}
    )
    # At 500 eV the interpolated efficiency is 0.15
    result = pp._calculate_percentage_rays(
        500, 1000, efficiency=efficiency_df, photon_energy=500.0
    )
    expected = 500 / 1000 * 100 * 0.15
    assert result == pytest.approx(expected, rel=1e-6)


def test_calculate_percentage_efficiency_extrapolation_low(pp):
    """Efficiency clamps to table edge below the range (np.interp behaviour)."""
    efficiency_df = pd.DataFrame(
        {"Energy[eV]": [500.0, 1000.0], "Efficiency": [0.5, 1.0]}
    )
    result = pp._calculate_percentage_rays(
        100, 1000, efficiency=efficiency_df, photon_energy=200.0
    )
    # np.interp clamps to 0.5 below range
    expected = 100 / 1000 * 100 * 0.5
    assert result == pytest.approx(expected, rel=1e-6)


def test_calculate_flux_undulator_table_interpolates_in_range(pp):
    undulator_table = pd.DataFrame(
        {
            "Energy1[eV]": [400.0, 600.0],
            "Photons1": [1000.0, 3000.0],
        }
    )
    result = pp._calculate_flux_undulator_table(500.0, 50.0, undulator_table, 1)
    assert result == pytest.approx(1000.0, rel=1e-6)


def test_calculate_flux_undulator_table_below_range_is_nan(pp):
    undulator_table = pd.DataFrame(
        {
            "Energy1[eV]": [400.0, 600.0],
            "Photons1": [1000.0, 3000.0],
        }
    )
    result = pp._calculate_flux_undulator_table(200.0, 50.0, undulator_table, 1)
    assert np.isnan(result)


def test_calculate_flux_undulator_table_above_range_is_nan(pp):
    undulator_table = pd.DataFrame(
        {
            "Energy1[eV]": [400.0, 600.0],
            "Photons1": [1000.0, 3000.0],
        }
    )
    result = pp._calculate_flux_undulator_table(800.0, 50.0, undulator_table, 1)
    assert np.isnan(result)


def test_calculate_flux_undulator_table_uses_matching_harmonic_only(pp):
    undulator_table = pd.DataFrame(
        {
            "Energy1[eV]": [400.0, 600.0],
            "Photons1": [1000.0, 3000.0],
            "Energy3[eV]": [1200.0, 1400.0],
            "Photons3": [200.0, 400.0],
        }
    )
    result = pp._calculate_flux_undulator_table(500.0, 100.0, undulator_table, 3)
    assert np.isnan(result)


# ── _extract_fwhm ─────────────────────────────────────────────────────────────


def test_extract_fwhm_gaussian(pp):
    """A sampled Gaussian has a width close to 2.355 sigma."""
    rng = np.random.default_rng(42)
    sigma = 2.0
    samples = rng.normal(loc=0.0, scale=sigma, size=50_000)
    fwhm = pp._extract_fwhm(samples)
    expected = 2 * np.sqrt(2 * np.log(2)) * sigma  # ≈ 4.709
    assert abs(fwhm - expected) / expected < 0.15


def test_extract_fwhm_few_rays_no_exception(pp):
    """Sparse samples also have a histogram width."""
    rng = np.random.default_rng(7)
    samples = rng.normal(0.0, 1.0, size=50)
    fwhm = pp._extract_fwhm(samples)
    assert fwhm > 0


def test_extract_fwhm_uniform(pp):
    """FWHM of a uniform distribution [0, L] equals L (all bins at max height).

    For a flat histogram every bin is at the maximum, so the half-max
    crossing spans the full distribution width.
    """
    rng = np.random.default_rng(99)
    L = 10.0
    samples = rng.uniform(0.0, L, size=100_000)
    fwhm = pp._extract_fwhm(samples)
    assert abs(fwhm - L) / L < 0.05


def test_rayx_bandwidth_uses_intensity_from_raw_export(tmp_path):
    pp = PostProcess(engine="rayx")
    rng = np.random.default_rng(42)
    peak = rng.normal(1000, 0.2, 30000)
    tail = rng.uniform(900, 1100, 60000)
    energies = np.r_[peak, tail]
    weights = np.r_[np.ones(peak.size), np.full(tail.size, 1e-8)]
    raw = pd.DataFrame(
        {
            "Dipole_EN": energies,
            "Dipole_W": weights,
            "Dipole_OX": np.where(weights == 1, 0.0, 10.0),
            "Dipole_OY": 0.0,
            "Dipole_DX": 0.0,
            "Dipole_DY": 0.0,
            "Dipole_DZ": 1.0,
        }
    )
    with (tmp_path / "0_Dipole-RawRaysOutgoing.csv").open("w") as stream:
        stream.write("sep=\t\n")
        raw.to_csv(stream, sep="\t", index=False)
    pp.postprocess_RawRays(
        "Dipole",
        "RawRaysOutgoing",
        str(tmp_path),
        "0_",
        str(_RML),
        suffix="RawRaysOutgoing",
        efficiency=pd.DataFrame({"Energy[eV]": [1000.0], "Efficiency": [0.25]}),
    )
    result = pd.read_csv(tmp_path / "0_Dipole_analyzed_rays_RawRaysOutgoing.dat")
    assert result.loc[0, "RawRayCount"] == len(raw)
    assert result.loc[0, "EquivalentRaysSurvived"] == pytest.approx(weights.sum() * 0.25)
    assert result.loc[0, "HorizontalCenter"] == pytest.approx(
        np.average(raw.Dipole_OX, weights=weights)
    )
    assert result.loc[0, "Bandwidth"] == pytest.approx(0.471, rel=0.15)
    assert result.loc[0, "NumberRaysSurvived"] == pytest.approx(weights.sum())


def test_weighted_bandwidth_fallback_and_dark_rays(pp):
    energies = np.array([10.0, 14.0, 1000.0])
    weights = np.array([0.75, 0.25, 0.0])
    assert pp._extract_rayx_fwhm(energies, weights) == pytest.approx(
        2 * np.sqrt(2 * np.log(2)) * np.sqrt(3)
    )
    assert pp._extract_rayx_fwhm(energies, weights * 1e-250) == pytest.approx(
        pp._extract_rayx_fwhm(energies, weights)
    )
    assert np.isnan(pp._extract_rayx_fwhm(energies, np.zeros(3)))


def test_malformed_export_preserves_raw_file_and_fails(tmp_path, pp):
    raw = tmp_path / "0_Dipole-RawRaysOutgoing.csv"
    raw.write_text("sep=\t\nwrong_column\n1\n")
    with pytest.raises(ValueError, match="required ray columns"):
        pp.postprocess_RawRays(
            "Dipole",
            "RawRaysOutgoing",
            str(tmp_path),
            "0_",
            str(_RML),
            suffix="RawRaysOutgoing",
            remove_rawrays=True,
        )
    assert raw.is_file()
    assert not list(tmp_path.glob("*.dat"))


def test_empty_valid_export_completes(tmp_path, pp):
    raw = tmp_path / "0_Dipole-RawRaysOutgoing.csv"
    raw.write_text("sep=\t\nDipole_EN\tDipole_OX\tDipole_OY\tDipole_DX\tDipole_DY\tDipole_DZ\n")
    pp.postprocess_RawRays(
        "Dipole",
        "RawRaysOutgoing",
        str(tmp_path),
        "0_",
        str(_RML),
        suffix="RawRaysOutgoing",
        remove_rawrays=True,
    )
    result = pd.read_csv(next(tmp_path.glob("*.dat")))
    assert result.loc[0, "NumberRaysSurvived"] == 0
    assert pd.isna(result.loc[0, "Bandwidth"])
    assert not raw.exists()


def test_truncated_ray_row_fails_without_removing_raw_export(tmp_path, pp):
    raw = tmp_path / "0_Dipole-RawRaysOutgoing.csv"
    raw.write_text(
        "sep=\t\nDipole_EN\tDipole_OX\tDipole_OY\tDipole_DX\tDipole_DY\tDipole_DZ\n"
        "500\t0\t0\t0\t0\n"
    )
    with pytest.raises(ValueError, match="missing or non-finite"):
        pp.postprocess_RawRays(
            "Dipole",
            "RawRaysOutgoing",
            str(tmp_path),
            "0_",
            str(_RML),
            suffix="RawRaysOutgoing",
            remove_rawrays=True,
        )
    assert raw.exists()
    assert not list(tmp_path.glob("*.dat"))


def test_analysis_write_failure_preserves_raw_and_publishes_no_partial_file(
    tmp_path, pp, monkeypatch
):
    from raypyng.postprocessing import RayProperties

    raw = tmp_path / "0_Dipole-RawRaysOutgoing.csv"
    raw.write_text("sep=\t\nDipole_EN\tDipole_OX\tDipole_OY\tDipole_DX\tDipole_DY\tDipole_DZ\n")

    def fail_write(self, filename):
        Path(filename).write_text("partial")
        raise OSError("disk full")

    monkeypatch.setattr(RayProperties, "save", fail_write)
    with pytest.raises(OSError, match="disk full"):
        pp.postprocess_RawRays(
            "Dipole",
            "RawRaysOutgoing",
            str(tmp_path),
            "0_",
            str(_RML),
            suffix="RawRaysOutgoing",
            remove_rawrays=True,
        )
    assert list(tmp_path.iterdir()) == [raw]


def test_interpolated_weighted_width_on_fixed_grid(pp):
    # Unit bin spacing. Heights 1, 4, 2, 1 at bins 49..52 cross half
    # height at 49 + 1/3 and 51. The endpoints establish the range.
    positions = np.array([0, 49.5, 50.5, 51.5, 52.5, 101])
    assert pp._extract_fwhm(positions, [1, 1, 4, 2, 1, 1]) == pytest.approx(5 / 3)
    assert pp._extract_fwhm(np.ones(4)) == 0


def test_native_scalar_readers_use_headers_and_ignore_units(tmp_path):
    directory = tmp_path / "round_0"
    directory.mkdir()
    (directory / "0_Det-ScalarBeamProperties.csv").write_text(
        "sep=\t\nDet_outgoing_R\tDet_energyH_width\tDet_intensityH_width_Y\tDet_intensityH_width_X\n"
        "%\teV\tmm\tmm\n25\t0.4\t0.03\t0.02\n"
    )
    (directory / "0_Dipole-ScalarElementProperties.csv").write_text(
        "sep=\t\nDipole_photonFlux\nph/s\n1000\n"
    )
    reader = PostProcessAnalyzed()
    widths = reader.retrieve_bw_and_focusSize(tmp_path, "Det", 1, 1)
    np.testing.assert_allclose(widths, [[0.4], [0.02], [0.03]])
    flux = reader.retrieve_flux_beamline(tmp_path, "Dipole", "Det", 1, current=0.2)
    np.testing.assert_allclose(flux, [[500], [25], [2000]])
    np.testing.assert_allclose(
        reader.retrieve_flux_beamline(tmp_path, "UE", "Det", 1), [25]
    )

def test_beamwaist_reads_current_ray_units(tmp_path):
    from raypyng.beamwaist import _trace_element_block

    path = tmp_path / "rays.csv"
    path.write_text(
        "sep=\t\nRN\tRS\tRO\tOX\tOY\tOZ\tDX\tDY\tDZ\n"
        "#\t#\t#\tmm\tmm\tmm\tmm\tmm\tmm\n"
        + "1\t1\t1\t0\t0\t0\t0\t0\t1\n" * 100
    )
    _, x, y = _trace_element_block(0, path, 1, 1, False, 1, 0.1, False)
    np.testing.assert_array_equal(x.sum(axis=0), [100, 100])
    np.testing.assert_array_equal(y.sum(axis=0), [100, 100])


def test_sparse_qmap_matches_native_scalar_export(tmp_path, pp):
    # Both files come from one 100-source-ray QMAP trace with 16 detector hits.
    from shutil import copyfile

    stage = "DetectorAtFocus"
    exports = Path(__file__).parents[1] / "data/postprocessing/qmap_sparse"
    raw = exports / f"3_{stage}-RawRaysOutgoing.csv"
    copyfile(raw, tmp_path / raw.name)
    pp.postprocess_RawRays(stage, "RawRaysOutgoing", tmp_path, "3_", str(_RML))
    actual = pd.read_csv(tmp_path / f"3_{stage}_analyzed_rays.dat").iloc[0]
    native = pd.read_csv(
        exports / f"3_{stage}-ScalarBeamProperties.csv", sep="\t", skiprows=[0, 2]
    ).iloc[0]
    for metric, field in [
        ("NumberRaysSurvived", "outgoing_NO"),
        ("Bandwidth", "energyH_width"),
        ("HorizontalFocusFWHM", "intensityH_width_X"),
        ("VerticalFocusFWHM", "intensityH_width_Y"),
        ("HorizontalDivergenceFWHM", "phi_width"),
        ("VerticalDivergenceFWHM", "psi_width"),
    ]:
        assert actual[metric] == pytest.approx(native[f"{stage}_{field}"], rel=1e-6, abs=0)


def test_white_band_source_reports_absolute_ev_spread(tmp_path, pp):
    rml = tmp_path / "absolute-spread.rml"
    rml.write_text(_RML.read_text().replace(
        'id="energySpreadUnit" comment="%" enabled="T">1',
        'id="energySpreadUnit" comment="eV" enabled="T">0',
    ))
    assert pp.extract_bw_from_source(rml) == pytest.approx(0.1)
    assert pp.extract_bw_from_source(_RML) == pytest.approx(1.0)


def test_weighted_rayx_flat_peak_with_weak_tails(pp):
    energies = np.random.default_rng(8152).uniform(-5, 5, 42000)
    weights = np.where(np.abs(energies) <= 1, 1.0, 1e-8)
    width = pp._extract_rayx_fwhm(energies, weights)
    assert width == pytest.approx(2, rel=0.02)
    assert pp._extract_rayx_fwhm(30000 + energies, weights * 1e-250) == pytest.approx(width)


def test_weighted_rayx_outer_crossings(pp):
    energies = np.linspace(-5, 5, 50000)
    weights = np.exp(-0.5 * ((np.abs(energies) - 2) / 0.3) ** 2)
    assert pp._extract_rayx_fwhm(energies, weights) == pytest.approx(4.706, rel=0.02)
