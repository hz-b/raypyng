from __future__ import annotations

import sys
from pathlib import Path
from textwrap import dedent
from types import ModuleType, SimpleNamespace

import pytest

import pandas as pd

from raypyng.graxpy_efficiency import (
    aggregate_graxpy_results,
    compute_grating_efficiency,
    elements_after_first_grating,
    read_grating_params,
    write_efficiency_csv,
)


def _write_grating_rml(tmp_path: Path) -> Path:
    rml_path = tmp_path / "grating.rml"
    rml_path.write_text(
        dedent("""\
            <lab>
              <beamline>
                <object name="Source" type="Undulator">
                  <param id="numberRays" enabled="T">100000</param>
                  <param id="photonEnergy" enabled="T">750</param>
                </object>
                <object name="PG" type="Plane Grating">
                  <param id="lineProfile" enabled="T" comment="blaze">1</param>
                  <param id="lineDensity" enabled="T">1200</param>
                  <param id="alpha" enabled="T">12.5</param>
                  <param id="orderDiffraction" enabled="T">1</param>
                  <param id="materialSubstrate" enabled="T">Si</param>
                  <param id="roughnessSubstrate" enabled="T">0.1</param>
                  <param id="materialCoating1" enabled="T">Au</param>
                  <param id="thicknessCoating1" enabled="T">5</param>
                  <param id="blazeAngle" enabled="T">2.0</param>
                </object>
                <object name="DetectorAtFocus" type="Detector">
                  <param id="worldPosition" enabled="F">
                    <x>0</x>
                    <y>0</y>
                    <z>20</z>
                  </param>
                </object>
              </beamline>
            </lab>
            """),
        encoding="utf-8",
    )
    return rml_path


def test_read_grating_params_and_elements_after_first_grating(tmp_path: Path):
    rml_path = _write_grating_rml(tmp_path)

    grating_params = read_grating_params(rml_path)
    elements = elements_after_first_grating(rml_path)

    assert len(grating_params) == 1
    assert grating_params[0]["name"] == "PG"
    assert grating_params[0]["profile_type"] == "blaze"
    assert grating_params[0]["period_lpermm"] == 1200.0
    assert grating_params[0]["layer_material"] == "Au"
    assert grating_params[0]["layer_thickness_nm"] == 5.0
    assert grating_params[0]["energy_ev"] == 750.0
    assert elements == {"PG", "DetectorAtFocus"}


def test_compute_grating_efficiency_with_mocked_graxpy(tmp_path: Path, monkeypatch):
    rml_path = _write_grating_rml(tmp_path)
    captured = {}

    class DummyGrating:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    def run_simulation(**kwargs):
        captured["kwargs"] = kwargs
        return SimpleNamespace(orders=[0, 1], efficiency_all=[0.1, 0.42])

    dummy_grax = ModuleType("grax")
    dummy_grax.BlazedGrating = DummyGrating
    dummy_grax.run_simulation = run_simulation
    dummy_grax.NeviereOptions = lambda: SimpleNamespace(step_phase=0.02)
    monkeypatch.setitem(sys.modules, "grax", dummy_grax)

    results = compute_grating_efficiency(
        rml_path,
        fourier_orders=11,
        x_resolution_nm=0.2,
        z_resolution_nm=0.3,
    )

    result = results["PG"]
    assert result["energy_ev"] == 750
    assert result["grazing_angle_deg"] == 77.5
    assert result["diffraction_order"] == 1
    assert result["efficiency_p"] == 0.42
    assert result["fourier_orders"] == 11
    assert result["x_resolution_nm"] == 0.2
    assert result["z_resolution_nm"] == 0.3
    assert result["step_phase"] == 0.01
    assert result["solver"] == "neviere"
    assert result["convergence"] == "integration_checked"
    assert captured["kwargs"]["grating"].kwargs["period_lpermm"] == 1200
    assert captured["kwargs"]["polarization"] == "p"


def test_write_and_aggregate_grating_efficiency_csvs(tmp_path: Path):
    round_0 = tmp_path / "round_0"
    round_1 = tmp_path / "round_1"
    round_0.mkdir()
    round_1.mkdir()

    write_efficiency_csv(
        round_0 / "dummy.rml",
        {
            "PG": {
                "energy_ev": 750.0,
                "grazing_angle_deg": 77.5,
                "diffraction_order": 1,
                "efficiency_p": 0.42,
            }
        },
    )
    write_efficiency_csv(
        round_1 / "dummy.rml",
        {
            "PG": {
                "energy_ev": 760.0,
                "grazing_angle_deg": 77.0,
                "diffraction_order": 1,
                "efficiency_p": 0.43,
            }
        },
    )

    aggregated = aggregate_graxpy_results(tmp_path)
    df = pd.read_csv(aggregated)

    assert aggregated == tmp_path / "graxpy_efficiency.csv"
    assert df["grating_name"].tolist() == ["PG", "PG"]


