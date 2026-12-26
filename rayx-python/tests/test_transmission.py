"""Regression tests for material, grating and equal-photon transmission."""
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import rayx

FIXTURE = Path(__file__).parent / 'res/dipole_transmission.rml'


def trace(path):
    beamline = rayx.import_beamline(str(path))
    rays = beamline.trace(sequential=True, seed=42, device_type=rayx.DeviceType.Cpu)
    frame = rayx.rays_to_df(rays)
    frame['intensity'] = sum(np.abs(frame[f'electric_field_{axis}']) ** 2 for axis in 'xyz')
    return beamline, frame


def test_dipole_emits_equal_intensity_photons():
    _, frame = trace(FIXTURE)
    source = frame[(frame.object_id == 0) & (frame.event_type == 1)]
    np.testing.assert_allclose(source.intensity, 1, atol=1e-12)


def test_mirror_materials_layer_order_and_grating_loss():
    beamline, frame = trace(FIXTURE)
    previous = frame[(frame.object_id == 0) & (frame.event_type == 1)].set_index('path_id')
    ranges = {'M1': (.85, .90), 'PremirrorM2': (.44, .48), 'PG': (.999999, 1.000001)}
    for index, element in enumerate(beamline.elements, 1):
        current = frame[(frame.object_id == index) & (frame.event_type == 2)].set_index('path_id')
        if element.name in ranges:
            retention = current.intensity / previous.intensity.reindex(current.index)
            low, high = ranges[element.name]
            assert low < retention.median() < high
        previous = current


def test_perfect_uncoated_elements_preserve_photon_intensity(tmp_path):
    tree = ET.parse(FIXTURE)
    for node in tree.findall('.//param'):
        if node.get('id') in ('reflectivityType', 'surfaceCoating'):
            node.text = '0'
    path = tmp_path / 'perfect.rml'
    tree.write(path)
    beamline, frame = trace(path)
    outgoing = frame[frame.event_type.isin([1, 2])]
    np.testing.assert_allclose(outgoing.intensity, 1, atol=1e-10)
    detector = frame[(frame.object_id == len(beamline.elements)) & (frame.event_type == 2)]
    assert len(detector) > 0


def test_dipole_vertical_emission_depends_on_bending_radius(tmp_path):
    tree = ET.parse(FIXTURE)
    for node in tree.findall('.//param'):
        if node.get('id') == 'bendingRadius':
            node.text = '8.7'
    path = tmp_path / 'larger_radius.rml'
    tree.write(path)
    _, original = trace(FIXTURE)
    _, larger_radius = trace(path)
    original_source = original[(original.object_id == 0) & (original.event_type == 1)]
    larger_source = larger_radius[(larger_radius.object_id == 0) & (larger_radius.event_type == 1)]
    # Critical energy scales as E_electron**3 / radius. It must not be a
    # constant independent of the configured bending magnet.
    assert original_source.direction_y.std() > 1.1 * larger_source.direction_y.std()


def test_dipole_energy_spread_units(tmp_path):
    _, percentage = trace(FIXTURE)
    source = percentage[(percentage.object_id == 0) & (percentage.event_type == 1)]
    assert 1.49 < np.ptp(source.energy.to_numpy()) <= 1.5
    tree = ET.parse(FIXTURE)
    for node in tree.findall('.//param'):
        if node.get('id') == 'energySpreadUnit':
            node.text = '0'
            node.set('comment', 'eV')
    path = tmp_path / 'absolute.rml'
    tree.write(path)
    _, absolute = trace(path)
    source = absolute[(absolute.object_id == 0) & (absolute.event_type == 1)]
    assert .099 < np.ptp(source.energy.to_numpy()) <= .1


def test_dipole_rejection_envelope_matches_angular_spectrum():
    special = pytest.importorskip('scipy.special')
    constants = pytest.importorskip('scipy.constants')
    _, frame = trace(FIXTURE)
    source = frame[(frame.object_id == 0) & (frame.event_type == 1)]
    gamma = 1.7e9 * constants.e / (constants.m_e * constants.c**2)
    critical_eV = 1.5 * constants.hbar * constants.c * gamma**3 / (4.35 * constants.e)
    psi = np.linspace(-.002, .002, 20001)
    angular = (gamma * psi)**2
    argument = .5 * (1500 / critical_eV) * (1 + angular)**1.5
    density = (1 + angular)**2 * (special.kv(2/3, argument)**2
               + angular/(1+angular) * special.kv(1/3, argument)**2)
    expected_sigma = np.sqrt(np.trapezoid(psi**2 * density, psi) / np.trapezoid(density, psi))
    measured_sigma = np.std(np.arcsin(source.direction_y.to_numpy()))
    assert measured_sigma == pytest.approx(expected_sigma, rel=.03)


def test_inactive_top_layer_is_not_imported(tmp_path):
    tree = ET.parse(FIXTURE)
    for node in tree.findall('.//param'):
        if node.get('id') == 'surfaceCoating' and node.text == '3':
            node.text = '2'
        if node.get('id', '').startswith('roughness'):
            node.text = '0'
    inactive = tmp_path / 'inactive.rml'
    tree.write(inactive)
    for node in tree.findall('.//param'):
        if node.get('id') == 'surfaceCoating' and node.text == '2':
            node.text = '3'
        if node.get('id') == 'thicknessTopLayer':
            node.text = '0'
    zero_thickness = tmp_path / 'zero_thickness.rml'
    tree.write(zero_thickness)
    _, a = trace(inactive)
    _, b = trace(zero_thickness)
    np.testing.assert_array_equal(a.path_id, b.path_id)
    np.testing.assert_allclose(a.intensity, b.intensity, rtol=1e-10, atol=1e-12)


def test_multilayer_short_stack_boundary(tmp_path):
    """Splitting a smooth film into identical sublayers preserves the field."""
    tree = ET.parse(FIXTURE)
    beamline = tree.find('beamline')
    source, mirror = beamline.findall('object')[:2]
    assert mirror.get('name') == 'M1'
    for obj in beamline.findall('object')[2:]:
        beamline.remove(obj)
    source.find("param[@id='numberRays']").text = '128'
    mirror.find("param[@id='surfaceCoating']").text = '2'
    for field in ('roughnessCoating1', 'roughnessCoating2', 'roughnessSubstrate'):
        mirror.find(f"param[@id='{field}']").text = '0'
    material = mirror.findtext("param[@id='materialCoating2']")
    thickness = float(mirror.findtext("param[@id='thicknessCoating2']"))
    reference = None
    for layers in (2, 8, 9):
        mirror.find("param[@id='numberLayer']").text = str(layers)
        for i in range(2, layers + 1):
            for key, value in [('materialCoating', material),
                               ('thicknessCoating', thickness / (layers - 1)),
                               ('roughnessCoating', 0)]:
                name = f'{key}{i}'
                node = mirror.find(f"param[@id='{name}']")
                if node is None:
                    node = ET.SubElement(mirror, 'param', id=name, enabled='T')
                node.text = str(value)
        path = tmp_path / f'stack-{layers}.rml'
        tree.write(path)
        _, frame = trace(path)
        rays = frame[(frame.object_id == 1) & (frame.event_type == 2)]
        fields = rays[[f'electric_field_{axis}' for axis in 'xyz']].to_numpy()
        assert len(fields) and np.isfinite(fields).all()
        if reference is None:
            reference = fields
        else:
            np.testing.assert_allclose(fields, reference, rtol=1e-10, atol=1e-12)
