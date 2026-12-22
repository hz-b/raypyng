# Verify supervised Ray-UI reuse on Windows and Linux

Run this on native Windows and native Linux separately. Use the candidate code from `codex/rayui-performance-investigation`, including the worker supervision changes if they are still uncommitted. Confirm that `src/raypyng/simulate.py` contains `_RayUIWorker`. Use the latest locally installed Ray-UI and record its exact build. The macOS reference build was 161.1024.

## Set up the checkout

From the repository root, activate the project's Python environment and run:

```text
python -m pip install -e .
python -c "import raypyng; print(raypyng.__file__)"
python -m pytest -q tests/unit/test_runner_api.py tests/unit/test_simulation_class.py tests/unit/test_simulate_windows_multiprocessing.py tests/unit/test_simulate_exports.py
```

Confirm the import resolves to this checkout. Install pytest in the environment if needed. Set `RAYUI_DIR` to the directory containing the installed launcher. Examples:

```powershell
$env:RAYUI_DIR = 'C:\path to\Ray-UI'
```

```bash
export RAYUI_DIR='/path/to/Ray-UI'
```

## Run the sweep through the public API

Save this as a temporary Python script and execute it from the repository root with `python path/to/script.py`. Keep the main guard for Windows spawn. The script prints the fresh output directory so you can inspect the saved RML and CSV files.

```python
import os
from pathlib import Path
from tempfile import mkdtemp

from raypyng import Simulate

if __name__ == "__main__":
    output = Path(mkdtemp(prefix="rayui supervision "))
    print(output, flush=True)
    beamline = Path("tests/manual_tests/rml/dipole_beamline.rml").resolve()
    sim = Simulate(str(beamline), ray_path=os.environ["RAYUI_DIR"], hide=True)
    sim.path = str(output)
    sim.simulation_name = "reuse"
    source = sim.rml.beamline.Dipole
    sim.params = [{source.numberRays: [1000, 10000, 2000, 1000000, 3000]}]
    sim.exports = [{source: ["RawRaysOutgoing"]}]
    sim.repeat = 1
    sim.analyze = True
    sim.run(multiprocessing=1, force=True, remove_rawrays=False)
```

## Inspect processes and outputs

- **Windows:** Use Task Manager or Process Explorer to follow the Python worker and its Ray-UI descendants. Record PID, parent PID and working set (RSS). Use a path containing spaces for exports, as in the script.
- **Linux:** Run the usual headless configuration with Xvfb installed. Follow the launcher, Xvfb and Ray-UI descendants with `ps -eo pid,ppid,rss,comm --forest` (RSS in KiB). Include the launcher tree in memory comparisons.
- Start monitoring before launch. Correlate PID and memory samples with the point-specific files as they appear. Healthy small points below budget should reuse the same Ray-UI PID within a worker. A point above budget should finish and export, then the next point should use a fresh PID. The million-ray point triggered recycling on macOS. If it stays below budget on this host, extend the sweep with additional points until a restart is observed or report that this path was unverified.
- Inspect every point for its saved source ray count and readable export. Compare headers and expected row counts with fresh-process runs of the same input. Account for stochastic detector transmission if testing a downstream detector.
- Repeat with two workers and enough points to exercise reuse in each. Track PIDs per Python worker. Confirm separate instances, complete exports and clean shutdown. Repeat after an invalid load and after interrupting a long sweep. Verify successful subsequent runs and that all Ray-UI and launcher processes belonging to the test exit. Record any surviving PID.
- For timing comparisons, run this script on the candidate and its pre-supervision baseline on the same host. Preserve both revisions and use separate fresh outputs. Follow the timing procedure below.

## Report back

Record OS, RAM, Python and Ray-UI versions, checkout revision and local changes, launcher path, worker count and test results. Include a table with point, requested rays, worker PID, Ray-UI PID, sampled tree RSS, export validation and elapsed time. Report whether reuse, recycling, recovery and cleanup each passed, failed or remained unverified. Attach logs and the first affected point for failures.

## Additional comparison checks


Use the same Ray-UI build, Python environment, beamline, ray count and export options on both Git revisions on each machine. Record the OS, versions, worker count and storage location. Compare revisions within each OS.

