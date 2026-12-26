"""Per-user, content-addressed cache for converged GraxPy efficiencies."""

import hashlib
import json
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock
from platformdirs import user_cache_path


def cache_directory():
    return user_cache_path("raypyng", appauthor=False) / "graxpy"


def solver_identity(grax):
    """Include editable GraxPy sources and the packaged optical constants."""
    root = Path(grax.__file__).parent
    digest = hashlib.sha256()
    for folder in (root, root / "henke_tables", root / "optical_tables_data"):
        files = sorted(folder.rglob("*.py" if folder == root else "*"))
        if not files:
            raise OSError("Incomplete GraxPy installation")
        for path in files:
            if path.is_file():
                digest.update(str(path.relative_to(root)).encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _read(path, key):
    try:
        record = json.loads(path.read_bytes())
        payload = record["payload"]
        if hashlib.sha256((key + payload).encode()).hexdigest() == record["checksum"]:
            result = json.loads(payload)
            if isinstance(result, dict) and 0 <= result["efficiency_p"] <= 1:
                return result
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        pass
    return None


def _write(path, key, result):
    payload = json.dumps(result, allow_nan=False)
    checksum = hashlib.sha256((key + payload).encode()).hexdigest()
    tmp = NamedTemporaryFile(dir=path.parent, delete=False, mode="w")
    try:
        with tmp:
            json.dump(dict(payload=payload, checksum=checksum), tmp)
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def get_or_solve(inputs, solve):
    """Serialize identical misses across workers. Never retry a failed solve."""
    try:
        key = hashlib.sha256(json.dumps(inputs, allow_nan=False).encode()).hexdigest()
        directory = cache_directory() / key[:2]
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (key + ".json")
        hit = _read(path, key)
        if hit is not None:
            return hit
        lock = FileLock(str(path.with_suffix(".lock")), timeout=120)
        lock.acquire()
    except (OSError, ValueError, TypeError):
        return solve()

    try:
        hit = _read(path, key)
        if hit is not None:
            return hit
        result = solve()
        try:
            _write(path, key, result)
        except (OSError, ValueError, TypeError):
            pass
        return result
    finally:
        with suppress(OSError):
            lock.release()
