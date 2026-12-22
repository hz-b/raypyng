# SX700 PGM helper and validation

## Interface

`raypyng.update_pgm(rml, premirror, grating, energy_eV=..., cff=...,
order=..., line_density=...)` updates both optical positions, complete orientation
frames, distances, source energy, grating settings, and derived angles. Names or
RML object references are accepted. Omitted settings are read from the RML.

`calculate_pgm_angles` solves the signed grating equation and fixed-focus
constraint. `calculate_pgm_geometry` constructs the optical frames independently
of an RML file. Returned alpha/beta are signed angles from the grating normal.
Grazing angles are exposed explicitly on the returned angle object.

For automatic scan preparation:

```python
from raypyng import Simulate

sim = Simulate('beamline.rml', engine='rayx')
sim.params = [{sim.rml.beamline.Dipole.photonEnergy: [200, 1500, 2200]}]
```

The RayX engine detects adjacent premirror/grating pairs with `systemMount=1`
on both components. The PGM calculation runs on each generated point, including
cached RML inputs. A separate RML instance holds the computed frames, keeping
the template geometry and resume signature stable across the scan. Incomplete
marked pairs fail before tracing. The RAY-UI backend uses its native positioning.
`update_pgms(rml)` exposes the same automatic detection for standalone use.

## Mount geometry

The selected existing RML/SX700 model fixes the grating optical centre using
`pimpaleX0` and `pimpaleY0`, relative to the incoming beam and preceding optical
element. Both world positions are reconstructed. On an energy-only scan, the
grating centre retains its mount-defined position, both optics rotate, and the
premirror intercept translates along the incoming line. Changing the mount
offsets translates the grating centre and recalculates the premirror position.

For longitudinal offset L and transverse offset h, the premirror distance is
`L - h/tan(2*theta)` and mirror-to-grating distance is `h/sin(2*theta)`.
The mirror grazing angle is `theta = (grazing_alpha + grazing_beta)/2`.
The constructed frames satisfy specular mirror reflection and the grating
vector equation, returning the central ray to the fixed exit direction.

The input must contain one source, adjacent plane mirror/grating elements, and
an upstream object in the same placement frame. Central line density sets the
angles for a VLS plane grating. Curved-grating positioning and separate mechanical
pivot offsets require another mounting model. Zero order and cff=1 do not
uniquely determine this SX700 geometry and are rejected.

The angle convention follows the grating equation and cff definition described
in the [X-Ray Data Booklet](https://cxro.lbl.gov/PDF/X-Ray-Data-Booklet.pdf).
The distinction between the beam footprint and mechanical optical offsets is
also discussed in [Wang et al. (2025)](https://doi.org/10.1107/S1600577525003200).

## Independent RAY-UI readbacks

Twenty configurations varied photon energy (200–2200 eV), central groove density
(600, 1200, 2400 lines/mm), cff (1.5, 2.25, 4), and diffraction order (1, 2).
RAY-UI received the scalar input settings independently of the helper's results.
The largest alpha/beta/premirror-angle difference was 3.6e-13 degrees.

Distance readbacks differ from the exact fixed-offset calculation by up to
0.0104 mm in this grid. The three original comparison energies at cff=2.25,
1200 lines/mm and first order differed by at most 0.00123 mm. These residuals
are retained in `geometry.csv`. The validation asserts angle agreement and
records distance differences. It does not claim bitwise reconstruction of
RAY-UI's internal positioning solver.

Analytic tests check orthonormal right-handed frames, the grating equation,
mirror-to-grating intersection, and the fixed outgoing chief ray. Additional
tests cover signed orders, invalid/degenerate configurations, repeated updates,
atomic failure, and scan generation/resume stability. Automatic detection tests additionally cover renamed elements, manual mounts,
incomplete marked pairs, cached inputs, backend selection, and all four scan
inputs. The focused geometry/simulation/export/backend suite passed 41 tests.
The earlier combined RayX/RayPyNG suite passed 95 tests before the automatic
selection change.

## End-to-end automatic transmission check

The RayX run used only `engine="rayx"`, with PGM detection enabled by the RML
markers. It ran three repeats of 200,000 source photons per energy for coated
and ideal-mirror configurations. The native RAY-UI reference used three repeats
of 1,000,000 photons for coated mirrors and 200,000 for ideal mirrors. RAY-UI used
its own positioning. Grating efficiency and grating reflectivity were disabled.
Diffraction and aperture clipping were active. The RayX build was 0.4.5.post6.

| Energy (eV) | Coated mirrors, RayX/RAY-UI flux | Approximate 95% interval | 100% uncoated mirrors, RayX/RAY-UI flux |
| --- | ---: | ---: | ---: |
| 200 | 0.99545 | 0.97800–1.01289 | 1.00026 |
| 1500 | 1.01348 | 1.00215–1.02481 | 1.00129 |
| 2200 | 0.99410 | 0.98174–1.00646 | 0.98619 |

The automatic run reproduced all 18 RayX detector CSVs from the earlier explicit
helper experiment byte for byte. This verifies the default simulation path
applies the same geometry without a PGM argument or element names.

The earlier large coated discrepancies (+38.6% at 200 eV and -87.1% at 2200 eV)
are removed. Residual flux differences reach 1.38% in this native-reference
comparison. The approximate sampling intervals exclude one for coated 1500 eV
and ideal 2200 eV, so full equivalence remains unproven.

Normalized detector bandwidth and focus standard deviations differ by at most
0.85% across both mirror configurations and all energies. Their sampling
intervals include one. Histogram FWHM values are more sensitive to binning and
sample size. The stored tables include current RayPyNG FWHMs, a common-bin
comparison, and weighted standard deviations.

The earlier matched-helper experiment, with geometry explicitly prepared for
both engines, remains in `local/rayx_pgm_parity_2026-12-18/`. The automatic check
and native reference data are in `local/rayx_auto_pgm_parity_2026-12-18/`.

## Reproduction

```sh
python tests/manual_tests/rayx_comparison/check_pgm_geometry.py \
  --ray-path "$HOME/Applications/Ray-UI_stable" \
  --output local/pgm_geometry_2026-12-18
python tests/manual_tests/rayx_comparison/check_fixed_parity.py \
  --engine ray-ui --rays 1000000 --control-rays 200000 \
  --output local/rayx_auto_pgm_parity_2026-12-18 \
  --ray-path "$HOME/Applications/Ray-UI_stable"
python tests/manual_tests/rayx_comparison/check_fixed_parity.py \
  --engine rayx --rays 200000 --control-rays 200000 \
  --output local/rayx_auto_pgm_parity_2026-12-18 \
  --ray-path "$HOME/Applications/Ray-UI_stable"
python tests/manual_tests/rayx_comparison/summarize_fixed_parity.py \
  --output local/rayx_auto_pgm_parity_2026-12-18
```

The ignored local directories retain reference/helper RMLs, per-point detector
exports, geometry comparisons, manifests, transmission and width tables, and
normalized detector plots.
