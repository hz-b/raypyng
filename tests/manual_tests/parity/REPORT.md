# RayPyNG and Rayx CDR validation baseline

This report records the original run before the fixes in
[INDEPENDENT_FIXES.md](INDEPENDENT_FIXES.md) and the export changes in
[RAY_PATH_AUDIT.md](RAY_PATH_AUDIT.md). The
[full candidate replay](output/full-replay/REPORT.md) covers the same frozen
point list and includes the 1% detector comparisons.

## Results

No CDR script established backend parity in this build. The full matched
workflow completed for both eligible QMAP scripts. The remaining 592 pairs
were blocked by native source emission or RML import during preflight.
Representative full-count Harmony-X, SI2 VLS1 and SI6 runs verified the
corresponding failure modes.

| Script | Pairs completed | Ray-UI wall time | Rayx wall time | Ray-UI / Rayx |
| --- | ---: | ---: | ---: | ---: |
| `simulation_QMAP.py` | 18 / 18 | 127.1 s | 144.7 s | 0.88× |
| `simulation_QMAP_rp.py` | 18 / 18 | 114.8 s | 139.9 s | 0.82× |
| All other CDR scripts | 0 / 592 | — | — | — |

Each QMAP point used 50,000 rays. The first-harmonic input flux agreed
exactly wherever the common undulator table covered the energy. Detector
flux and transmission disagreed. At 150 eV the QMAP detector transmission
was 0.098% in Ray-UI and 0.330% in Rayx. The corresponding first-harmonic
flux was 1.41 × 10¹² and 4.76 × 10¹² photons/s. Energy σ was 1.49 times
as large in Rayx at that point. Four QMAP Ray-UI points at 750, 800,
850 and 950 eV had zero detector survivors while Rayx had nonzero intensity.

Pointwise approximate transmission-difference intervals exclude zero
at 100–250 eV and 550–950 eV in QMAP, and at 100–200 eV and
600–950 eV in QMAP RP. The 100 eV native setup warned that its grazing
angle is negative. At 300 eV, the template design energy, the QMAP RP
energy σ and both focus σ ratios were within 3% of one. This single
point gave 0.300% versus 0.269% transmission. Several shape metrics agree near design energy while the scan contains
large off-design discrepancies.

Nine QMAP and five QMAP RP detector pairs had fewer than 20 effective
samples on at least one side. Focus, centroids and distribution shapes
are inconclusive for those pairs. Among points with enough samples to
report approximate intervals, the QMAP focus σ and centroid intervals
resolved a vertical width difference at 500 eV and a vertical centroid
difference at 400 eV. In QMAP RP they resolved a horizontal width difference
at 950 eV, vertical width differences at 550, 650 and 700 eV, and a
horizontal centroid difference at 200 eV. These are pointwise sampling
intervals. The paired RMLs show a PGM configuration mismatch, so the results
cannot isolate native versus GraxPy efficiency across the sweep.

## Backend defects isolated

| Finding | Evidence | First divergence |
| --- | --- | --- |
| Standard Simple Undulator emits invalid positions and directions | The 500 eV Harmony-X 1200 micro point produced zero detector rays in Rayx and 2,804 in Ray-UI. GraxPy converged at 11.426% p efficiency. An all-element rerun stopped at the Rayx source export. All 1,000,000 emitted Rayx rows had non-finite horizontal and vertical positions and directions. Ray-UI emitted 1,000,000 finite rays. | `SU`, before M1 and the PGM |
| Rayx RML importer fails on an aperture or screen bundle | AI-XPRESS Si(111) first hutch fails inside `rayx.import_beamline` with `map::at: key not found`. The prefix probe first fails when `Aperture_M1` is appended. The native type map has neither `Aperture` nor `ImagePlaneBundle`. | Import, before tracing. Apertures also occur in nano-focus variants, and the MATNAME DCM fails at `Exit_Slit_Screen`. |
| Automatic SX700 geometry overrides QMAP's constant deviation | QMAP has an enabled `deviationAngle` and disabled `cFactor`. At 100 eV the prepared native grating angles are grazing α = −0.5062° and β = 7.0114° with deviation 173.4948°. Rayx uses cff = 2.25, giving grazing α = 3.4598°, β = 7.8040° and deviation 168.7361°. M2's grazing angle consequently changes from about 3.2526° to 5.6319°. | PGM preparation, starting at M2 |
| Current automatic efficiency adapter rejects VLS | SI2 VLS1 reaches GraxPy parameter extraction and fails on `lineSpacing=1`. Its RML is retained. The same guard applies to the two refocused SI5 VLS models. | Grating model preparation, before tracing |

At 150 eV both staged traces start with 50,000 rays, and the source
energy and position standard deviations agree within 1%. A smaller
intensity difference is visible after M1 (92.47% Ray-UI versus 91.25%
Rayx). At M2 it grows to 74.14% versus 61.55%, alongside the first
confirmed PGM geometry difference. At PG, native loss and the GraxPy
correction act on different incidence conditions. The prepared
deviations at 150 eV are 173.495° and 170.802°.

