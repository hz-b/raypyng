"""RayX adapter contracts without a compiled engine dependency."""
from types import SimpleNamespace
import pandas as pd
import pytest
from raypyng.rayx_runner import RayXAPI


def test_outgoing_uses_success_events_and_intensity():
    api = RayXAPI(seed=42)
    api._beamline = SimpleNamespace(sources=[SimpleNamespace(name="Source")], elements=[SimpleNamespace(name="Detector")])
    api._rays_df = pd.DataFrame({
        "object_id": [0, 0, 1, 1], "path_id": [0, 1, 0, 1],
        "path_event_id": [0, 0, 1, 1], "event_type": [1, 1, 2, 4],
        "electric_field_x": [1, 1, .5, 0], "electric_field_y": [0]*4,
        "electric_field_z": [0]*4, "position_x": [0]*4,
        "position_y": [0]*4, "energy": [100]*4,
        "direction_x": [0]*4, "direction_y": [0]*4, "direction_z": [1]*4,
    })
    out = api.outgoing("Detector")
    assert len(out) == 1
    assert out.Detector_RN.tolist() == [0]
    assert out.Detector_PathEventID.tolist() == [1]
    assert out.Detector_EventType.tolist() == [2]
    assert out.Detector_W.iloc[0] == pytest.approx(.25)
    api._rays_df.loc[2, "event_type"] = 4
    assert api.outgoing("Detector").empty
    with pytest.raises(ValueError):
        api.outgoing("missing")
    with pytest.raises(NotImplementedError):
        api.outgoing("Detector", "RawRaysIncoming")


def test_trace_requests_sequential_cpu(monkeypatch):
    from raypyng import rayx_runner
    captured = {}
    def trace(**kwargs):
        captured.update(kwargs)
        return 'rays'
    fake = SimpleNamespace(DeviceType=SimpleNamespace(Cpu='cpu'), rays_to_df=lambda rays: rays)
    monkeypatch.setattr(rayx_runner, '_require_rayx', lambda: fake)
    api = RayXAPI(seed=17)
    api._beamline = SimpleNamespace(trace=trace)
    api.trace()
    assert captured == dict(sequential=True, seed=17, device_type='cpu')
    assert api._rays_df == 'rays'


def test_rayx_csv_preserves_stage_independent_path_id(tmp_path):
    api = RayXAPI()
    api._beamline = SimpleNamespace(
        sources=[SimpleNamespace(name="Source")],
        elements=[SimpleNamespace(name="Slit"), SimpleNamespace(name="Detector")],
    )
    api._rays_df = pd.DataFrame(
        {
            # Deliberately shuffled and with one path absorbed at the slit.
            "object_id": [2, 0, 1, 0, 1],
            "event_type": [2, 1, 4, 1, 2],
            "path_id": [27, 38, 38, 27, 27],
            "path_event_id": [2, 0, 1, 0, 1],
            "energy": [100] * 5,
            "position_x": [0] * 5,
            "position_y": [0] * 5,
            "direction_x": [0] * 5,
            "direction_y": [0] * 5,
            "direction_z": [1] * 5,
            "electric_field_x": [0.5, 1, 0, 1, 1],
            "electric_field_y": [0] * 5,
            "electric_field_z": [0] * 5,
        }
    )
    for element in ("Source", "Slit", "Detector"):
        api.export(element, "RawRaysOutgoing", tmp_path, "0_")
    slit = pd.read_csv(tmp_path / "0_Slit-RawRaysOutgoing.csv", sep="\t", skiprows=1)
    detector = pd.read_csv(tmp_path / "0_Detector-RawRaysOutgoing.csv", sep="\t", skiprows=1)
    assert slit.Slit_RN.tolist() == detector.Detector_RN.tolist() == [27]
    assert slit.Slit_PathEventID.tolist() == [1]
    assert detector.Detector_PathEventID.tolist() == [2]
    assert detector.Detector_W.tolist() == pytest.approx([0.25])


def test_failed_preparation_restores_requested_rays(tmp_path, monkeypatch):
    from pathlib import Path
    from shutil import copyfile
    from raypyng import runner
    from raypyng.rml import RMLFile
    from raypyng.rayx_runner import _rayui_update_rml
    path = tmp_path / 'point.rml'
    copyfile(Path(__file__).parents[1] / 'manual_tests/rayx_comparison/test_dipole.rml', path)
    before = RMLFile(str(path)).beamline.Dipole.numberRays.cdata
    def fail(**kwargs):
        raise RuntimeError('cannot start RAY-UI')
    monkeypatch.setattr(runner, 'RayUIRunner', fail)
    with pytest.raises(RuntimeError, match='cannot start'):
        _rayui_update_rml(str(path))
    assert RMLFile(str(path)).beamline.Dipole.numberRays.cdata == before


def test_xy_design_plane_restores_position_and_direction_axes():
    api = RayXAPI()
    api._beamline = SimpleNamespace(sources=[SimpleNamespace(name='Source')], elements=[SimpleNamespace(name='Slit')])
    api._xy_elements = {'Slit'}
    api._rays_df = pd.DataFrame({
        'object_id': [0, 1], 'event_type': [1, 2], 'path_id': [0, 0],
        'path_event_id': [0, 1], 'energy': [100, 100],
        'position_x': [1, 2], 'position_y': [3, 0], 'position_z': [4, -5],
        'direction_x': [.1, .2], 'direction_y': [.3, .9], 'direction_z': [.8, -.4],
        'electric_field_x': [1, 1], 'electric_field_y': [0, 0], 'electric_field_z': [0, 0],
    })
    out = api.outgoing('Slit').iloc[0]
    assert out.Slit_OX == 2
    assert out.Slit_OY == -5
    assert out.Slit_DY == -.4
    assert out.Slit_DZ == .9
    source = api.outgoing('Source').iloc[0]
    assert source.Source_OY == 3
    assert source.Source_DY == .3
    assert source.Source_DZ == .8


def test_real_engine_xy_planes_match_design_axes():
    from pathlib import Path
    rayx = pytest.importorskip('rayx')
    fixture = Path(__file__).parents[2] / 'rayx-python/tests/res/test.rml'
    if not fixture.exists():
        pytest.skip('Local RayX fixture unavailable')
    api = RayXAPI(seed=42, prepared=True)
    api.load(str(fixture))
    api.trace()
    xy = [element for element in api._beamline.elements if element.designPlane == rayx.DesignPlane.XY]
    assert xy
    for element in xy:
        out = api.outgoing(element.name)
        idx = len(api._beamline.sources) + list(api._beamline.elements).index(element)
        expected = api._rays_df[(api._rays_df.object_id == idx) & (api._rays_df.event_type == 2)]
        expected = expected.set_index('path_id').loc[out[f'{element.name}_RN']]
        assert len(out) > 0
        assert out[f'{element.name}_OY'].tolist() == expected.position_z.tolist()
        assert out[f'{element.name}_DY'].tolist() == expected.direction_z.tolist()
        assert out[f'{element.name}_DZ'].tolist() == expected.direction_y.tolist()
