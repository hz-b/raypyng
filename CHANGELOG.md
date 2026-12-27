# Change Log
All notable changes to this project will be documented in this file.

## [Unreleased]

## [2.0.0rc2] - 27 December 2026

- Added `Simulate.tune_pgm()`, `Simulate.tune_vls()` and `Simulate.tune_double_kb()` for native RayX beamline optimization.
- Double KB tuning searches aperture position, width and height together. The default minimum distances are 1000 mm from the second mirror to the aperture and 600 mm from the last mirror to the sample. The default flux floor is 10¹⁰ photons/s at each requested energy.
- Added runnable examples in `examples/13_optimization` with generated Markdown reports, plots and simulation data.

## [2.0.0rc1] - 26 December 2026

- RayPyNG supports native RayX geometry preparation, selective event recording and CPU worker scheduling with compatible RayX builds.
- The bundled RayX source includes faster short multilayer reflections and updated grating and crystal geometry. Build the native extension separately to use these engine changes.
- Scan output formats are aligned across Ray-UI and RayX. Weighted bandwidth estimates use smoothed half-height crossings for well-sampled spectra.

- RayX scans now share GraxPy efficiencies across workers and projects for the current user. Set `graxpy_cache=False` on `Simulate` to recompute without reading or writing saved results.

## [2.0.0a8] - 22-December-2026

- Ray-UI raw-ray postprocessing now uses the native fixed-grid width, intensity and energy weighting, and divergence angles. Scalar export and beam-waist readers handle native output fields.
- Experimental Rayx analysis reconstructs symmetric crystal pairs, samples the coincident SI6 screen bundle, and uses intensity weights for energy bandwidth.
- Sweep scheduling now supports fixed batches (`auto`), rolling workers with process reuse (`optimized`), and the native Ray-UI Looper (`rayui`).

### Earlier changes in the 2.0 alpha series

### Added
- RML 2.0 files written by the current RAY-UI development version can be read, edited and written. The same code reads RML 1.x files; there is no version switch.
  - Parameters are found both as direct `<param>` children and inside the chapters `placement`, `opticalSurfaceProperties` and `opticalSourceProperties`. An ID in two places raises `AmbiguousParameterError`.
  - `<group>` elements are parsed as `GroupElement`. `beamline.objects()` returns all objects in trace order (depth-first through groups); `beamline.<name>` also finds objects inside groups.
  - `numberRays` is read from `<lab><tracing>` when present. A source's `numberRays` is an alias for this central value, as in RAY-UI. `RMLFile.number_rays()`, `RMLFile.sources()` and `RMLFile.version` were added.

### Changed

- Rayx remains an experimental backend. The current integration is retained for testing while geometry and throughput differences remain open. See the [Rayx validation status](tests/manual_tests/parity/CANDIDATE_STATUS.md).
- `multiprocessing="auto"` restores fixed batches and a fresh RAY-UI process per sweep point. Choose `"optimized"` for automatic worker sizing with rolling submission and process reuse. Choose `"rayui"` to submit sweep points to RAY-UI’s native Looper process pool.
- In optimized mode, workers reuse RAY-UI between points while its process tree stays within a memory budget. The scheduler fills available slots as points finish. On macOS with RAY-UI 161.1024 and two workers, median wall time for a 40-point mixed-ray sweep fell from 33.20 s to 31.51 s across three trials per revision.
- Cleanup reads one-row analysis exports in groups. Median cleanup time for 96 points, 20 repeats and two exports fell from 3.319 s to 0.554 s. See the [benchmark runbook](tests/manual_tests/rayui_performance.md) for individual timings and reproduction steps.
- All beamline loops (simulation toggles, recipes, inspect, rayx pre-update, postprocessing) use `beamline.objects()`, so group members are included.
- Parameter paths no longer contain chapters or groups (`lab.beamline.Toroid.grazingIncAngle`). The central ray count is `lab.tracing.numberRays`; its parameter file is `input_param_tracing_numberRays.dat`.
- Scanning a derived `world*` parameter raises `ValueError`: RAY-UI recalculates these readouts.

### Fixed

