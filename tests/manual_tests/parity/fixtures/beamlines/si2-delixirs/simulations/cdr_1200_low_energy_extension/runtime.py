"""Small macOS process-start adaptation for the otherwise standard producer."""
import multiprocessing
import os
from pathlib import Path
import tempfile
os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir()) / 'b3-cdr-matplotlib'))
os.environ.setdefault('XDG_CACHE_HOME', str(Path(tempfile.gettempdir()) / 'b3-cdr-cache'))
from raypyng import Simulate as RayPyNGSimulate


class Simulate(RayPyNGSimulate):
    def _select_process_pool_context(self):
        return multiprocessing.get_context('spawn')
