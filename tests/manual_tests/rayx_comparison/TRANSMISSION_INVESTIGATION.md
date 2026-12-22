# Coordinate conversion and transmission investigation

## Coordinate correction

RayX records interactions in its internal surface frame. `Element.cpp` applies a
Y/Z permutation when compiling a `DesignPlane::XY` object into the internal XZ
surface plane. The inverse is the same permutation. The adapter now reads each
element's design plane at import and restores both positions and directions for
XY elements, including slits and image planes. XZ objects and source events
already use their design axes.

A 100,000-ray, 1500 eV comparison against the saved RAY-UI run gives detector
vertical position standard deviations of 0.01329387 mm for RAY-UI and
0.01316566 mm for RayX after conversion. The old adapter produced zero. The
mean longitudinal direction is approximately +1 in both engines after conversion.
These are independent samples. This comparison checks the coordinate fix and
does not establish scientific equivalence of the complete distributions.

The regression suite exercises signed nonzero position and direction components,
unchanged source axes, and actual engine output at XY planes. All 44 focused
simulation, export, postprocessing, efficiency, and adapter tests pass.

## Transmission measurements

The diagnostic used `/private/tmp/rayx-validation/RAYPy_Simulation_ray-ui/round_0`,
100,000 requested rays, sequential CPU tracing, seed 42, and the same resolved
RML for each engine. RAY-UI losses appear as fewer output rows with constant S0.
RayX retains rays with reduced electric field amplitudes. Both row counts and
summed weights are therefore needed to locate a discrepancy.

At 1500 eV:

| Element | RAY-UI surviving rows | RayX outgoing rows | RayX current weight sum |
| --- | ---: | ---: | ---: |
| M1 | 61,205 | 69,797 | 44,518.05 |
| Premirror M2 | 27,917 | 69,796 | 1,186.15 |
| PG | 1,308 | 25,349 | 566.34 |
| Exit slit | 344 | 7,407 | 105.50 |
| Detector | 273 | 7,407 | 44.80 |

### Legacy coating import skips the top layer

In the vendored engine's `Rml/xml.cpp`, `paramRAYUICoating` enters the top-layer
block only when `paramStr(..., "materialTopLayer", ...)` fails. A present top
layer is consequently omitted. The fixture specifies a 0.4 nm B4C top layer
above Ir/Cr coatings. Changing only the coating representation to explicit
`Coating/layer` entries while retaining the geometry changed the premirror
weight sum from 1,186 to 67,534. This is a sensitivity experiment, not a validated
coating correction. It does not reproduce the reference transmission.

Additional source findings require verification before changing the engine:
`getSurfaceCoating` imports a single coating using `parseMaterial`, whose lookup
prefers the substrate. `behaveGrating` changes ray direction without applying
coating diffraction efficiency. The multilayer propagation code does not consume
the stored interface roughness values. These prevent assuming that the two
engines implement the same coating model even after fixing top-layer import.

### Source weighting applies angular intensity again

`DipoleSource::getPsiandStokes` accepts angles by rejection sampling using
`stokes[0] / m_maxIntensity`. `genRay` also encodes that angular intensity in the
emitted electric field. The adapter currently normalizes outgoing |E|² using the
mean emitted |E|². That weights an already sampled distribution again.

An ideal-reflectivity run isolates this effect. For the same RayX sample at the
detector, there were 7,370 outgoing rays. Current weights summed to 9,693.61.
Normalizing each ray against its own emitted |E|² instead gave 7,370.00. At the
coated detector, the same normalization changed 44.80 to 34.06, so correcting
source weighting alone will not resolve the coating discrepancy. A weighting
change needs an explicit contract for each supported source sampling model.

### Resolved scan files contain stale premirror axes

Saved RAY-UI files contain these premirror values:

| Energy (eV) | Grazing angle (degrees) | worldZdirection Y component |
| --- | ---: | ---: |
| 200 | 5.631940 | 0.03589899605 |
| 1500 | 2.057295 | 0.03589899605 |
| 2200 | 1.698788 | 0.03589899605 |

The world direction vectors are identical despite the changed calculated angle.
At 2200 eV, the mean outgoing premirror local DY is 0.02964511 in RAY-UI and
0.03589900 in RayX. RayX imports the saved axes. Consequently a RAY-UI trace/save
alone does not ensure the scan geometry RayX imports matches the geometry
RAY-UI traced. Geometry resolution must update consistent positions and axes,
with special care for the coupled SX700 premirror/grating system.

## Current status

Coordinate conversion is corrected. Transmission parity remains unresolved.
The diagnostic does not change coating physics, source weighting, or geometry
resolution. No fitted scale factor has been applied. Local raw diagnostic tables
are `/private/tmp/rayx-coordinates-transmission.csv`,
`/private/tmp/rayx-weight-comparison.csv`, and `/private/tmp/rayx-coating-probe.csv`.
The ordinary comparison runner retains the per-element reference outputs needed
for subsequent regression work.