- Recaps join results by simulation number and average each export over its contributing repeats. Missing points retain their scan parameters, blank analysis values and a zero in the new `Contributing repeats` column.
- Raw-ray analysis preserves the raw CSV on malformed input or a failed output write. Valid empty exports record zero surviving rays. Analyzed files become visible only after a successful write.
- Interrupted sweeps clean up their own Ray-UI processes. Cleanup checks process ownership and creation time so another concurrent sweep can finish.
- Grating efficiency corrections follow beamline order and distinguish incoming and outgoing rays at each grating. A failed or incomplete requested correction stops the point before uncorrected analysis is published.
- Name lookups no longer fail with `KeyError` when a beamline or object has children without a name or ID (for example `<motion>` or a parameter chapter).
- Unknown XML elements now keep their parent, so their full path is complete.
- Prevent long, active parallel RAY-UI runs from being mistaken for stalled batches, and report missing analyzed exports after retries.
- Handle delayed RAY-UI export replies and export paths containing spaces.
- Read source properties from both legacy and current RAY-UI RML layouts during raw-ray postprocessing.
- Parse raw-ray CSV units rows correctly and retain numeric postprocessing results.

## [2.0.0a7] - 18-December-2026

### Fixed

- Automatic RAY-UI worker selection respects CPU affinity where available and leaves roughly a quarter of the available CPUs free for startup. With 16 allowed CPUs and sufficient RAM, it selects 12 workers. The `max` mode also respects CPU affinity.

## [2.0.0] - 3-July-2026

### Added
- Added `rayx` support. This is still experimental and unstable.
- Added Windows support for `raypyng`.
- Added per-element boolean toggles for `reflectivity`, `slopeError`, and `alignmentError` on parsed RML beamline elements.
- Added a manual RML toggle check under `tests/manual_tests/rml_error_toggles/` that writes enabled/disabled beamline variants for visual inspection in RAY.
- Added `Roughness` and `Slopes` simulation recipes together with automatic plotting helpers for their scan outputs.

### Changed
- Reworked the automated tests and added `tests/test.md` with a concise guide for running them.
- The automatic test suite is now organized into four layers: `unit`, `smoke`, `platform`, and `functional`.
- Added GitHub CI integration for the automated test suite.
- Finalized the package version from `2.0.0a2` to `2.0.0`.
- `Simulate.reflectivity()`, `Simulate.slope_errors()`, and `Simulate.alignment_errors()` now share the same per-element toggle implementation and normalize the underlying RML state consistently.
- Split the tutorial into focused pages for RML manipulation, the RAY-UI API, simulations, and recipes, while keeping `tutorial.rst` as the landing page.
- Refactored `raypyng.recipes` from a single module into a package while preserving the public import style for existing recipes.
- Expanded the recipe docs and examples to cover the new roughness and slope workflows and to point readers to the curated examples section and GitHub example folders on `main`.
- Ignore `.venv_publish/` and `.vscode/` at the repo level.

### Fixed
- Beamline-wide reflectivity toggling can now be controlled per element in the same style as slope and alignment errors.
- Added unit coverage for per-element reflectivity toggles and for all three beamline-wide toggle helpers.
- Fixed slope-scan evaluation so unrelated scan parameters such as exit-slit settings are not treated as slope-varied elements during plotting.

## [1.4.6] - 25-June-2026

### Added
- Beamline inspect export can now write a styled `.xlsx` workbook in addition to CSV, with bold headers/first column, borders, alternating row fills, frozen header row, and auto-sized columns.
- Curated docs example pages were added, with a docs build step that copies the required example figures into the documentation assets.
- Simulations now print the total runtime at the end of a run.

### Changed
- Simplified the inspect feature to export a single beamline-elements table instead of separate mirror and beamline tables.
- Inspect exports now include units in the output headers for geometry, slope-error, coating-thickness, roughness, and position columns.
- Added `openpyxl` as a package dependency to support the new XLSX export.
- Updated the inspect demo and example beamline files to use the new single-table CSV/XLSX export flow.
- Curated example eval scripts were simplified to be more direct and easier to read, and example simulation result folders under `examples/` are now trackable while only their nested `round_*` folders remain ignored.
- Initial ETA seeding from `numberRays` is now more conservative, while startup progress and waiting messages were simplified to be clearer for users.

### Fixed
- Coating, top-layer, and geometry fields in inspect exports are now read from the current inspect example RML with the intended enabled/disabled handling.
- External undulator harmonic tables now return `NaN` outside each harmonic energy range instead of reusing edge values, and the undulator example was updated to plot the source harmonics and detector recap directly.

## [1.4.5] - 24-June-2026

### Changed
- Post-processing performance optimisations: vectorised concat/averaging, parallel element processing, mtime-based freshness checks, and adaptive idle timeouts reduce wall-clock time for large parameter sweeps.

### Fixed
- Missing `xvfb-run` detected early with a clear error rather than a cryptic failure at runtime.
- Worker exceptions are now propagated back to the main process instead of being silently swallowed.

## [1.4.4] - 23-June-2026

