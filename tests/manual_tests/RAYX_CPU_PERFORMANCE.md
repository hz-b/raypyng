# RAYX CPU performance on macOS

The Apple Silicon test machine exposed 10 logical CPUs. Both local CPU wheels
use the same source snapshot, taken before the separate standalone RML resolver
changes. The shared virtual environment still contains the original serial wheel.
The timings below measure CPU tracing and RayPyNG scheduling. They do not measure
the accuracy of standalone geometry or include RAY-UI preparation.

## Reproduce from the RayPyNG checkout

The local builds are installed in separate directories. In a shell at the
repository root, select one with the first line. Use `serial` for the reference.
The benchmark scripts print the imported extension path and device type.

```bash
export PYTHONPATH="$PWD/local/rayx-cpu/parallel:$PWD/src"
.venv/bin/python tests/manual_tests/benchmark_rayx_cpu.py --threads 1 2 4 6 8 10
.venv/bin/python tests/manual_tests/benchmark_rayx_cpu.py --rays 1000000 --threads 10 --repeat 1
.venv/bin/python tests/manual_tests/benchmark_rayx_scan.py --workers 2
.venv/bin/python tests/manual_tests/benchmark_rayx_scan.py --workers optimized --points 30 --rays 50000
```

For the serial reference use only `--threads 1` for native timings. Use
`--threads 0` to omit the keyword when testing an older serial wheel.
For a new build, use the macOS section in `rayx-python/README.md`. Install
each wheel in a separate directory with `uv pip install --no-deps --target DIR WHEEL`
and point PYTHONPATH at that directory. The interpreter must already provide
the runtime dependencies. Unset PYTHONPATH to return to the shared installation.

## Native results

The fixed input is `rayx-python/tests/res/test.rml`, with 100,000 rays, seed 42,
sequential tracing and 830,203 recorded events. Times are medians of three
traces, excluding beamline import and DataFrame construction. CPU usage is
process CPU time divided by wall time. It includes serial work and waiting.

| Backend | Threads | Trace time (s) | Speedup over serial |
|---|---:|---:|---:|
| Serial | 1 | 0.7721 | 1.00× |
| OpenMP | 1 | 0.8323 | 0.93× |
| OpenMP | 2 | 0.4044 | 1.91× |
| OpenMP | 4 | 0.2300 | 3.36× |
| OpenMP | 6 | 0.1958 | 3.94× |
| OpenMP | 8 | 0.1685 | 4.58× |
| OpenMP | 10 | 0.1679 | 4.60× |

At 10 threads the process used about 6.3 CPU cores on average. Eight and
ten threads performed similarly. A separate one-million-ray run took 8.480 s
serial and 1.878 s parallel. Peak resident memory including DataFrame conversion
was 4,120 and 4,122 MiB respectively. DataFrame creation took 0.389 and 0.274 s.
These are single observations. Memory use makes large concurrent traces risky.

The final wheels matched every DataFrame column and row exactly on the
10,000-ray point-source and dipole transmission fixtures at 1, 2, 4 and 10
threads (82,320 and 34,091 events). This checks fixed-seed reproducibility on
those inputs. It does not establish parity with RAY-UI.

## RayPyNG scans

The timing fixture varies dipole energy by 1 eV starting at 400 eV. It uses
direct preparation, disables GraxPy for this isolated benchmark and analyzes
the detector in memory. Geometry is held fixed and the detector can be empty.
Timings include worker startup and analysis. A two-worker scan of 20 points
at 100,000 rays per point took 18.393 s serial and 10.947 s with five threads
per worker (1.68×, one run each). The native and two-worker measurements
preceded the final change to single-thread worker startup.

For the final optimized scan (30 points × 50,000 rays), three alternating
runs took 7.921, 5.718 and 5.731 s serial versus 7.095, 5.347 and 5.929 s
parallel. Median runtime was 3.5% higher with OpenMP. Variation exceeds that
difference, so this workload shows no reliable speedup. With ten workers
and ten CPUs, each worker gets one thread. In a process that has already
traced, fresh workers can add startup time. Use fewer workers with multiple
threads for large traces and measure actual workloads before choosing a limit.
