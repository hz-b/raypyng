"""Run the checked-in optimization examples and publish their generated files unchanged."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/13_optimization"


def publish(run: Path, destination: Path) -> None:
    """Copy the generated report, its supporting files and compressed trace inputs."""
    for required in ("report.md", "traces.zip", "settings.json"):
        if not (run / required).is_file():
            raise FileNotFoundError(run / required)
    destination.mkdir(parents=True, exist_ok=True)
    for path in run.iterdir():
        if path.is_file():
            shutil.copyfile(path, destination / path.name)


def main():
    with tempfile.TemporaryDirectory() as folder:
        for name in ("m1_m3", "double_kb", "vls_grating"):
            run = Path(folder) / name
            subprocess.run(
                [sys.executable, str(EXAMPLES / f"{name}.py"), "--out", str(run)],
                check=True,
            )
            publish(run, EXAMPLES / "results" / name)


if __name__ == "__main__":
    main()