def test_cumulative_efficiency_at_each_export(tmp_path, monkeypatch):
    from raypyng import graxpy_efficiency as module
    import xml.etree.ElementTree as ET
    from copy import deepcopy

    path = _write_grating_rml(tmp_path)
    xml = ET.parse(path)
    beamline = xml.find("beamline")
    second = deepcopy(beamline[1])
    second.set("name", "PG2")
    beamline.append(second)
    xml.write(path)
    results = {
        name: {
            "efficiency_p": value,
            "energy_ev": 750,
            "grazing_angle_deg": 10,
            "diffraction_order": 1,
        }
        for name, value in [("PG", 0.8), ("PG2", 0.5)]
    }
    monkeypatch.setattr(module, "_compute", lambda *a, **k: results)
    monkeypatch.setattr(module, "write_grating_snippet", lambda *a: None)
    corrections = module.export_efficiencies(
        path, fourier_orders=11, x_resolution_nm=0.1, z_resolution_nm=0.1
    )
    assert ("PG", "RawRaysIncoming") not in corrections
    for name in ("PG", "DetectorAtFocus"):
        assert corrections[name, "RawRaysOutgoing"].Efficiency.iloc[0] == 0.8
    assert corrections["PG2", "RawRaysIncoming"].Efficiency.iloc[0] == 0.8
    assert corrections["PG2", "RawRaysOutgoing"].Efficiency.iloc[0] == 0.4
    user_efficiency = pd.DataFrame({"Energy[eV]": [750, 850], "Efficiency": [0.6, 0.8]})
    with_user = module.export_efficiencies(path, user_efficiency=user_efficiency)
    assert ("Source", "RawRaysOutgoing") not in with_user
    assert with_user["PG", "RawRaysOutgoing"].Efficiency.tolist() == pytest.approx(
        [0.48, 0.64]
    )
    assert with_user["PG2", "RawRaysOutgoing"].Efficiency.tolist() == pytest.approx(
        [0.24, 0.32]
    )
    assert user_efficiency["Efficiency"].tolist() == [0.6, 0.8]


def test_solver_failure_propagates(tmp_path, monkeypatch):
    def fail(**kwargs):
        raise ValueError("solver failed")

    grax = ModuleType("grax")
    grax.BlazedGrating = fail
    grax.NeviereOptions = lambda: SimpleNamespace(step_phase=0.02)
    monkeypatch.setitem(sys.modules, "grax", grax)
    with pytest.raises(RuntimeError, match="PG") as caught:
        compute_grating_efficiency(_write_grating_rml(tmp_path))
    assert str(caught.value.__cause__) == "solver failed"


def test_rayx_point_propagates_requested_correction_failure(tmp_path, monkeypatch):
    from raypyng import graxpy_efficiency, rayx_runner
    from raypyng.simulate import run_rml_func_rayx

    def fail(*args, **kwargs):
        raise RuntimeError("graxpy failed for grating PG2")

    monkeypatch.setattr(rayx_runner, "_resolve_rayx_rml", lambda *args, **kwargs: None)
    monkeypatch.setattr(graxpy_efficiency, "export_efficiencies", fail)
    point = (
        str(tmp_path / "point.rml"),
        False,
        False,
        True,
        None,
        False,
        None,
        None,
        True,
        3,
        0.1,
        0.1,
    )
    with pytest.raises(RuntimeError, match="grating PG2"):
        run_rml_func_rayx((point, []))
    assert not list(tmp_path.glob("*.dat"))


def test_auto_without_grating_skips_graxpy(tmp_path, monkeypatch):
    from raypyng import graxpy_efficiency as module

    rml = _write_grating_rml(tmp_path)
    rml.write_text(rml.read_text().replace("Plane Grating", "Plane Mirror"))
    monkeypatch.setitem(sys.modules, "grax", None)
    assert module.export_efficiencies(rml, required=False) == {}
    assert not list(tmp_path.glob("*.csv"))
    with pytest.raises(ValueError, match="No grating"):
        module.export_efficiencies(rml)


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("Plane Grating", "Spherical Grating", "unsupported grating type"),
        ('comment="blaze"', 'comment="unknown"', "lineProfile"),
        ('id="alpha" enabled="T">12.5', 'id="alpha" enabled="T">90', "alpha"),
        ("</beamline>", "</beamline>", None),
    ],
)
def test_auto_validates_grating_before_importing_graxpy(
    tmp_path, monkeypatch, before, after, message
):
    from raypyng import graxpy_efficiency as module

    rml = _write_grating_rml(tmp_path)
    rml.write_text(rml.read_text().replace(before, after))
    monkeypatch.setitem(sys.modules, "grax", None)
    if message is None:
        with pytest.raises(ImportError, match=r"raypyng\[rayx\]"):
            module.export_efficiencies(rml, required=False)
    else:
        with pytest.raises(
            ValueError, match=rf"PG.*{message}.*graxpy_efficiency=False"
        ):
            module.export_efficiencies(rml, required=False)


