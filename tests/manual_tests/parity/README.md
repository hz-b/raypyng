# RayPyNG backend regression suite

The CDR beamlines are regression fixtures for the RayPyNG Rayx backend. The suite
uses the producer scripts to build the scan and RayPyNG
configuration, then executes the frozen points through `Simulate.run`. Benchmark
changes are confined to this directory.

## Fixture provenance

The active top-level dispatcher is `BESSYIII/b3-beamlines/CDR Figures/run_CDR_figures.sh`
at revision `1cc95ee2ffd8097c704e4a9e24dc10d1bdeb5eb9`. It calls eight beamline
runners from SI1 through SI8. SI1 invokes four variants of one RP producer;
SI2 includes both XPCS producers and the 108–200 eV low-energy extension; SI5
uses the refocused VLS producers because its validated-performance marker exists.
The stitch and figure steps consume simulation products and are outside the
backend comparison.

- [manifest.json](manifest.json) records each copied script, runner, RML,
  reference data table, and input module with its original path, owning Git
  revision, and SHA-256. Fixture files are byte-for-byte copies.
- [points.json](points.json) enumerates 33 Python scripts, 39 configurations
  and 628 points. Each script gets 20 points unless its original scan has
  fewer. QMAP and QMAP RP each have 18 and the two SI2 low-energy scripts each
  have six. The SI1 RP variants and SI5 polarization/phase combinations split
  their respective 20-point allocations equally.
- Selection uses the producer's actual Cartesian and coupled scan generator.
  The energy endpoints and available energy closest to the template design
  point anchor each subscan. The remaining points maximize distance from
  already selected points in normalized scan coordinates. Original output
  choices, ray counts, and all point parameters are recorded in `points.json`.

## Reproduction

Run from the RayPyNG repository root with Python 3.12 and RayPyNG, GraxPy
0.6.3 or later, and the intended Rayx extension available to that interpreter.
The local Ray-UI installation defaults to `~/Applications/Ray-UI_stable`.
The shell wrapper fixes common numerical thread settings and selects the
current checkout's Python source. Set `PYTHON` for another interpreter. This
benchmark used the preinstalled GraxPy 0.6.3 dependency directory
`/tmp/raypyng-grax-063` on `PYTHONPATH` for all commands, including freezing
the selected points. An equivalent pinned environment is needed when
regenerating the selection because versions of NumPy and pandas affect
floating-point scan construction.

```bash
suite=tests/manual_tests/parity
export PYTHONPATH="/tmp/raypyng-grax-063${PYTHONPATH:+:$PYTHONPATH}"
export MPLBACKEND=Agg MPLCONFIGDIR="$PWD/$suite/output/matplotlib"
mkdir -p "$MPLCONFIGDIR"
.venv/bin/python "$suite/diagnose.py"
for engine in rayx ray-ui; do
    bash "$suite/reproduce.sh" --engine "$engine" \
        --output "$suite/output/baseline" \
        --preflight "$suite/output/preflight/source_and_import.csv"
done
.venv/bin/python "$suite/compare.py" "$suite/output/baseline"
```

The optional preflight runs independent source-only traces of 64 rays per
frozen point and tests native import prefixes per RML configuration. Its
evidence is linked to the installed Rayx extension and frozen plan by hash.
A preflight blocker prevents both sides of that pair from being timed. To
attempt the full fixture set regardless of preflight, omit `--preflight`.
Use a fresh output directory for a fresh attempt. A prior status in an output
directory makes the runner skip that attempt so partial sweeps can be resumed.

