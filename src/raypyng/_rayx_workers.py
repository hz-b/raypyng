"""Feedback control for the number of concurrent RayX points."""

import sys
import time

import psutil
from joblib.externals.loky import ProcessPoolExecutor

_GIB = 1024**3


def cpu_budget(cpus, ceiling, threads, automatic_workers):
    """Reserve CPU capacity for the largest possible adaptive window."""
    if threads is None:
        return min(cpus, ceiling), max(1, cpus // ceiling)
    if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
        raise ValueError("rayx_threads must be a positive integer")
    if automatic_workers:
        ceiling = min(ceiling, max(1, cpus // threads))
    if threads * ceiling > cpus:
        raise ValueError(
            f"{ceiling} workers × {threads} rayx_threads exceeds {cpus} available CPUs"
        )
    return ceiling, threads


def needs_fresh_workers(rayx, threads):
    """Keep the existing macOS pool for single-thread scans from an idle parent."""
    if sys.platform != "darwin" or threads != 1 or not hasattr(rayx, "has_traced"):
        return True
    try:
        return rayx.has_traced() or psutil.Process().num_threads() != 1
    except psutil.Error:
        return True


class RayXPool(ProcessPoolExecutor):
    """Start fresh interpreters even for scripts without a main guard on macOS."""

    def __init__(self, *, threads, **kwargs):
        # Set the limit before importing native libraries, including older
        # parallel wheels without a per-trace threads argument.
        env = {
            "OMP_NUM_THREADS": str(threads),
            "OMP_DYNAMIC": "FALSE",
            "OPENBLAS_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        }
        super().__init__(env=env, **kwargs)

    def shutdown(self, wait=True, *, cancel_futures=False):
        super().shutdown(wait=wait, kill_workers=cancel_futures)


def peak_rss():
    """Return this worker's lifetime high-water mark in bytes."""
    if sys.platform == "win32":
        return psutil.Process().memory_info().peak_wset
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == "darwin" else rss * 1024


def _swap_out():
    try:
        return psutil.swap_memory().sout
    except (OSError, psutil.Error, NotImplementedError):
        return None


class RayXConcurrency:
    """Adjust the submission window without interrupting running points."""

    def __init__(self, initial, ceiling, logger):
        self.target = initial
        self.ceiling = ceiling
        self.logger = logger
        self.peak = 0
        self.reserve = max(_GIB, psutil.virtual_memory().total // 10)
        self.swap = _swap_out()
        self.swap_samples = 0
        self.retry_after = 0.0
        self.previous_rate = None
        self.started = self.last_sample = time.monotonic()
        self.completed = 0
        psutil.cpu_percent()  # Prime the nonblocking measurement.
        logger.info("RayX adaptive concurrency: initial=%d ceiling=%d", initial, ceiling)

    def update(self, finished, peak, pending):
        self.peak = max(self.peak, peak)
        self.completed += finished
        now = time.monotonic()
        interval = now - self.last_sample
        if interval < 1:
            return self.target
        self.last_sample = now
        available = psutil.virtual_memory().available
        cpu = psutil.cpu_percent()
        swap = _swap_out()
        swap_rate = 0.0
        if swap is not None and self.swap is not None:
            swap_rate = max(0, swap - self.swap) / interval / 1024**2
        self.swap = swap
        # The counter is system-wide. Ignore small background writes and
        # pause growth on the first burst before treating it as pressure.
        self.swap_samples = self.swap_samples + 1 if swap_rate >= 32 else 0
        elapsed = now - self.started
        rate = self.completed / elapsed
        old = self.target
        if pending > old:
            return old  # Let the previous reduction drain.
        cpu_free = cpu <= 100 - 80 / self.ceiling
        headroom = available - self.reserve
        if headroom < 0 or self.swap_samples >= 2:
            reason = "low memory" if headroom < 0 else "sustained swap"
            self.target = max(1, old - 1)
            self.retry_after = now + 5
            self.swap_samples = 0
            self.previous_rate = None
        elif elapsed < 3 or now < self.retry_after or self.swap_samples:
            return old
        elif (
            self.previous_rate is not None
            and self.completed >= 2 * old
            and rate < self.previous_rate * 0.85
            and not cpu_free
            and old > 1
        ):
            # Energy changes can change point cost abruptly. A slow probe
            # must never reduce the pool's physical ceiling for the scan.
            self.target = old - 1
            self.retry_after = now + 15
            self.previous_rate = None
            reason = "throughput dropped"
        elif (
            old < self.ceiling
            and self.peak > 0
            and headroom >= 1.15 * self.peak
            and cpu_free
            and (self.completed or old == 1)
        ):
            # A single long point must not prevent recovery after pressure.
            # Require progress before adding another slot beyond two.
            self.target += 1
            self.previous_rate = rate if self.completed >= 2 * old else None
            reason = "spare CPU and memory"
        elif self.completed < 2 * old:
            return old
        else:
            self.previous_rate = None
            if old == self.ceiling:
                reason = "at ceiling"
            elif not cpu_free:
                reason = "busy CPU"
            else:
                reason = "insufficient memory for another worker"
        self.logger.info(
            "RayX active worker limit %d -> %d (%s), CPU %.1f%%, "
            "available %.2f GiB, peak/worker %.2f GiB, swap out %.1f MiB/s, "
            "%.3f points/s, ceiling %d",
            old,
            self.target,
            reason,
            cpu,
            available / _GIB,
            self.peak / _GIB,
            swap_rate,
            rate,
            self.ceiling,
        )
        self.started = now
        self.completed = 0
        return self.target