@pytest.mark.parametrize("order", [0, -1, 1])
def test_signed_order_preserved(tmp_path, order):
    from raypyng.graxpy_efficiency import _selected_efficiency

    rml = _write_grating_rml(tmp_path)
    rml.write_text(
        rml.read_text().replace(
            'id="orderDiffraction" enabled="T">1',
            f'id="orderDiffraction" enabled="T">{order}',
        )
    )
    assert read_grating_params(rml)[0]["diffraction_order"] == order
    result = SimpleNamespace(orders=[-1, 0, 1], efficiency_all=[0.1, 0.2, 0.3])
    assert _selected_efficiency(result, order) == [0.1, 0.2, 0.3][order + 1]


def test_numerics_check_independent_settings_and_phase():
    from raypyng.graxpy_efficiency import _Numerics, _converge

    initial = _Numerics(12, 1, 0.5, 0.02)
    calls = []

    def solve(settings):
        calls.append(settings)
        # Opposite spatial errors cancel if the settings are refined together.
        x_error = 0.05 if settings.x_resolution_nm == 1 else 0
        z_error = -0.05 if settings.z_resolution_nm == 0.5 else 0
        mode_error = 0.05 if settings.fourier_orders == 12 else 0
        step_error = 0.05 if settings.step_phase == 0.02 else 0
        return 0.4 + x_error + z_error + mode_error + step_error

    settings, result = _converge(solve, initial, set())
    assert result == 0.4
    assert settings == _Numerics(41, 0.125, 0.0625, 0.005)
    assert _Numerics(12, 0.5, 0.5, 0.02) in calls
    assert _Numerics(12, 1, 0.25, 0.02) in calls


def test_convergence_accepts_small_absolute_error_and_bounds_failure():
    from raypyng.graxpy_efficiency import _Numerics, _converge

    initial = _Numerics(12, 1, 0.5, 0.02)
    settings, result = _converge(lambda s: 2e-5 * s.x_resolution_nm, initial, set())
    assert settings == _Numerics(18, 0.5, 0.25, 0.01)
    assert result == 1e-5
    with pytest.raises(ValueError, match="did not converge.*last change"):
        _converge(lambda s: s.fourier_orders / 100, initial, set())


@pytest.mark.parametrize(
    "mode, expected", [(None, [False]), (True, [True]), (False, [])]
)
@pytest.mark.parametrize("cache", [True, False])
def test_rayx_point_passes_graxpy_mode_after_preparation(
    tmp_path, monkeypatch, mode, expected, cache
):
    from raypyng import graxpy_efficiency, rayx_runner
    from raypyng.simulate import run_rml_func_rayx

    events = []
    calls = []
    monkeypatch.setattr(
        rayx_runner, "_resolve_rayx_rml", lambda *a, **k: events.append("prepare")
    )
    monkeypatch.setattr(
        rayx_runner,
        "RayXAPI",
        lambda **k: SimpleNamespace(
            load=lambda _path: events.append("load"), trace=lambda: None
        ),
    )

    def compute(*a, required, **k):
        assert events == ["prepare"]
        assert k["graxpy_cache"] is cache
        assert k.get("overrides") == (None if cache else {"PG": 0.7})
        calls.append(required)
        return {}

    monkeypatch.setattr(graxpy_efficiency, "export_efficiencies", compute)
    point = (
        str(tmp_path / "point.rml"),
        False,
        False,
        False,
        None,
        False,
        None,
        None,
        mode,
        None,
        None,
        None,
    )
    if not cache and mode is not False:
        point += (None, "native", False, {"PG": 0.7})
    run_rml_func_rayx((point, []))
    assert calls == expected
    assert events == ["prepare", "load"]


def test_vertical_facet_uses_sawtooth_reset(tmp_path):
    path = _write_grating_rml(tmp_path)
    original = path.read_text()
    path.write_text(
        original.replace(
            '<param id="blazeAngle" enabled="T">2.0</param>',
            '<param id="blazeAngle" enabled="T">2.0</param>'
            '<param id="aspectAngle" enabled="T">88</param>',
        )
    )
    assert read_grating_params(path)[0]["anti_blaze_angle_deg"] is None
    path.write_text(
        path.read_text().replace('enabled="T">88</param>', 'enabled="T">87</param>')
    )
    with pytest.raises(ValueError, match="invalid second facet"):
        read_grating_params(path)