## Native optics investigation

The standalone `diagnose_optics.py` probe compiles the vendored engine's actual
material loaders, refractive-index lookup, and multilayer Fresnel implementation.
It supplies local resource discovery and quiet logging. A second build adds the
missing NFF append statement to a temporary source copy, isolating that change.

### Confirmed dominant defect — NFF rows are discarded

`Material/NffTable.cpp` parses each row into `NffEntry e`, then reaches the next
iteration without appending `e` to `out->m_Lines`. The loader returns success.
Native calls for Ir, Cr, and Si all reported zero loaded rows despite populated
input files. Ir and Cr have no applicable Palik data at 1500 eV. The engine then
uses Cromer data starting above 5 keV and extrapolates down to 1500 eV. There is
no range rejection in that fallback. Cromer conversion also asks for atomic mass
and density using the zero-based loop index instead of the material number.

For the vacuum/Ir(30 nm)/Cr(6 nm)/Si stack at 1500 eV and a grazing angle of
2.0572947 degrees, native s-polarized intensity reflectivity is:

| Calculation | Reflectivity |
| --- | ---: |
| Current engine | 0.02665748 |
| Same code with NFF rows retained | 0.54533561 |
| RAY-UI saved premirror s reflectivity | 0.457037 |

The full RayX trace has a median per-ray intensity retention of 0.02664241 at
the premirror, agreeing with the native calculation. This connects the large
observed loss directly to the material-table defect. The NFF change alone does
not reproduce the RAY-UI coating model. At M1's one-degree grazing angle the
same counterfactual changes reflectivity from 0.637785 to 0.809102.

### Confirmed compound-table layout defects

`Material.cpp` packs molecular rows as `(energy, n, k)`. `RefractiveIndex.cpp`
divides row counts by four and advances four doubles per row. `MolecTable.cpp`
also skips two header lines, importing the third header line as an optical-data
row. For B4C it imports `(5, 55.251, 2.52)`, the material metadata, before the
actual data beginning around 30 eV.

At 1500 eV the native lookup returned `6387.48536231 + 0.811061705794i`.
Independent three-column interpolation of the supplied B4C optical table,
skipping all three header lines, gives
`0.999774096004 + 0.00000736115174i`.
The earlier explicit-top-layer sensitivity experiment therefore also exercised
this corrupt compound lookup. Its large transmission change is not evidence
that the top-layer physics was correct. Top-layer import and compound lookup
must be corrected together.

### Confirmed missing grating attenuation

`behaveGrating` updates diffraction order and direction without changing the
electric field. Per-path measurements across PG give an intensity-retention
ratio of 1 to floating-point precision. At 1500 eV RAY-UI's saved grating
s reflectivity is about 0.116, and the fixture requests derived reflectivity.
RayX therefore omits a loss mechanism that the reference includes. This loss
acts in the opposite direction from the excessive mirror attenuation, so their
combined effect can partially mask individual defects.

### Remaining coating-model differences

The top-layer presence condition is reversed. Single-coating material import
uses the substrate-preferring material lookup. Multilayer roughness is stored
but unused by the propagation calculation. Layer ordering also requires checking:
a native counterfactual with retained NFF rows and vacuum/Cr(6 nm)/Ir(30 nm)/Si
gives premirror reflectivity 0.454269, close to the saved reference. Adding the
correctly interpolated B4C top layer gives 0.460343. This supports investigating
RAY-UI's coating-numbering convention, but does not independently establish its
ordering, roughness treatment, or full per-ray physics.

The native Fresnel helper itself passed basic diagnostic checks using passive
synthetic indices: a zero-thickness film reduces to its substrate, one-layer
multilayer results match the single-layer function, and optically thick films
approach the front-interface result. These checks do not validate every optical
case, but the reproduced material/import errors already account for major
transmission deviations.

### Reproduce

Run from the RayPyNG repository root with clang++ supporting C++23:

```sh
python tests/manual_tests/rayx_comparison/diagnose_optics.py \
  --output /tmp/rayx-native-optics
```

The probe requires the populated local RayX source copy. It writes `original.csv`
and `nff-row-fix.csv`. Records identify NFF load success/counts, raw molecular
lookup, independently interpolated molecular indices, Si/Ir/Cr optical indices,
and s/p reflectivity. Reflectivity variants 0–3 use Ir/Cr, Cr/Ir, B4C/Ir/Cr, and
B4C/Cr/Ir in vacuum-to-substrate order. All stacks end in Si. Molecular reference
values used in the explicit stacks come directly from the three-column data.
The native lookup record retains the broken compound implementation in both
builds, so its defect remains visible while isolating the NFF change.
