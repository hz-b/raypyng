import math
from pathlib import Path

import numpy as np
import pytest

from raypyng.pgm import (
    calculate_pgm_angles,
    calculate_pgm_geometry,
    update_pgm,
    update_pgms,
)
from raypyng.rml import RMLFile
from raypyng.simulate import Simulate

FIXTURE = Path(__file__).parents[1] / "manual_tests/rayx_comparison/test_dipole.rml"


@pytest.mark.parametrize(
    "energy,alpha,beta,theta",
    [
        (200, 86.54015303892187, -82.19596669425584, 5.631940133411149),
        (1500, 88.73426235819433, -87.15114823608504, 2.057294702860318),
        (2200, 88.95475548250838, -87.64766949452502, 1.698787511483303),
    ],
)
def test_angles_match_rayui_reference(energy, alpha, beta, theta):
    actual = calculate_pgm_angles(energy, 1200, 2.25)
    assert actual.alpha_deg == pytest.approx(alpha, abs=1e-10)
    assert actual.beta_deg == pytest.approx(beta, abs=1e-10)
    assert actual.mirror_grazing_deg == pytest.approx(theta, abs=1e-10)


@pytest.mark.parametrize(
    "energy,density,cff,order",
    [
        (200, 600, 1.5, 1),
        (500, 1200, 2.25, 2),
        (2200, 2400, 4, 3),
        (1500, 1200, 0.7, -1),
    ],
)
def test_grating_equation_and_chief_ray(energy, density, cff, order):
    origin = np.array([3.0, 5.0, 7.0])
    direction = np.array([-0.03, 0.04, 1.0])
    direction /= np.linalg.norm(direction)
    up = np.cross(direction, [1.0, 0, 0])
    up /= np.linalg.norm(up)
    target = origin + 3500 * direction + 20 * up
    g = calculate_pgm_geometry(
        energy,
        density,
        cff,
        order,
        incoming_origin=origin,
        incoming_direction=direction,
        grating_position=target,
    )
    for frame in [g.mirror_orientation, g.grating_orientation]:
        np.testing.assert_allclose(frame.T @ frame, np.eye(3), atol=1e-14)
        assert np.linalg.det(frame) == pytest.approx(1)
    normal = g.mirror_orientation[:, 1]
    reflected = direction - 2 * np.dot(direction, normal) * normal
    np.testing.assert_allclose(
        (target - g.mirror_position) / g.distance_mirror_grating_mm,
        reflected,
        atol=1e-12,
    )
    local = g.grating_orientation.T @ reflected
    local[2] -= order * 0.0012398419843320026 * density / energy
    local[1] = math.sqrt(1 - local[0] ** 2 - local[2] ** 2)
    np.testing.assert_allclose(g.grating_orientation @ local, direction, atol=1e-11)
    assert math.cos(math.radians(g.angles.beta_deg)) / math.cos(
        math.radians(g.angles.alpha_deg)
    ) == pytest.approx(cff, rel=1e-8)


@pytest.mark.parametrize(
    "args",
    [
        (0, 1200, 2.25, 1),
        (1500, -1200, 2.25, 1),
        (1500, 1200, 1, 1),
        (1500, 1200, 2.25, 0),
        (1500, 1200, 2.25, -1),
        (float("nan"), 1200, 2.25, 1),
        (1500, 1200, 2.25, 1.5),
        (0.01, 1200, 2.25, 1),
    ],
)
def test_invalid_angles(args):
    with pytest.raises(ValueError):
        calculate_pgm_angles(*args)


def test_update_writes_both_frames_and_moves_mirror_idempotently():
    rml = RMLFile(str(FIXTURE))
    before = rml.xml()
    first = update_pgm(rml, "PremirrorM2", "PG", energy_eV=200)
    assert rml.xml() != before
    assert float(rml.beamline.Dipole.photonEnergy.cdata) == 200
    assert first.distance_to_mirror_mm == pytest.approx(3399.579132582164, abs=0.002)
    assert first.distance_mirror_grating_mm == pytest.approx(
        102.3931179960378, abs=0.002
    )
    second = update_pgm(rml, rml.beamline.PremirrorM2, rml.beamline.PG)
    np.testing.assert_allclose(
        first.mirror_position, second.mirror_position, atol=1e-11
    )
    np.testing.assert_allclose(
        first.grating_orientation, second.grating_orientation, atol=1e-14
    )
    third = update_pgm(rml, "PremirrorM2", "PG", energy_eV=2200)
    assert np.linalg.norm(third.mirror_position - first.mirror_position) > 200
    np.testing.assert_allclose(
        third.grating_position, first.grating_position, atol=1e-11
    )