1. Run the existing dipole beamline with one point, then a short sweep with one and two workers. Use a fresh output directory for each run. Record wall time over five runs and report the median, with cold startup reported separately.
2. If reusing Ray-UI processes, alternate two beamlines with different element names and ray counts. Verify the saved RML, expected export names, columns and ray counts for every point. Repeat with a failed load between valid points and check that cancelling the sweep leaves no worker or Ray-UI process.
3. Exercise Windows multiprocessing from a script with a main guard. Use an output path containing spaces. On Linux repeat using the usual headless launch configuration.
4. If changing export handling, test incoming and outgoing rays, multiple elements, and a large export. Compare CSV row counts with the baseline and check that the next command receives its own reply.
5. If changing result collection, compare aggregate column names, row order and values using identical saved raw inputs.

## Ray-UI memory during reuse

On Linux and Windows, repeat 100 load, trace with analysis, save and outgoing detector export cycles with the 10,000-ray dipole_beamline.rml in one Ray-UI process. Use a fresh export prefix for each point. Sample the child Ray-UI PID after the first export and then every ten exports. Record RSS in MiB (working set on Windows), the OS, and the Ray-UI build. After point 100 leave Ray-UI idle and sample at 20, 40 and 60 seconds. Repeat with a representative production ray count before choosing a worker lifetime. If testing worker recycling, record process IDs and memory before and after each restart and verify each point produces its expected output.

For the supervised pool, check that successive small points share a Ray-UI PID. The worker retires the process tree when its sampled RSS reaches the smaller of 512 MiB and one quarter of currently available RAM divided by worker count. Check that the next point completes with a new PID, including after a large-to-small change in ray count. Record peak RSS separately because the check runs between points.

## Benchmark the scheduler and recap reader

Run each command with the development environment's Python from the repository root.
Use the same benchmark script on both revisions (baseline commit `65478b9`), with each
environment importing its own copy of RayPyNG. Use one machine, Ray-UI build, disk, and
power configuration. Run the benchmarks sequentially and record all trial times.

```text
python tests/manual_tests/benchmark_rayui_performance.py sweep --points 40 --trials 3
python tests/manual_tests/benchmark_rayui_performance.py cleanup --points 96 --trials 3
```

The sweep uses two workers and a 100,000-ray point at the end of each group of ten,
interspersed with roughly 1,000-ray points. It checks the resulting scan order and
repeat counts. The cleanup benchmark measures aggregation and file removal after setup.
It builds 20 rounds and two detector exports per point (3,840 analyzed files at 96
points), then checks the aggregate columns against the generating formula.

For process ownership, start two independent sweeps in separate output directories and
cancel the first after both have launched Ray-UI. Record both process trees before
cancellation. Check that the first tree exits, that the second finishes all requested
points, and that its tree exits normally. On Linux, include the Xvfb launcher and
children. On Windows, include Ray-UI under the spawned pool worker.

To isolate scheduling on the updated library, repeat the sweep with `--fixed-batches`
as the control and without that option for rolling scheduling. Alternate the modes and
keep the worker count, input sequence, output settings and Ray-UI installation identical.

For installations with the optional RAYX and graxpy engines, check a beamline with two
qualifying gratings and detectors between and after them. Compare outgoing flux against
the cumulative product at each detector. Force a solver failure and verify the point
raises with the grating name and never proceeds to uncorrected analysis.

## macOS reference measurements

macOS 27.0.1 on Apple Silicon, Python 3.12.13, Ray-UI core 161.1024. The table gives
individual wall times and their medians in seconds. Each sweep timed the public
`Simulate.run` entry point, including pool startup, trace, export, analysis and recap.
Each trial used a fresh output directory.

| Workload | Control trials (s) | Updated trials (s) | Control median (s) | Updated median (s) |
| --- | --- | --- | ---: | ---: |
| 40 mixed-ray points, two workers, commit 65478b9 versus updated code | 34.540, 33.199, 32.942 | 31.511, 31.573, 31.445 | 33.199 | 31.511 |
| Same sweep with the scheduler isolated, fixed batches versus rolling submission | 33.349, 33.779, 33.041 | 31.600, 32.012, 31.357 | 33.349 | 31.600 |
| Cleanup of 96 points × 20 repeats × 2 exports | 3.319, 3.195, 3.324 | 0.544, 0.562, 0.554 | 3.319 | 0.554 |