def test_standard_vls_reads_aperture_and_coefficients_without_modifying_rml(tmp_path):
    path = _write_grating_rml(tmp_path)
    original = path.read_text().replace(
        '<param id="lineDensity"',
        '<param id="lineSpacing" enabled="T">1</param>'
        '<param id="vlsDefinition" enabled="T">0</param>'
        '<param id="totalLength" enabled="T">160</param>'
        '<param id="vlsParameter1" enabled="T">0.0001</param>'
        '<param id="lineDensity"',
    )
    path.write_text(original)
    params = read_grating_params(path)[0]
    assert params["period_lpermm"] == 1200
    assert params["density_model"] == "vls_uniform_aperture"
    assert params["vls_length_mm"] == 160
    assert params["vls_coefficients"] == (0.0001, 0, 0, 0, 0, 0)
    assert path.read_text() == original


def test_absolute_override_skips_graxpy_and_only_applies_downstream(
    tmp_path, monkeypatch
):
    from raypyng import graxpy_efficiency as module

    rml = _write_grating_rml(tmp_path)
    rml.write_text(rml.read_text().replace('comment="blaze"', 'comment="unknown"'))
    monkeypatch.setitem(sys.modules, "grax", None)
    pairs = module.export_efficiencies(rml, overrides={"PG": 0.25})
    assert ("Source", "RawRaysOutgoing") not in pairs
    assert ("PG", "RawRaysIncoming") not in pairs
    for name in ("PG", "DetectorAtFocus"):
        assert pairs[name, "RawRaysOutgoing"].Efficiency.iloc[0] == 0.25


def test_override_rejects_an_energy_outside_its_table(tmp_path):
    import logging

    from raypyng.simulate import Simulate

    path = _write_grating_rml(tmp_path)
    sim = Simulate(path)
    sim.grating_efficiency_overrides = {
        "PG": pd.DataFrame({"Energy[eV]": [750, 800], "Efficiency": [0.2, 0.3]})
    }
    source = sim.rml.beamline.Source
    sim.params = [{source.photonEnergy: [740]}]
    sim.exports = [{sim.rml.beamline.DetectorAtFocus: ["RawRaysOutgoing"]}]
    sim.simulation_name = "override"
    sim.sim_path = str(tmp_path)
    sim.logger = logging.getLogger(__name__)
    (tmp_path / "round_0").mkdir()
    with pytest.raises(ValueError, match="PG.*does not cover 740 eV"):
        sim._prepare_point({source.photonEnergy: 740}, 0, 0)


def test_prepared_ideal_grating_skips_efficiency_but_material_grating_requires_profile(tmp_path):
    path = _write_grating_rml(tmp_path)
    prepared = path.read_text().replace(
        '<param id="lineProfile" enabled="T"',
        '<param id="reflectivityType" enabled="T">0</param>'
        '<param id="fullEfficiency" enabled="T">0</param>'
        '<param id="lineProfile" enabled="F"',
    )
    path.write_text(prepared)
    assert read_grating_params(path) == []
    path.write_text(
        prepared.replace('id="reflectivityType" enabled="T">0', 'id="reflectivityType" enabled="T">1')
    )
    with pytest.raises(ValueError, match="lineProfile"):
        read_grating_params(path)


def test_shared_henke_samples_preserve_absorption_edge(tmp_path):
    rml = _write_grating_rml(tmp_path)
    rml.write_text(rml.read_text().replace(
        '<param id="thicknessCoating1"',
        '<param id="densityCoating1" enabled="T">19.3</param>'
        '<param id="atomicWeightCoating1">196.97</param>'
        '<param id="thicknessCoating1"',
    ))
    (tmp_path / "au.nff").write_text(
        "energy f1 f2\n700 40 4\n749.9 23 3\n750.1 24 11\n800 21 9\n"
    )
    ordinary = read_grating_params(rml)[0]
    assert "layer_material_table" not in ordinary
    shared = read_grating_params(rml, henke_dir=tmp_path)[0]
    energy, delta, beta = shared["layer_material_table"]
    assert energy == (749.9, 750.1)
    assert delta[0] == pytest.approx(415.252 * 19.3 * 23 / (196.97 * 749.9**2))
    assert beta[1] == pytest.approx(415.252 * 19.3 * 11 / (196.97 * 750.1**2))
    assert "substrate_material_table" not in shared