### Changed
- Examples reorganised into one self-contained folder per example, each with a `simulation_<name>.py` and a paired `eval_<name>.py` that plots photon energy vs bandwidth and flux (ph/s when source flux is known, otherwise percentage). Simulation output now lands inside each example's own folder.
- `examples/run_all_examples.sh` reworked: runs everything by default, with `--simulation`, `--eval` and `--demo` flags (composable) plus `--verbose`; no timeout.

### Fixed
- `ProcessPoolExecutor` no longer hangs at interpreter exit on macOS: workers are forced onto the `fork` start method, and running workers are terminated when futures are cancelled (previously a busy-looping worker kept the process alive after "End of the Simulations").

## [1.4.3] - 23-June-2026

### Added
- **rayx engine support (experimental)**: `Simulate` now accepts `engine="rayx"` to use the rayx GPU ray-tracer as a drop-in alternative to RAY-UI. Install with `pip install raypyng[rayx]`.
- **graxpy grating efficiency**: optional RCWA-based diffraction efficiency via `graxpy_efficiency=True` on `Simulate`. Applied automatically to elements at and after the first grating. Install with `pip install raypyng[graxpy]`.
- `Intensity2D` added to the list of recognised RAY-UI export types.
- Version regression testing infrastructure: `tests/functional/`, `tests/conftest.py` — run stable vs development RAY-UI comparisons with `uv run --python 3.12 pytest ...`.
- Unit tests for `PostProcess` helper methods and export validation (no RAY-UI required).
- `tools/bootstrap.sh` to create a `.venv` with uv + Python 3.12 and install dev dependencies.

### Changed
- `_execute_simulations` pre-check is now **2.2× faster**: replaced per-simulation `os.path.exists` calls (O(N × exports)) with a single `os.scandir` per round via `_missing_simulations_for_round`.
- Beamwaist tracing vectorised and parallelised across elements — significantly faster for multi-element beamlines.
- macOS support hardened: `xvfb-run` skipped on Darwin, RAY-UI binary path corrected (`Ray-UI.app/Contents/MacOS/Ray-UI`), SIGKILL escalation avoided (prevents crash-reporter dialogs), longer SIGTERM timeout (30 s).
- `cleanup_child_processes` now targets only RAY-UI/Xvfb processes, leaving Python's `resource_tracker` and executor workers untouched.
- Documentation: copy-pasteable examples, parameter guide, FAQ, and runtime tables added to the tutorial; simulations on Windows noted as unsupported.
- Example scripts: fixed path handling, added `__main__` guards, removed stale references.

### Fixed
- `_write_rml`: used bare folder name (`_sim_folder`) instead of full path (`sim_path`), causing RML files to be written to the wrong location.
- macOS multiprocessing spawn error fixed by using `fork` context on Darwin.
- Beamwaist `log(0)` warning silenced; example guard hardened.
- Example scripts with broken paths or missing `__main__` guards corrected.

## [1.4.1/2] - 18-May-2026

### Added
- Add regression test for mixed export-pair handling in raypyng analysis (`tests/test_raypyng_analysis_export_mismatch.py`).

### Changed

### Fixed
- Fix raypyng post-processing to respect exact `(object, export_type)` pairs configured in `sim.exports`.
- Prevent false cartesian-product lookups that required unrequested files (for example `M1_hor_foc_RawRaysIncoming.csv` when only outgoing was requested).
- Generate recap/dataframe and analysis metadata using configured export pairs only.
- Raise clear missing-file errors only for truly configured-but-missing analysis outputs.

## [1.4.0] - 16-April-2026

### Added
- Add `HorizontalDivergenceFWHM` and `VerticalDivergenceFWHM` to raypyng-analyzed outputs, computed from the ray direction vectors and exported in degrees.
- Add a shared `raypyng_analysis_metadata.json` sidecar file with the units of the analyzed output columns.
- Add `multiprocessing="auto"` and `multiprocessing="max"` modes to `Simulate.run()`.

### Changed
- Update examples to use `multiprocessing="auto"` instead of hardcoded worker counts.
- Update tutorial and how-to documentation to reflect the current simulation output structure, analyzed files, recap files, metadata sidecar, and multiprocessing options.
- Clean up several example scripts and fix stale file references and misleading comments.

### Fixed
- Fix a severe multiprocessing shutdown bug where simulations could finish writing outputs but the Python process could still hang during executor teardown.
- Prevent recursive retry of missing simulations while a previous `ProcessPoolExecutor` is still active.
- Handle unfinished futures more safely during shutdown, avoiding blocking exit when output files are already present.
- Fix postprocessing aggregation across repeated rounds by matching analyzed files by simulation index instead of file order.
- Ignore stale out-of-range analyzed files from previous runs during recap aggregation and final output checks.
- Reduce child-process cleanup output to a single terminal message instead of one line per PID.

