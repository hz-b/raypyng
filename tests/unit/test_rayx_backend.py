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


def test_failed_preparation_preserves_input(tmp_path, monkeypatch):
    import sys
    from raypyng.rayx_runner import _resolve_rayx_rml

    path = tmp_path / "point.rml"
    path.write_text("<invalid/>")

    def fail(filename):
        raise ValueError("invalid geometry")

    monkeypatch.setitem(sys.modules, "rayx", SimpleNamespace(resolve_rml=fail))
    with pytest.raises(ValueError, match="invalid geometry"):
        _resolve_rayx_rml(path)
    assert path.read_text() == "<invalid/>"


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


def test_rayx_import_copy_flattens_resolved_frames_and_uses_central_count(tmp_path):
    import xml.etree.ElementTree as ET

    from raypyng.rayx_runner import _flatten_rayx_import_chapters

    path = tmp_path / "import.rml"
    path.write_text(
        '<lab><tracing><param id="numberRays">500000</param></tracing><beamline>'
        '<object name="SU"><opticalSourceProperties><param id="photonEnergy">300</param>'
        '</opticalSourceProperties><param id="numberRays">1</param></object>'
        '<object name="PG"><placement><param id="worldXdirection" enabled="F">'
        '<x>0.5</x></param></placement><opticalSurfaceProperties>'
        '<param id="orderDiffraction">1</param></opticalSurfaceProperties></object>'
        '</beamline></lab>'
    )
    _flatten_rayx_import_chapters(path)
    source, pg = ET.parse(path).findall("./beamline/object")
    assert [p.text for p in source.findall("param[@id='numberRays']")] == ["500000"]
    assert source.findtext("param[@id='photonEnergy']") == "300"
    assert pg.findtext("param[@id='worldXdirection']/x") == "0.5"
    assert pg.findtext("param[@id='orderDiffraction']") == "1"
    assert pg.find("param[@id='numberRays']") is None


def test_native_default_never_starts_rayui(tmp_path, monkeypatch):
    from pathlib import Path
    from raypyng import runner, simulate, rayx_runner

    def blocked(*args, **kwargs):
        pytest.fail("RAYX started Ray-UI")

    monkeypatch.setattr(runner.RayUIRunner, "run", blocked)
    path = Path(__file__).parents[1] / "data/rml/dipole.rml"
    sim = simulate.Simulate(str(path), engine="rayx")
    assert sim.rayx_prepare == "native"
    events = []
    monkeypatch.setattr(rayx_runner, "_resolve_rayx_rml", lambda f: events.append("resolve"))
    monkeypatch.setattr(rayx_runner, "RayXAPI", lambda **kw: SimpleNamespace(
        load=lambda f: events.append("load"), trace=lambda: events.append("trace")
    ))
    point = (str(tmp_path / "test.rml"), False, False, False, None, False,
             None, None, False, None, None, None, 42, sim.rayx_prepare)
    simulate.run_rml_func_rayx((point, []))
    assert events == ["resolve", "load", "trace"]
    with pytest.raises(ValueError, match="rayx_prepare"):
        simulate.Simulate(str(path), engine="rayx", rayx_prepare="ray-ui")


@pytest.mark.parametrize("operation", ["run", "rml_list"])
def test_incompatible_native_build_fails_before_setup(monkeypatch, operation):
    import sys
    from pathlib import Path
    from raypyng.simulate import Simulate
    from raypyng.rayx_runner import _require_rayx

    old = SimpleNamespace(
        get_info=lambda: dict(version="0.4.5.post6", cpp_module="/old/core.so",
                              material_priority="henke"),
        resolve_rml=None,
    )
    monkeypatch.setitem(sys.modules, "rayx", old)
    sim = Simulate(str(Path(__file__).parents[1] / "data/rml/dipole.rml"), engine="rayx")
    monkeypatch.setattr(sim, "_setup_simulation_environment",
                        lambda *a: pytest.fail("started an incompatible run"))
    with pytest.raises(RuntimeError, match=r"resolve_rml.*post6.*henke.*old/core.so.*PYTHONPATH"):
        getattr(sim, operation)()
    assert _require_rayx(native=False) is old


def test_selected_output_same_as_full_trace():
    from pathlib import Path
    rayx = pytest.importorskip("rayx")
    if not getattr(rayx, "selective_recording", False):
        pytest.skip("Requires selective recording support")
    fixture = Path(__file__).parents[2] / "rayx-python/tests/res/test.rml"
    api = RayXAPI(seed=73, prepared=True)
    api.load(str(fixture))
    target = api._beamline.elements[-1].name
    api.trace()
    expected = api.outgoing(target)
    api.trace(record_objects=[target])
    assert set(api._rays_df.object_id) <= {0, len(api._beamline.elements)}
    pd.testing.assert_frame_equal(api.outgoing(target), expected)


def test_worker_geometry_reuse_and_invalidation(tmp_path):
    import gzip
    import json
    from pathlib import Path
    from raypyng.rayx_runner import _resolve_rayx_rml

    rayx = pytest.importorskip("rayx")
    if not getattr(rayx, "passive_monitors", False):
        pytest.skip("Needs native geometry sessions")
    fixture = Path(__file__).parents[2] / "rayx-python/tests/res/cdr.json.gz"
    with gzip.open(fixture) as stream:
        rml = json.load(stream)["cases"]["001"]["rml"]
    path = tmp_path / "scan.rml"
    previous = None
    for energy, rays in [(1900, 2048), (500, 2048), (3500, 1024)]:
        path.write_text(rml.replace(">1900</param>", f">{energy}</param>", 1)
                       .replace(">20000</param>", f">{rays}</param>", 1))
        cached = RayXAPI(seed=105, threads=1)
        cached.scan_key = _resolve_rayx_rml(path)
        assert cached.scan_key is not None
        cached.load(str(path))
        if previous is not None:
            assert (cached._beamline is previous) == (rays == 2048)
        previous = cached._beamline
        target = "DetectorAtFocus"
        cached.trace(record_objects=[target])
        fresh = RayXAPI(seed=105, threads=1)
        fresh.load(str(path))
        fresh.trace(record_objects=[target])
        pd.testing.assert_frame_equal(cached.outgoing(target), fresh.outgoing(target), check_exact=True)
