# Post-fix parity with grating losses disabled

## Result

At the 1500 eV design energy, coated-mirror transmission agrees within 0.80%.
With uncoated, 100% reflective mirrors, detector flux agrees within 0.13% at
200 and 1500 eV. A 1.38% deficit remains at 2200 eV. Coated transmission away
from the design energy still fails parity, even though normalized detector
energy and focus distributions agree closely.

## Local engine corrections

- Retain parsed NFF rows, use three-column molecular tables after their three
  header lines, and read the complete two-header-line Cromer tables.
- Use the actual material number for Cromer density/mass conversion, and require
  energies to be within a table's range instead of extrapolating across edges.
- Import the active top layer, reverse RAY-UI's substrate-to-vacuum coating
  order for the shader, resolve single-coating materials separately from the
  substrate, and accept omitted coating roughness as zero.
- Apply interface roughness attenuation. Initialize multilayer storage and
  inspect only its populated material entries when loading optical constants.
- Compute dipole critical energy from electron energy and bending radius. Use
  total Stokes intensity S0 for the angular rejection envelope, with a guarded
  scan over the proposal domain. The former envelope used circular polarization.
- Emit equal-intensity dipole photons in an orthonormal transverse basis after
  sampling their angular intensity distribution. Transport that basis during
  grating diffraction while preserving intensity.
- Interpret RML energy-spread units correctly. RayPyNG's compatibility conversion
  now writes the matching numeric eV unit as well as its comment.

RayX still supplies grating diffraction geometry without computing groove
transmission efficiency. This check disables `gratingEfficiency`,
`fullEfficiency`, and grating `reflectivityType` in RAY-UI. It also removes the
coating from the grating. The same template settings are used in RayX. Diffraction,
slits, and optical cutouts remain active. No RAY-UI-derived grating-efficiency
coefficients are supplied to RayX.

## Method

Both engines run through `Simulate.run()` with one worker, three independent
repeats at 200, 1500, and 2200 eV, and retained raw detector exports. Coated cases
use 1,000,000 source photons per point per repeat. Ideal-mirror controls use
200,000. RAY-UI preparation resolves each RayX point. Source photon flux agrees
between the corresponding engine inputs. RAY-UI's loss sampling is compared
with the sum of RayX outgoing intensity weights, including zero contribution
from source photons that fail to reach the detector.

Reference installation is `~/Applications/Ray-UI_stable`. Dataset manifests
record settings, timing, installed extension location, and its SHA-256. These
runs used corrected RayX 0.4.5.post5. The final installed 0.4.5.post6 additionally
rejects inactive top-layer parameters. A seeded complete active-top-layer trace
was verified bitwise identical across these builds. The final build passed
75 tests covering the local RayX package and the relevant RayPyNG paths.

## Detector transmission

| Mirrors | Energy (eV) | RAY-UI transmission | RayX transmission | RayX / RAY-UI | Approximate 95% ratio interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Coated | 200 | 1.0870% | 1.5069% | 1.3863 | 1.3691–1.4036 |
| Coated | 1500 | 2.2693% | 2.2873% | 1.0080 | 0.9996–1.0163 |
| Coated | 2200 | 1.3015% | 0.1677% | 0.1289 | 0.1275–0.1302 |
| 100%, uncoated | 200 | 3.2507% | 3.2508% | 1.0001 | 0.9805–1.0196 |
| 100%, uncoated | 1500 | 8.3822% | 8.3930% | 1.0013 | 0.9895–1.0131 |
| 100%, uncoated | 2200 | 10.1723% | 10.0318% | 0.9862 | 0.9757–0.9967 |

Intervals use the Monte Carlo variance of per-source-photon weights and the
ratio delta method. They describe sampling uncertainty. The small ideal-mirror
2200 eV deficit is statistically resolved by this approximation and remains
unexplained. All three ideal controls have equal source fluxes across engines,
so the transmission ratios are also photon-flux ratios.

## Detector energy bandwidth and focus

Current RayPyNG histogram FWHM values for coated mirrors are:

| Energy (eV) | Bandwidth, RAY-UI / RayX (eV) | Horizontal focus, RAY-UI / RayX (µm) | Vertical focus, RAY-UI / RayX (µm) |
| --- | ---: | ---: | ---: |
| 200 | 0.02747 / 0.02737 | 113.47 / 113.10 | 43.90 / 44.26 |
| 1500 | 0.49544 / 0.51150 | 109.95 / 112.06 | 44.75 / 45.11 |
| 2200 | 0.90692 / 0.93493 | 111.95 / 116.83 | 44.87 / 45.03 |

Across both mirror configurations and all energies, RayX intensity-weighted
standard deviations differ from RAY-UI by at most 0.81%. Every conditional
bootstrap sigma-ratio interval includes one. These intervals use 300 resamples
with equal backend sample sizes capped at 5,000 detector photons. This supports
consistency of normalized distribution widths at the available precision.

The existing FWHM estimator uses a sample-size-dependent histogram and is more
variable. In the ideal 1500 eV control, its raw bandwidth FWHMs differ by about
7.5% despite sigma agreement within 0.17%. The report also includes an 80-bin
common-grid FWHM comparison and conditional multinomial bootstrap intervals.
The width checks do not establish full transmission equivalence.

## Remaining scan-angle mismatch

The reference RMLs change the premirror grazing angle from 5.63194 degrees at
200 eV to 2.05729 degrees at 1500 eV and 1.69879 degrees at 2200 eV, while their
saved world direction vectors remain at the design configuration. RayX imports
those saved vectors. The large off-design discrepancies appear with
angle-dependent mirror losses enabled. The ideal controls largely remove them.
This supports investigating consistency between the calculated scan angles and
the imported optical frames. It does not isolate all residual errors or prove
that material-data differences are absent.

Full coated energy-scan parity remains unfulfilled. Grating efficiency has also
not been independently implemented or validated.

## Reproduction and artifacts

From the repository root, with the corrected local wheel installed:

```sh
python tests/manual_tests/rayx_comparison/check_fixed_parity.py \
  --engine ray-ui --output local/rayx_parity_2026-12-18 \
  --ray-path "$HOME/Applications/Ray-UI_stable"
python tests/manual_tests/rayx_comparison/check_fixed_parity.py \
  --engine rayx --output local/rayx_parity_2026-12-18 \
  --ray-path "$HOME/Applications/Ray-UI_stable"
python tests/manual_tests/rayx_comparison/summarize_fixed_parity.py \
  --output local/rayx_parity_2026-12-18
```

The ignored `local/rayx_parity_2026-12-18/` directory retains raw detector CSVs,
per-point RMLs, manifests, `transmission.csv`, `widths.csv`, `per_repeat.csv`, and
`detector_parity.png`. The local source copy contains the fixes and native
regression tests. Build artifacts are in `/private/tmp/rayx-fixed-wheels`.

## Follow-up — explicit PGM positioning

The remaining angle/frame inconsistency is addressed by automatic SX700 preparation for the RayX engine.
See [PGM helper validation](PGM_HELPER_VALIDATION.md). The automatic RayX run resolves the large off-design discrepancies, with
residual flux differences of about 1.4% or less in the latest native-reference
check. The results above document the earlier scan without explicit PGM
positioning.