## [1.3.53] - 26-January-2026

### Added
- Added analytical computation of the CFF required to maintain a fixed focus position when scanning photon energy with a plane VLS grating.
￼
### Changed

### Fixed

## [1.3.52] - 4-December-2025

### Added

### Changed

### Fixed
- Prevent simulations to stop if not simulations duration is available
 
 
## [1.3.51] - 18-August-2025
### Added

### Changed

### Fixed
- Revert Flux calculation, do not normalize to 0.1% source bandwidth

## [1.3.5] - 15-August-2025
### Added

### Changed

### Fixed
- Fix flux calculation

## [1.3.4] - 14-August-2025
### Added

### Changed

### Fixed
- issue [#60](https://github.com/hz-b/raypyng/issues/60), check that rayui.sh exists and it is executable, if not throw an Exception

## [1.3.3] - 13-August-2025
### Added
- VLS grating parameter calculations (beta)
### Changed
- add source bandwidth to results of raypyng analysis
- Normalize flux to 0.1% bandwidth
### Fixed


## [1.3.2] - 24-June-2025
### Added
- report center of rays in the recap file

### Changed

### Fixed


## [1.3.1] - 23-June-2025
### Added

### Changed

### Fixed
- Bug in dipole flux calculations


## [1.2.914] - 16-May-2025
### Added
- add slope_error and alignment_error functions to Simulate class, to switch on and off slope errors and alignment errors on all elements.
### Changed

### Fixed
- errors in formatting docstrings for readthedocs


## [1.2.913] - 13-May-2025
### Added
- add precommit, with black and ruff
- add possibility to multiply the results for an arbitrary efficiency, and relative example
### Changed

### Fixed
- issue [#46](https://github.com/hz-b/raypyng/issues/46), RawRaysOutgoing and RawRaysIncoming recap files were created even if not requested by the user, and even if individual files were not exported.



## [1.2.912] - 25-Feb-2025
### Added

### Changed

### Fixed
- xvfb and child process of the simulations were hanging once the simulations were finished, blocking RAM. Cleanup functions are added to prevent this.



## [1.2.911] - 05-Feb-2025
### Added

### Changed

### Fixed
- fix pandas version to 2.1.4 to avoid warnings
- remove debug print statements



## [1.2.910] - 2025-02-05
### Added
- it is now possible to load an undulator table in the form of a pandas dataframe. 
  - The dataframe should have, for each harmonic, one column for the energy and one for the number of photons produced. 
  - For instance, for the third harmonic the columns should be named `Energy3[eV]` and `Photons3`
  - If raypyng analysis is active, the resulting number of photons will be calculated for each harmonic
- add an example to show how to work with the undulator table, see `example_simulation_noanalyze_undulator.py`

### Changed
- RayProperties now uses pandas instead of numpy arrays. The recap files are exported only as `.csv` files, the `.dat` files are now deleted after they have been merged (and they were incomplete, as they are only an intermediate step).
 
### Fixed
- fixed postprocessing for undulator file beamlines, the bug was introduced with 1.2.900
- issue [#38](https://github.com/hz-b/raypyng/issues/38), [#39](https://github.com/hz-b/raypyng/issues/39)


### Fixed
- issue [#29](https://github.com/hz-b/raypyng/issues/29), Simulate.params used to throw an error when attempting list step-wise operation.



## [1.2.900] - 03-Feb-2025
### Added
 - When raypyng analyzes the results, if the number of photons is available, it calculates the **current generated in a AXUV or a GaAsP diode**. Pull Request [#32](https://github.com/hz-b/raypyng/pull/32)
 - Added **options to save space on disk** via pull request [#34](https://github.com/hz-b/raypyng/pull/34). If raypyng is doing the analysis, it means that RawRays files are exported, which can be pretty large. This pull request introduces the following changes:
   - individual analyzed rays files are deleted once they have been summarized
   - when running the simulations it is now possible to set the following two parameters in the run method:
    - remove_rawrays (bool, optional): removes RawRaysIncoming and RawRaysOutgoing files, if present. 
    - remove_round_folders (bool, optional): remove the round folders after the simulations are done.

### Changed
 
### Fixed
- issue [#29](https://github.com/hz-b/raypyng/issues/29), Simulate.params used to throw an error when attempting list step-wise operation.
