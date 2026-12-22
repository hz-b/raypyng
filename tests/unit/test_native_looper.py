import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from raypyng import native_looper


@pytest.mark.parametrize("per_scan_exports", [True, False])
def test_one_native_table_maps_rows_back_to_original_point_ids(
    tmp_path, monkeypatch, per_scan_exports
):
    """A resumed round can skip arbitrary IDs; Looper numbers the submitted rows from zero."""
    calls = []

    class Runner:
        def __init__(self, **kwargs):
            pass

        def run(self):
            pass

        def kill(self):
            calls.append("kill")

    class API:
        def __init__(self, runner):
            pass

        def load(self, filename):
            assert Path(filename).name == "3_beamline.rml"
            return True

        def looper_validate(self, filename, timeout):
            assert Path(filename).is_file()

        def looper_run(self, filename, cbNewLine):
            calls.append("run")
            preset = json.loads(Path(filename).read_text())
            assert preset["execution"]["maxParallelJobs"] == 0
            assert preset["rows"] == [
                {"values": ["1000", "50"]},
                {"values": ["1002", "51"]},
            ]
            assert preset["exporter"]["enabledKeys"] == ["Detector:RawRaysOutgoing"]
            out = Path(preset["output"]["outputDir"])
            for index in range(2):
                directory = out / f"scan_{index:04d}"
                directory.mkdir()
                (directory / f"{directory.name}.rml").write_text(f"point {index}")
                export_dir = directory if per_scan_exports else out
                (
                    export_dir / f"loop_{index}_{index}_Detector-RawRaysOutgoing.csv"
                ).write_text(str(index))

        def quit(self):
            pass

    monkeypatch.setattr(native_looper, "RayUIRunner", Runner)
    monkeypatch.setattr(native_looper, "RayUIAPI", API)
    sim = SimpleNamespace(ray_path=None, _hide=True, raypyng_analysis=False)
    points = []
    for point in (3, 5):
        path = tmp_path / f"{point}_beamline.rml"
        path.write_text("input")
        points.append(
            (
                (str(path),),
                [("Detector", "RawRaysOutgoing", str(tmp_path), f"{point}_")],
            )
        )
    progress = []
    native_looper.run_scan(
        sim,
        points,
        [
            {"elementName": "Source", "parameterId": key}
            for key in ("numberRays", "photonEnergy")
        ],
        [{"values": ["1000", "50"]}, {"values": ["1002", "51"]}],
        SimpleNamespace(update=progress.append),
    )
    assert calls == ["run", "kill"]
    assert progress == [1, 1]
    for index, point in enumerate((3, 5)):
        assert (tmp_path / f"{point}_beamline.rml").read_text() == f"point {index}"
        assert (tmp_path / f"{point}_Detector-RawRaysOutgoing.csv").read_text() == str(
            index
        )


def test_modern_columns_bind_global_ray_count_and_chapter_angles():
    from raypyng.rml import RMLFile

    path = Path(__file__).parents[1] / "data" / "rml" / "rml2_group.rml"
    rml = RMLFile(str(path))
    dipole = rml.sources()[0]
    toroid = rml.beamline.Toroid
    rays, angle = native_looper.scan_columns(
        rml, (rml.number_rays(), toroid.grazingIncAngle)
    )
    assert rays["target"] == {
        "ownerKind": "element",
        "ownerUuid": dipole.attributes().original()["uuid"],
        "parameterId": "numberRays",
    }
    assert angle["target"]["ownerUuid"] == toroid.attributes().original()["uuid"]
    assert angle["unit"] == "deg"
