"""Load producer definitions without running their full sweeps."""

from collections import defaultdict
from contextlib import contextmanager
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

from cases import entries

import matplotlib.pyplot as plt
import numpy as np
from raypyng import Simulate


@contextmanager
def producer_environment(root, script, arguments):
    directory = (root / script).parent
    original = Path.cwd()
    local_modules = {"parameter", "runtime"} | {p.stem for p in directory.glob("*.py")}
    saved = {
        name: sys.modules.pop(name) for name in local_modules if name in sys.modules
    }
    paths = [str(directory), str(root / "src"), str(root / "undulator/src")]
    env = {"B3_CDR_FORCE": "true", "B3_CDR_ROUNDS_FACTOR": "1"}
    with patch.object(sys, "argv", [str(root / script), *arguments]):
        with patch.object(sys, "path", paths + sys.path), patch.dict(os.environ, env):
            os.environ.pop("B3_CDR_TARGET_ROUNDS", None)
            os.chdir(directory)
            try:
                yield
            finally:
                os.chdir(original)
                for name in local_modules:
                    sys.modules.pop(name, None)
                sys.modules.update(saved)


def load(root, pattern=""):
    """Yield the actual Simulate objects and their original run arguments."""
    results = defaultdict(list)
    for script, arguments in entries():
        if pattern not in str(script):
            continue
        captured = []
        with producer_environment(root, script, arguments):
            with patch.object(
                Simulate, "run", lambda sim, **kwargs: captured.append((sim, kwargs))
            ):
                with patch.object(plt, "savefig"), patch.object(plt, "show"):
                    runpy.run_path(str(root / script), run_name="__main__")
                plt.close("all")
        if not captured:
            raise RuntimeError(f"No simulation in {script} {arguments}")
        results[str(script)].extend((arguments, sim, kw) for sim, kw in captured)
    return results


def parameter_name(param):
    return f"{param._parent['name']}.{param['id']}"


def distinct_points(sim):
    unique = {}
    for point in sim.sp.simulation_parameters_generator():
        serialized = tuple((parameter_name(p), str(v)) for p, v in point.items())
        unique.setdefault(serialized, point)
    return list(unique.values())


def representative(sim, points, count):
    """Anchor endpoints and design energy, then maximize scaled parameter coverage."""
    if len(points) <= count:
        return list(range(len(points)))
    columns = list(points[0])
    dimensions = []
    for param in columns:
        values = [point[param] for point in points]
        try:
            values = np.array(values, dtype=float)
            span = np.ptp(values)
            if span > 0:
                dimensions.append((values - values.min()) / span)
        except (ValueError, TypeError):
            for level in sorted(set(map(str, values))):
                dimensions.append(
                    np.array([str(value) == level for value in values], dtype=float)
                )
    features = np.array(dimensions).T
    energy = next((p for p in columns if p["id"] == "photonEnergy"), None)
    if energy is None:
        chosen = [0, len(points) - 1]
    else:
        ev = np.array([point[energy] for point in points], dtype=float)
        chosen = [int(ev.argmin()), int(ev.argmax())]
        try:
            chosen.append(int(np.abs(ev - float(energy.cdata)).argmin()))
        except (AttributeError, ValueError):
            pass
    chosen = list(dict.fromkeys(chosen))[:count]
    while len(chosen) < count:
        distance = np.min(
            [((features - features[i]) ** 2).sum(axis=1) for i in chosen], axis=0
        )
        distance[chosen] = -1
        chosen.append(int(distance.argmax()))
    return sorted(chosen)


def frozen_selection(configs):
    scans = [distinct_points(sim) for _, sim, _ in configs]
    counts = [0] * len(scans)
    for _ in range(min(20, sum(map(len, scans)))):
        slot = min(
            (i for i in range(len(scans)) if counts[i] < len(scans[i])),
            key=lambda i: (counts[i], i),
        )
        counts[slot] += 1
    return [
        representative(sim, points, count)
        for (_, sim, _), points, count in zip(configs, scans, counts, strict=True)
    ]
