# Scanning energy with RAYX

Use a build exposing both `resolve_rml` and `Beamline.set_photon_energy`.
The original version string alone cannot identify these capabilities.
The native workflow runs without Ray-UI. RayPyNG still handles scan orchestration,
source normalization and GraxPy efficiency where configured.

```python
import rayx

beam = rayx.import_beamline("beamline.rml", geometry="auto")
for energy in (10000, 20000, 30000):
    beam.set_photon_energy(energy)
    beam.update_geometry()  # optional, trace also resolves pending changes
    rays = beam.trace(sequential=True, seed=17, threads=2,
                      device_type=rayx.DeviceType.Cpu)
    resolved_xml = beam.to_rml()
```

Choose energies within the beamline's operating range. For an in-plane grating
named PG, `beam.set_parameter("PG", "cFactor", 3.0)` queues a numeric RML
parameter. Batch changes before tracing. Accessing elements or sources also
applies pending changes. To save a point, write the returned XML to a new file.
The authored input stays unchanged. Development chapter layouts and the
shared tracing ray count are supported.

Default imports keep authored geometry until the first automatic setter.
Use `geometry="manual"` for scripts that edit positions or orientations
directly. That mode rejects automatic setters. Automatic updates rebuild the
design from authored XML and accepted scalar edits in memory. Direct changes
to arbitrary native fields can be lost. Correct an invalid pending value
using the same key, or reimport to discard all pending changes.

For smaller CPU outputs pass `record_objects=[...]` with the exact source
and detector names. Use `record_attributes` for selected fields. Omit both
for full history. RayPyNG chooses outputs from the configured exports and
can reuse a compatible Dipole or Simple Undulator template within one worker.
Each scan point still has its own output files and native preparation step.

## Reproducing checks from the RayPyNG root

```sh
python -c 'import rayx,pytest,sys; sys.exit(pytest.main(["-q","rayx-python/tests","tests/unit"]))'
python rayx-python/tools/bench_cpu.py --case 001 --scan
python rayx-python/tools/bench_cpu.py --case 088 --select
```

Use the same interpreter, material priority, thread count and ray count on
both builds. The benchmark defaults to 20,000 rays, two CPU threads, one
warmup and five timed repetitions. Scan timing includes three energy points,
worker startup and output. Selected single-point timing deliberately transfers
fewer events. Child peak RSS measures the largest child, not total memory.

## Validation scope

The frozen Ray-UI Development references in `tests/res/cdr.json.gz` and
`tests/res/mounts.json.gz` cover 111 CDR settings excluding QMAP, 13 grating
variants and 18 crystal variants. The reference executable SHA-256 was
`dec60cd4a70c8e93d72f3d5d6098b39b997f62e02310f199a0c455dd35da2e8e`.
Run the tests without Ray-UI. Compare positions within 1e-5 mm and direction
components within 1e-8, both absolute. Seeded CPU history checks compare
against pre-change RAYX results separately for Palik and Henke.

Crystal presets cover Si, Ge, SiC, InSb, quartz, beryl and diamond. See the
[IUCr description of the Cromer–Mann coefficients](https://dictionary.iucr.org/Cromer%E2%80%93Mann_coefficients)
for the neutral atom form factor. Custom crystal types are unsupported.
Off-plane mounts, arbitrary fixed-exit constraints and transformed nested groups
still need independent Development comparisons. GPU parity is untested.

At 30 keV, an AI-XPRESS variant check with 100,000 incident rays gave the
following second-crystal throughput. Ray-UI counts surviving rays while RAYX
sums weights. These low counts leave statistical uncertainty about the
differences. The ±2% target remains unverified across variants.

| Variant | Development | RAYX | Relative difference |
|---|---:|---:|---:|
| Ge | 2225 | 2242.21 | +0.77% |
| Spacing gradient | 1056 | 1018.06 | −3.59% |
| Quartz | 115 | 124.22 | +8.02% |
| Beryl | 367 | 334.94 | −8.74% |

## Local Henke CPU measurements

| Three-point scan | Earlier median | native3 median | Largest child RSS |
|---|---:|---:|---:|
| HARMONY-X | 4.844 s | 3.490 s | 409 → 302 MiB |
| AI-XPRESS Si(311) | 1.777 s | 1.349 s | 214 → 163 MiB |

The AI-XPRESS comparison used the updated RayPyNG adapter on both builds
to isolate the RAYX change. The HARMONY-X comparison includes adapter changes.
These short scans do not characterize long-run worker scaling.