The scheduler-only experiment used the same updated aggregation code in both modes.
Trial order was fixed, rolling, rolling, fixed, fixed, rolling. Cleanup timings include
CSV reading, averaging, result writing and removal of the analyzed inputs. Input generation
and output verification were outside the timed interval.

## Compare the three worker modes

From the repository root, run:

```bash
python tests/manual_tests/benchmark_rayui_performance.py workers --ray-path "$RAYUI_DIR"
```

The benchmark uses the dipole beamline with a 60-point sweep (1,000 through
1,059 source rays) and a single 1,000,000-ray trace. It times the full
`Simulate.run` call through detector export and Python analysis.
Each trial uses a fresh directory. The script rotates the order of the three
modes and checks that every requested ray count has one contributing repeat.

The current `rayui` mode sends a table to the native Looper with
`maxParallelJobs=0`. Ray-UI distributes the rows. The Looper writes raw
exports to disk for RayPyNG to analyze. Both other modes retain their usual
streaming path when the build supports it. The timings therefore include the
normal export and analysis costs for each mode.

On the tested macOS installations (Ray-UI 161.1024 and 161.1067), the app
bundle included the Cocoa platform plugin but lacked the Qt offscreen plugin
that Ray-UI requests when launching each scan worker. A single-row scan ran
on macOS. A multi-row scan required a build with the offscreen plugin.
See the [upstream worker launch](https://github.com/hz-b/RAY-UI/blob/acad2760318997876e812ba8d810979f5307dff4/src/Ray-UI/Looper/processpoolscanexecutor.cpp#L283).

### Historical macOS baseline with per-point native tracing

These are the earlier results from before `rayui` was changed to submit a
native Looper scan. The former `rayui` rows measure one Ray-UI process tracing
points sequentially.

Reference host: Apple M1 Max, 10 CPU cores, 32 GiB RAM, macOS 27.0.1,
Python 3.12.13, Ray-UI 161.1024. Native background tracing was enabled for
all modes. The two automatic pool modes selected ten workers; `rayui` used one.

| Workload | Mode | Three trials (seconds) | Median (seconds) | Speedup vs. auto |
| --- | --- | --- | ---: | ---: |
| 60 short points | auto | 15.578, 13.950, 15.243 | 15.243 | 1.00× |
| 60 short points | optimized | 12.432, 11.776, 12.428 | 12.428 | 1.23× |
| 60 short points | rayui | 104.905, 103.522, 104.582 | 104.582 | 0.15× |
| One long trace | auto | 17.291, 17.441, 17.409 | 17.409 | 1.00× |
| One long trace | optimized | 17.290, 17.342, 17.345 | 17.342 | 1.00× |
| One long trace | rayui | 17.298, 17.327, 17.672 | 17.327 | 1.00× |

Optimized finished first in all three sweep comparisons. The long-trace ranges
overlap. With a single sweep point, only one Ray-UI session has tracing work in
any mode. Sampling the Ray-UI process in two native-mode long trials showed peaks
of 103% and 115% CPU (100% is one core). Enabling the native preference gave no
measurable advantage for this beamline. All 18 runs passed the recap checks for
requested ray counts and contributing repeats. Ray-UI emitted legacy XML and
ellipsoid misalignment warnings on this fixture across modes.


In a direct trace of the million-ray input, Ray-UI reported `single threaded`
for all nine stages even though `getconfig` returned `true` for background
tracing. The same check with `OMP_NUM_THREADS=10` produced the same stage
reports. These timings therefore measure delegation to one Ray-UI session
on this fixture; they do not measure a successful multicore trace.

In [the upstream renderer](https://github.com/hz-b/RAY-UI/blob/0f53c102ae1a36c2e428ea51d71c3eb8c67f958b/src/Ray-UI/renderer.cpp#L150),
parallel tracing requires both native threading and a thread-safe beamline
object. [Object eligibility defaults to false](https://github.com/hz-b/RAY-UI/blob/0f53c102ae1a36c2e428ea51d71c3eb8c67f958b/src/Ray-UI/beamlineobject.h#L156).
The [native Looper process pool](https://github.com/hz-b/RAY-UI/blob/0f53c102ae1a36c2e428ea51d71c3eb8c67f958b/src/Ray-UI/Looper/processpoolscanexecutor.cpp#L286)
runs scan points in separate processes through a different interface and was
outside this comparison.