The separate 150 eV grating-loss control saved both engines' RMLs with
`gratingEfficiency=0`, `fullEfficiency=0`, grating `reflectivityType=0`
and `surfaceCoating=0`. M2's discrepancy persists under this control.
The detector transmission is 1.342% versus 1.164%, and Rayx's detector
energy σ remains 1.47× Ray-UI's. The residual includes the mount mismatch
and differences in upstream intensity handling. Focus conclusions use the detector plane.

The dedicated 2 keV SI6 pilot traced successfully in Ray-UI and retained
309 detector rays with 0.1236% transmission and 8.05 × 10⁹ photons/s.
The prefix import test independently located `Aperture_M1` in both
saved versions of the pilot RML. The error precedes either silicon
crystal, after the finite dipole source probe.

The local Rayx source strongly identifies the first defect. The
[`SimpleUndulatorSource` constructor](../../../rayx-python/extern/rayx/Intern/rayx-core/src/Shader/LightSources/SimpleUndulatorSource.cpp#L55)
computes wavelength from the uninitialized `m_photonEnergy` member.
The energy sampler still populates the energy field independently. At 500 eV
both source spectra have approximately 0.1444 eV standard deviation, consistent
with the 0.1% uniform energy spread. QMAP's `sigmaType=6` falls through to zero
undulator contribution in the local Rayx implementation. It emits finite rays
using its electron emittance and is the only CDR source mode that passed
together with its full RML import. The fixed-deviation PGM defect is independent
of the source defect.

The undulator RMLs specify linear polarization, with the Harmony-X and QMAP
examples set to `linearPol_0=1`, `linearPol_45=0`, and `circularPol=0`.
That is a source-frame specification. Mirror transport and grating orientation
determine the local p fraction; the single GraxPy efficiency uses nominal p.
The observed non-finite source emission, importer failure, and different
resolved mount angles occur independently of that polarization approximation.

## Local-periodic VLS sensitivity

At the prepared SI2 VLS1 point (100 eV, nominal grazing incidence 5.098°),
three blazed GraxPy models converged with the same numerical settings.
At −80, 0 and +80 mm along the 160 mm ruled length the local densities
were 490.74, 500.00 and 513.56 lines/mm. The computed first-order p
efficiencies were **21.05%, 20.43%, and 19.70%**. The centre model is
within 0.74 percentage points of either end at fixed incidence. This
supports a nominal-period approximation for this efficiency example.
The probe varies density alone. It does not measure the actual illuminated
footprint, polarization mix or changing local incidence, or address
the existing source failure. The VLS law remains applicable to the
optical trace. The solver inputs, convergence records and snippets are in
`output/vls-local/`.

## Coverage and configuration

All 628 frozen points received a native source diagnostic and their 39
configurations received an import-prefix check. 512 points with Simple
Undulator sources produced non-finite position and direction components for
all 64 diagnostic rays. Of those, 50 also failed import on an aperture and
20 on a screen bundle. The 80 AI-XPRESS dipole points emitted finite source
rays but failed on the first aperture. The remaining 36 points are QMAP and
QMAP RP. The diagnostics used a reduced sample only to identify source
failure. End-to-end attempts retained the CDR ray counts.

Nine configurations covering 150 points use external absolute grating
efficiency curves, including the 2400 l/mm multilayers and HR-RIXS 6000.
Multiplying these curves by an automatic groove efficiency would apply two
grating-efficiency models. The fixture retains the curves; source preflight
blocks these configurations in this baseline. VLS support would still need
an explicit model for local period, profile and coatings after the source is
fixed.

The run used the dirty `codex/postprocessing-step-two` checkout at
`b880ba54388ea1c29abb45b1cd079de3763248c8`. Python 3.12.13 imported RayPyNG
2.0.0a6 from this checkout's `src/`, Rayx 0.4.5.post6 from the local
`.venv`, and GraxPy 0.6.3, NumPy 2.5.5 and pandas 3.1.2 from the cached
`/tmp/raypyng-grax-063` directory. Ray-UI build 161.412 ran from the stable
application bundle. The machine was macOS 27.0.1 arm64. Rayx traced on CPU
with a build without OpenMP. Each timed point used one spawned worker
and a fresh in-process GraxPy cache. Both backends retained the raw
outgoing exports and used the same Python analysis. Rayx's measured time
includes the Ray-UI preparation trace and the GraxPy solve. Worker progress
logs combine preparation, tracing, export and analysis; no per-stage timing
was recorded in the primary runs. The first QMAP Rayx timing overlapped
about four seconds of Harmony-X diagnostic cleanup. The report treats the
affected timing as preliminary. The QMAP ratio remains 0.88× when
that pair is excluded.

See [README.md](README.md) for reproduction information,
[points.json](points.json) for the frozen inputs,
and [manifest.json](manifest.json) for original source paths and revisions.

The targeted PGM, GraxPy and Rayx unit tests passed (51 tests). The suite
was linted and all 146 fixture hashes were checked against the manifest.
