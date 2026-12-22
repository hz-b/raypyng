# Tests

Use `uv` with Python 3.12.

## Setup

```bash
uv venv --python 3.12
uv pip install -e '.[dev]'
```

## Run

```bash
uv run --python 3.12 pytest tests/unit
uv run --python 3.12 pytest -m "not requires_ray_ui"
uv run --python 3.12 pytest tests/smoke
uv run --python 3.12 pytest tests/platform
uv run --python 3.12 pytest tests/functional/test_version_regression.py --stable-ray-path /path/to/RAY-UI --dev-ray-path /path/to/RAY-UI-dev
```

## What Each File Checks

### Unit tests

- `tests/unit/test_diodes.py`: loads diode calibration data and checks interpolation plus error handling.
- `tests/unit/test_graxpy_efficiency.py`: reads grating inputs and verifies efficiency export logic with mocked `graxpy`.
- `tests/unit/test_inspect.py`: builds and saves inspection tables from simulated results.
- `tests/unit/test_mutable_config_properties.py`: ensures config lists copy input and reject invalid mutation patterns.
- `tests/unit/test_postprocess_unit.py`: validates post-processing helpers for intensity, percentage, flux, and FWHM calculations.
- `tests/unit/test_rayui_recap.py`: rebuilds recap CSVs from saved RAY-UI output folders and checks missing-file errors.
- `tests/unit/test_recipes.py`: checks recipe helpers switch exports and reflectivity settings correctly.
- `tests/unit/test_rml2_format.py` covers groups, chapters, tracing, typed models, components and XML roundtrips without RAY-UI.
- `tests/unit/test_rml_xmltools.py`: parses and serializes RML XML and sanitizes element attributes.
- `tests/unit/test_runner_api.py`: exercises runner/API command quoting, process control, and transcript handling.
- `tests/unit/test_simulate_eta.py`: verifies ETA estimates and progress updates from scan metadata.
- `tests/unit/test_simulate_exports.py`: checks export validation for supported and unsupported export types.
- `tests/unit/test_simulate_windows_multiprocessing.py`: validates Windows multiprocessing setup and shutdown behavior.
- `tests/unit/test_simulation_class.py`: checks analyze mode toggles and reflectivity handling.
- `tests/unit/test_vls_grating.py`: verifies VLS grating coefficient conversions and known baselines.
- `tests/unit/test_wave_helper.py`: discovers wave helper energy files and converts them into paths.

### Smoke tests

- `tests/smoke/test_analyze_smoke.py`: runs a small `Simulate` job with analyze on and checks expected output files.
- `tests/smoke/test_no_analyze_smoke.py`: runs the same job with analyze off and checks raw-ray export output.
- `tests/smoke/test_rayui_smoke.py`: starts the runner/API, loads an RML, traces, saves, and exports data.

### Platform tests

- `tests/platform/test_linux_raypyng_analysis_export_mismatch.py`: runs a real RAY-UI probe on Linux and checks analysis export names.
- `tests/platform/test_windows_example00_smoke.py`: runs the example-00 script end to end and checks the generated output.
- `tests/platform/test_windows_multiprocessing_smoke.py`: runs the Windows multiprocessing probe and checks for clean worker shutdown.

### Functional tests

- `tests/functional/test_version_regression.py`: compares stable vs dev RAY-UI runs and checks detector metrics and outputs.
- For version-regression runs, the base tolerance can be changed with `--tolerance`, and the metric multipliers plus `numberRays` can be adjusted directly in `tests/functional/test_version_regression.py`.

#### SX700 roundtrip

From the repository root, run the test with one RML 2.0.0-capable RAY-UI
installation. On macOS, point `RAYUI_PATH` at the directory containing
`Ray-UI.app`. Omit the variable to use automatic discovery.

```bash
RAYUI_PATH=/path/to/installation uv run --python 3.12 pytest tests/functional/test_sx700_roundtrip.py -v -rs
```

The test skips when RAY-UI is missing. It uses the `requires_ray_ui` marker.
An installed build must support `RawRaysOutgoing` and reproducible tracing.

The test traces 20,000 rays in three fresh processes using the original
[sample](data/rml/rml200/sx700-canonical.rml), a copy rewritten by raypyng
and the original again. At all six elements it compares scalar results
as sorted strings and all 15 outgoing ray fields bit for bit in ray order.
The cross-version `--tolerance` option has no effect here.

An `original repeatability` failure means the two original runs differ.
Check reproducibility before investigating serialization. An
`RML 2.0.0 roundtrip` failure means the rewritten file produced different
results after the control runs agreed.

### Manual tests

`tests/manual_tests/` is kept outside automated runs.