def test_invalid_update_is_atomic():
    rml = RMLFile(str(FIXTURE))
    before = rml.xml()
    with pytest.raises(ValueError):
        update_pgm(rml, "PremirrorM2", "PG", energy_eV=200, cff=1)
    assert rml.xml() == before


def test_simulate_prepares_each_scan_point_without_mutating_template(tmp_path):
    pytest.importorskip("rayx")
    sim = Simulate(str(FIXTURE), engine="rayx")
    sim.params = [{sim.rml.beamline.Dipole.photonEnergy: [200, 2200]}]
    sim.path = str(tmp_path)
    sim.simulation_name = "pgm"
    original_position = sim.rml.beamline.PremirrorM2.worldPosition.z.cdata
    signature = sim._repeat_signature()
    sim.rml_list()
    files = sim.sim_list_path
    assert len(files) == 2
    for path in files:
        point = RMLFile(path)
        energy = float(point.beamline.Dipole.photonEnergy.cdata)
        angles = calculate_pgm_angles(energy, 1200, 2.25)
        assert float(point.beamline.PremirrorM2.grazingIncAngle.cdata) == pytest.approx(
            angles.mirror_grazing_deg
        )
    assert sim.rml.beamline.PremirrorM2.worldPosition.z.cdata == original_position
    assert sim._repeat_signature() == signature


def test_high_energy_angle_solution_is_stable():
    angles = calculate_pgm_angles(1e8, 1200, 2.25)
    assert 0 < angles.grazing_alpha_deg < angles.grazing_beta_deg < 0.1


def test_missing_frame_component_does_not_partially_update():
    rml = RMLFile(str(FIXTURE))
    direction = rml.beamline.PG.worldZdirection
    direction._children.remove(direction.z)
    direction.__dict__.pop("z", None)
    before = rml.xml()
    with pytest.raises(AttributeError):
        update_pgm(rml, "PremirrorM2", "PG", energy_eV=500)
    assert rml.xml() == before


def test_automatic_detection_uses_mount_markers_not_names():
    rml = RMLFile(str(FIXTURE))
    rml.beamline.PremirrorM2.attributes()["name"] = "Renamed mirror"
    rml.beamline.PG.attributes()["name"] = "Renamed grating"
    rml.beamline.Dipole.photonEnergy.cdata = "200"
    geometries = update_pgms(rml)
    assert len(geometries) == 1
    assert geometries[0].angles.mirror_grazing_deg == pytest.approx(5.631940133411149)


def test_manual_mount_is_not_automatically_reconfigured():
    rml = RMLFile(str(FIXTURE))
    rml.beamline.PremirrorM2.systemMount.cdata = "0"
    rml.beamline.PG.systemMount.cdata = "0"
    before = rml.xml()
    assert update_pgms(rml) == []
    assert rml.xml() == before


@pytest.mark.parametrize("which", ["PremirrorM2", "PG"])
def test_incomplete_marked_pair_is_rejected(which):
    rml = RMLFile(str(FIXTURE))
    getattr(rml.beamline, which).systemMount.cdata = "0"
    before = rml.xml()
    with pytest.raises(ValueError, match="SX700"):
        update_pgms(rml)
    assert rml.xml() == before


def test_rayui_file_generation_keeps_native_geometry_preparation(tmp_path):
    sim = Simulate(str(FIXTURE), engine="ray-ui")
    sim.params = [{sim.rml.beamline.Dipole.photonEnergy: [200]}]
    sim.path = str(tmp_path)
    sim.simulation_name = "native"
    before = sim.rml.beamline.PremirrorM2.worldPosition.z.cdata
    sim.rml_list()
    point = RMLFile(sim.sim_list_path[0])
    assert point.beamline.PremirrorM2.worldPosition.z.cdata == before


def test_rayx_updates_all_pgm_scan_inputs_automatically(tmp_path):
    pytest.importorskip("rayx")
    sim = Simulate(str(FIXTURE), engine="rayx")
    b = sim.rml.beamline
    sim.params = [
        {b.Dipole.photonEnergy: [500, 1500]},
        {b.PG.cFactor: [1.5, 2.25]},
        {b.PG.lineDensity: [600, 1200]},
        {b.PG.orderDiffraction: [1, 2]},
    ]
    sim.path = str(tmp_path)
    sim.simulation_name = "automatic"
    sim.rml_list()
    assert len(sim.sim_list_path) == 16
    for path in sim.sim_list_path:
        point = RMLFile(path)
        grating = point.beamline.PG
        angles = calculate_pgm_angles(
            float(point.beamline.Dipole.photonEnergy.cdata),
            float(grating.lineDensity.cdata),
            float(grating.cFactor.cdata),
            int(grating.orderDiffraction.cdata),
        )
        assert float(point.beamline.PremirrorM2.grazingIncAngle.cdata) == pytest.approx(
            angles.mirror_grazing_deg
        )