The harness intercepts the producers' final `Simulate.run` calls and any
import-time figure writes, retaining the configured models and tables. It uses
one round, one spawned worker per point, and on-disk raw outgoing ray exports
for both engines. It honors the supplied scan settings and original Python
analysis. For a primary single-layer grating comparison it enables the native
grating profile and material flags through Ray-UI preparation. Rayx transports
the grating field without groove efficiency and the automatic GraxPy solve
supplies that factor in postprocessing. It uses `graxpy_efficiency=None`
for automatic detection and leaves numerical controls unset for convergence.
The default `rayx_prepare="ray-ui"` resolves each RML with a one-ray trace
before the requested Rayx trace. RayPyNG applies SX700 geometry automatically
from the RML mount markers. The harness keeps the configured mirror
reflectivity policy, including ideal mirrors in RP producers that request it.
The CDR curves supply absolute grating efficiency. The primary mode assigns
those curves as grating-specific overrides and records each applied factor; `--mode as-configured` exposes the original curve and automatic API
behavior for a targeted diagnostic. `--mode ideal-grating` disables the grating
loss flags/material and the external efficiency on both sides while preserving
mirror settings. Use `--stages` for all intermediate exports or repeat
`--stage NAME` for selected objects. Use a separate output directory for each
control.

`compare.py` writes point status, per-element scalars, paired PGM geometry,
normalized common-bin energy and spot plots, and per-script runtime tables.
Its detector parity tables classify each point and metric against a ±1%
tolerance. They use transmission, available absolute photon flux, and
intensity-weighted RMS energy and focus widths. The tolerance for each
local centroid shift is 1% of the corresponding Ray-UI focus RMS width.
The approximate pointwise 95% interval must fall wholly inside or outside
the tolerance to classify agreement or disagreement. An interval crossing
the tolerance, or an unavailable interval, is inconclusive. The raw
point estimates are retained for these cases.
Raw exports show outgoing row counts and weighted intensity separately. Native
Ray-UI row counts include native loss sampling and cannot measure geometrical
acceptance without a loss-free control. Zero-survivor runs are marked by their
raw counts and undefined shape statistics. The approximate 95% intervals cover
independent Monte Carlo variation. Transmission comparisons combine a Wilson
interval for the native counts with a weighted intensity interval for Rayx.
Centroids and widths use weighted influence-function standard errors when each
backend has at least 20 effective rays. They exclude systemic uncertainty in the optical model,
normalization, native loss settings, and solver. Histogram distances are
descriptive and are sensitive to small samples. Undulator photon flux is
tabulated per harmonic, with interpolation restricted to each table's energy
domain. All raw exports, prepared RMLs, solve CSVs, reproduction snippets, log
files and generated tables stay under ignored `output/` directories.

For the local-periodic VLS diagnostic, first run the SI2 VLS1 endpoint to
retain its prepared RML and the nominal-density solve. The sensitivity
probe reads that RML and writes three separate solver inputs. It holds the
incidence angle fixed and uses the local line density from the standard RAY
groove law at three meridional positions. It leaves the original VLS RML
available for tracing.

```bash
bash "$suite/reproduce.sh" --engine rayx --match simulation_vls1_coherent.py \
    --limit 1 --output "$suite/output/pilot-confirm"
prepared="$(find "$suite/output/pilot-confirm" \
    -name '0_vls1_toroid_coherent.rml' -path '*/rayx/*' -print -quit)"
.venv/bin/python "$suite/vls_probe.py" "$prepared" \
    --z-mm -80 0 80 --output "$suite/output/vls-local"
```

### CDR figure comparison

The replay can be plotted using the final CDR curve selections and archived
reference data from the BESSYIII checkout. The gallery includes a paired
PDF, individual backend PNGs, and the sampled data. It also includes QMAP
and DELIXIRS XPCS. The plots use simulated bandwidth and retain failed
points as gaps. QMAP uses detector bandwidth because the frozen replay
has no exit-slit export for that scan.

```bash
MPLBACKEND=Agg .venv/bin/python "$suite/plot_cdr_replay.py" \
    "$suite/output/full-replay" "/path/to/BESSYIII/b3-beamlines"
```

Open [the paired figure gallery](output/full-replay/cdr-figures/index.html)
after plotting.

