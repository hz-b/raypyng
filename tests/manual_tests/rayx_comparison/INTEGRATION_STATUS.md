# RayX integration validation

The backend supports sequential CPU tracing, deterministic per-point seeds,
RAY-UI preparation (default), direct import of resolved RMLs, outgoing CSV exports,
and in-memory RayPyNG analysis when raw rays are discarded. RayX defaults to
Python analysis with native RAY-UI analysis disabled. `rayx_seed` controls the base
seed. `rayx_prepare="direct"` explicitly bypasses RAY-UI resolution.

The local source snapshot builds a macOS arm64 Python 3.12 wheel. Its independent
Git repository records the populated engine and wrapper sources and has no remote.

## Reproduce the comparison

From the repository root, with the local RayX wheel installed, run:

```sh
python tests/manual_tests/rayx_comparison/validate_backends.py \
  --output /tmp/rayx-validation \
  --ray-path "$HOME/Applications/Ray-UI_stable"
```

Defaults are one million rays, three energies (200, 1500, 2200 eV), ten repeats,
one worker, all optical elements, and retained raw exports. The output contains
both backends' per-round data, comparison.csv, and timing.json. Use
`--discard-raw` to exercise in-memory analysis. Use a fresh output directory for
each benchmark. Collect paired runs with alternating backend order before making
speed claims. This diagnostic currently reports differences without an automatic
scientific-equivalence verdict.

## Initial findings

A preliminary 10,000-ray design-energy scan took 6.18 seconds for RAY-UI and
4.46 seconds for RayX, including preparation, exports, and analysis. These single
runs used the pre-existing Mac worktree installation and cannot establish a
statistically reliable speedup or characterize the newly built wheel.

The initial source flux differed by a factor of three because the adapter
recomputed a value RAY-UI had already resolved. Prepared RMLs now retain that
resolved flux. Downstream weighted transmission and spot distributions also
differed substantially. These discrepancies require scientific investigation.
The backend has not passed the accuracy acceptance gate and is experimental.

Outstanding acceptance work includes analytic geometry fixtures, frozen scientific
margins, distribution comparisons and confidence intervals, slit-width scans,
multiple workers, retry/resume reproducibility, independent paired timing runs,
and peak-memory measurement. Direct preparation requires separate validation.

The newly built wheel passed its installed-package CPU trace check. CSV and
in-memory analysis agreed to 1e-10 at the source and first mirror in a seeded
10,000-ray Simulate.run comparison using that wheel.

## Three-energy diagnostic run

100,000 rays per point, three repeats, all elements, one worker, retained exports.
RAY-UI completed in 168.00 s and RayX in 58.23 s. This single paired scan used
the existing Mac worktree package, before the final metadata-preservation change.
It is diagnostic evidence, not the planned confidence-qualified benchmark.

Source photon flux agreed at all three energies after preserving resolved flux.
At 1500 eV the detector photon flux averaged 5.6717e10 for RAY-UI and 9.2487e9
for RayX. Detector vertical FWHM was zero in the adapter output. Inspecting RayX
raw events confirmed nonzero position_z spread and zero position_y on the image
plane. The direct position_y -> OY mapping is incorrect for that plane. General
outgoing-coordinate conversion must be derived and validated for sources, curved
surfaces, slits, and image planes before trusting downstream widths/divergences.
The transmission discrepancy also remains unresolved. Scientific parity fails.

Raw artifacts for this local run are in /private/tmp/rayx-validation, including
comparison.csv and timing.json. CSV/in-memory parity was also exercised using
the newly built wheel. Focused runner, simulation, export, postprocessing, and
adapter regression tests pass. No production parity claim is supported yet.

## Follow-up coordinate correction

XY design-plane positions and directions now undo RayX's internal Y/Z swap.
See [the transmission investigation](TRANSMISSION_INVESTIGATION.md) for updated
coordinate comparisons and the remaining coating, weighting, and scan-geometry
discrepancies. The zero vertical width above describes the earlier adapter.

## Corrected local engine and no-grating comparison

The confirmed optical-table, coating-import, roughness, and dipole-sampling
fixes are implemented in the independent local copy. The latest comparison
explicitly disables grating losses in both engines. See
[post-fix parity](PARITY_AFTER_FIXES.md) for transmission, bandwidth, focus,
tests, and the remaining off-design mismatch. Earlier timing and flux numbers
above describe previous builds and configurations.