def test_cached_rayx_input_is_reconfigured(tmp_path):
    pytest.importorskip("rayx")
    sim = Simulate(str(FIXTURE), engine="rayx")
    sim.params = [{sim.rml.beamline.Dipole.photonEnergy: [200]}]
    sim.path = str(tmp_path)
    sim.simulation_name = "cached"
    sim.rml_list()
    path = sim.sim_list_path[0]
    point = RMLFile(path)
    point.beamline.Dipole.photonEnergy.cdata = "2200"
    point.beamline.PremirrorM2.grazingIncAngle.cdata = "999"
    point.write(path)
    sim.rml_list(overwrite_rml=False)
    corrected = RMLFile(path)
    assert float(corrected.beamline.Dipole.photonEnergy.cdata) == 2200
    assert float(corrected.beamline.PremirrorM2.grazingIncAngle.cdata) == pytest.approx(
        1.698787511483303
    )


QMAP_FIXTURE = (
    Path(__file__).parents[1]
    / "manual_tests/parity/fixtures/beamlines/si3-qmap/rml/QMAP.rml"
)


@pytest.mark.parametrize(
    "energy, grazing_alpha, grazing_beta",
    [
        (150, 0.7477037309756156, 5.757449573140107),
        (300, 2.000439448096301, 4.504713856019421),
        (900, 2.835227115567889, 3.669926188547805),
    ],
)
def test_qmap_constant_deviation_matches_native(energy, grazing_alpha, grazing_beta):
    rml = RMLFile(str(QMAP_FIXTURE))
    geometry = update_pgm(rml, "M2", "PG", energy_eV=energy)
    assert geometry.angles.grazing_alpha_deg == pytest.approx(grazing_alpha, abs=1e-4)
    assert geometry.angles.grazing_beta_deg == pytest.approx(grazing_beta, abs=1e-4)
    assert geometry.angles.mirror_grazing_deg == pytest.approx(
        3.252576652057854, abs=1e-4
    )
    expected_position = [-85.88014204748076, 0.0, 26779.630309002998]
    assert np.linalg.norm(geometry.mirror_position - expected_position) < 0.01
    incoming = geometry.mirror_position - np.array([0, 0, 23500])
    incoming /= np.linalg.norm(incoming)
    reflected = geometry.grating_position - geometry.mirror_position
    reflected /= np.linalg.norm(reflected)
    normal = geometry.mirror_orientation[:, 1]
    np.testing.assert_allclose(
        reflected, incoming - 2 * np.dot(incoming, normal) * normal, atol=1e-12
    )
    diffracted = geometry.grating_orientation.T @ reflected
    diffracted[2] -= 0.0012398419843320026 * 600 / energy
    diffracted[1] = math.sqrt(1 - diffracted[0] ** 2 - diffracted[2] ** 2)
    np.testing.assert_allclose(
        geometry.grating_orientation @ diffracted, incoming, atol=1e-11
    )


def test_qmap_rejects_nonphysical_constant_deviation_without_writing():
    rml = RMLFile(str(QMAP_FIXTURE))
    before = rml.xml()
    with pytest.raises(
        ValueError, match="constant deviation .*100 eV.*positive grazing angles"
    ):
        update_pgm(rml, "M2", "PG", energy_eV=100)
    assert rml.xml() == before


def test_sx700_inclined_exit_preserves_diffraction_angles():
    rml = RMLFile(str(FIXTURE))
    rml.beamline.PG.premirrorMountPsi0.cdata = "-1.2"
    g = update_pgm(rml, "PremirrorM2", "PG", energy_eV=2200, line_density=500, cff=1.6)
    assert g.angles.mirror_grazing_deg == pytest.approx(0.8156534311609676)
    assert g.distance_mirror_grating_mm == pytest.approx(
        float(rml.beamline.PG.pimpaleY0.cdata) / math.sin(math.radians(2 * 0.8156534311609676))
    )
    incident = g.grating_position - g.mirror_position
    incident /= np.linalg.norm(incident)
    tangent = g.grating_orientation[:, 2]
    assert np.dot(incident, tangent) == pytest.approx(math.cos(math.radians(1.0889012253)))