The fault-isolation runs use the same local setup and a separate output
directory per control.

```bash
for engine in rayx ray-ui; do
    bash "$suite/reproduce.sh" --engine "$engine" \
        --match si1-harmony-x/simulations/characterization/simulation_1200_micro.py \
        --limit 1 --stages --output "$suite/output/stages"
    bash "$suite/reproduce.sh" --engine "$engine" \
        --match simulation_Si111_1st_hutch.py --limit 1 \
        --output "$suite/output/pilot-confirm"
    bash "$suite/reproduce.sh" --engine "$engine" \
        --match simulation_QMAP.py --index 1 \
        --stage UE65 --stage M1 --stage M2 --stage PG --stage DetectorAtFocus \
        --output "$suite/output/qmap-stages-150ev"
    bash "$suite/reproduce.sh" --engine "$engine" --mode ideal-grating \
        --match simulation_QMAP.py --index 1 \
        --stage UE65 --stage M1 --stage M2 --stage PG --stage DetectorAtFocus \
        --output "$suite/output/qmap-ideal-150ev"
done
for output in pilot-confirm qmap-stages-150ev qmap-ideal-150ev; do
    .venv/bin/python "$suite/compare.py" "$suite/output/$output"
done
```

### Postprocessing parity with Ray-UI

Run the same-trace comparison from the repository root with the project environment active.

```bash
RAYUI_PATH=~/Applications/Ray-UI_stable PYTHONPATH=src python -m pytest -q tests/manual_tests/parity/test_postprocessing.py
```

Set `RAYPYNG_PARITY_BINARY=1` on the same command to compare the binary outgoing rays against the native scalar export. This mode requires Ray-UI's `rawdata` support and fails if an array cannot be read in full.

The suite traces each RML under `fixtures/beamlines` once with 100,000 source rays and coating losses disabled. It sets the exit slit height to 1 mm where that slit exists. Pass `-k delixirs`, for example, to run just the DELIXIRS layouts.

For each layout, the two observation stages are the first intermediate image plane (including image-plane bundles), or the exit slit when there is no intermediate plane, and the final detector. RayPyNG reads the outgoing rays from the same trace that produced Ray-UI's scalar export. The checks cover exact surviving count, survival percentage and five FWHM values (energy, both positions and both divergence angles). The relative tolerance is 1e-6 for percentage and widths. The native reference uses Ray-UI's fixed 101-bin analysis grid.

With sparse rays, a bin can land exactly at half-height. Decimal rounding in a saved CSV can then change which crossing sets the width. During a simulation RayPyNG uses the full-precision binary rays when the installed Ray-UI supports them and the payload fits the worker memory limit, including when retaining the CSV.

RayPyNG's horizontal and vertical centers are arithmetic means of ray positions. Ray-UI's histogram center fields describe the binned distribution. Repeat summaries average each round's reported scalar, including its FWHM. The bandwidth-normalized flux columns scale flux by source bandwidth divided by measured FWHM. This gives flux per 0.1% bandwidth when the configured source bandwidth is 0.1% of photon energy. Harmonic flux and diode currents additionally depend on supplied flux and responsivity tables. These quantities have no matching scalar in these comparisons. Use a new simulation name or `force=True` to regenerate saved repeat summaries produced with the previous width calculation.

In the 23-layout run on the local stable Ray-UI installation, 320 of 322 checks passed. Both differences were detector divergence widths from saved AI-XPRESS CSVs. On Si111 in the second hutch, RayPyNG measured 0.014312° vertically and Ray-UI measured 0.015767° (983 rays). On Si311 in the first hutch, the horizontal widths were 0.020238° and 0.020660° respectively (192 rays). Including or excluding bins tied at half-height reproduced both discrepancies. Across three additional traces per affected layout, both divergence widths agreed with Ray-UI on all six binary exports. One of those same traces differed by 14.8% in vertical divergence when read from CSV.
