"""Regression tests for nominal-energy sampling of the Simple Undulator."""

from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import rayx


FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "extern/rayx/Intern/rayx-core/tests/input/simpleUndulator.rml"
)


@pytest.fixture
def source_rml(tmp_path):
    tree = ET.parse(FIXTURE)
    beamline = tree.find(".//beamline")
    source, *optics = beamline.findall("object")
    for optic in optics:
        beamline.remove(optic)
    params = {param.get("id"): param for param in source.findall("param")}

    def write(**settings):
        for name, value in settings.items():
            params[name].text = str(value)
        path = tmp_path / "source.rml"
        tree.write(path, encoding="utf-8")
        return path

    return write


def emit(path):
    beamline = rayx.import_beamline(str(path))
    rays = beamline.trace(
        sequential=True, seed=8675309, device_type=rayx.DeviceType.Cpu
    )
    frame = rayx.rays_to_df(rays)
    return frame.loc[frame["event_type"] == 1]


@pytest.mark.parametrize("sigma_type", [0, 1, 6])
def test_undulator_source_moments(source_rml, sigma_type):
    energy, length = 500.0, 4.0
    count = 50_000
    emitted = emit(
        source_rml(
            photonEnergy=energy,
            numberRays=count,
            undulatorLength=length,
            sigmaType=sigma_type,
            electronSigmaX=17.15,
            electronSigmaY=2.43,
            electronSigmaXs=5.72,
            electronSigmaYs=0.81,
        )
    )
    fields = [
        "position_x",
        "position_y",
        "direction_x",
        "direction_y",
        "direction_z",
        "energy",
    ]
    assert len(emitted) == count
    assert np.isfinite(emitted[fields]).all().all()
    wavelength_nm = 1239.841984 / energy
    photon_sigma, photon_sigma_prime = 0.0, 0.0
    if sigma_type == 0:
        photon_sigma = np.sqrt(2 * wavelength_nm * length * 1e3) / (2 * np.pi)
        photon_sigma_prime = np.sqrt(wavelength_nm * 1e3 / (2 * length))
    elif sigma_type == 1:
        photon_sigma = 3 * np.sqrt(wavelength_nm * length * 1e3) / (4 * np.pi)
        photon_sigma_prime = 0.53 * np.sqrt(wavelength_nm * 1e3 / length)
    expected = [
        np.hypot(17.15, photon_sigma) * 1e-3,
        np.hypot(2.43, photon_sigma) * 1e-3,
        np.hypot(5.72, photon_sigma_prime) * 1e-6,
        np.hypot(0.81, photon_sigma_prime) * 1e-6,
    ]
    np.testing.assert_allclose(emitted[fields[:4]].std(ddof=0), expected, rtol=0.03)
    np.testing.assert_array_equal(emitted["energy"], energy)


@pytest.mark.parametrize("invalid", [dict(photonEnergy=0), dict(undulatorLength=0)])
def test_undulator_rejects_invalid_diffraction_inputs(source_rml, invalid):
    with pytest.raises(
        ValueError, match="positive finite photon energy and undulator length"
    ):
        emit(source_rml(**invalid))
