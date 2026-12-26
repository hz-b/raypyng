# Check vertical collimation and focus in a PGM beamline

Run from the RayPyNG checkout with the native RayX extension that provides
`resolve_rml` and selective recording. The script reads your RML and writes
CSV measurements, settings and a plot to a separate directory. It leaves the
input unchanged. Use a fresh output directory for each study.

```bash
python tools/pgm_tune.py path/to/beamline.rml --out results/pgm \
    --energy 1000 --cff 2.25 --rays 50000 --verify 100000 --response
```

Omit `--energy` and `--cff` to use the file values. Adjust `--threads` for the
machine. The default search covers ±2% around each input, followed by a local
quadratic fit to the variance and a direct trace of the fitted point. A
minimum on the boundary calls for checking the geometry or changing
`--span` (e.g. 0.05 for ±5%). The result is a local minimum.

## Supported layout

Use an ungrouped sequential RML with a single source, one curved collimating
mirror before a plane grating, a curved focusing mirror after it, and an exit
slit whose opening height is vertical. The script uses object types and order.
Use exact object names with `--m1`, `--m3` and `--slit` when needed. For example,
`--m3 Refocus --slit ES` selects a focusing mirror and slit with different names.
Toroids, cylinders and spheres with principal axes aligned to the beam frame
are supported. Check the geometry separately for rotated, off-plane, grouped
or multi-stage designs. The method assumes a vertical dispersion plane,
a centered rectangular slit, and a source with a controllable energy spread.

## Read the results

1. **M1 collimation.** The script fixes the input mirror radii, sets zero
   source energy spread and varies the grazing angle in degrees. It projects
   each reflected ray onto two virtual planes at 10% and 90% of the distance
   to the next optic. The objective is the intensity-weighted RMS spread of
   per-ray vertical slopes. Equal beam widths alone can hide a waist between
   screens. See `m1.csv`.
2. **Exit focus.** With the fitted angle, the script scans the vertical
   focusing radius in millimetres. It opens the exit slit vertically to
   at least 100 mm in temporary copies, retaining the horizontal acceptance.
   It minimizes the weighted vertical RMS size and reports the center and
   fraction inside the original slit height. See `m3.csv`.
3. **Independent validation.** The search reuses a seed to compare like
   rays. A second seed checks the original settings, the angle change alone
   and both changes together in `validation.csv`. Repeat with other
   `--seed` values before interpreting a shallow minimum.
4. **Energy resolution.** With `--response`, the script restores the real
   slit, holds the resolved geometry fixed and scans monochromatic source
   energies over 33 offsets. It finds the two linearly interpolated
   half-maximum crossings around the peak and reports E/FWHM. This
   estimates the geometric response with RayX intensity weights. It assumes
   a locally flat grating efficiency and does not model absolute flux.

The angle scan lets the native resolver reposition downstream optics. A
change of angle can shift the beam and horizontal focus. Check mechanical
constraints and horizontal acceptance separately before adopting a setting.
A smaller spot alone does not establish a useful resolution gain.

## DELIXIRS 1200 example

At 1000 eV, cff 2.25 and a 10 µm slit, five runs used 50,000 rays for
fitting and 100,000 independent rays for validation per run. Seeds were
42, 142, 242, 342 and 442. Mean results were

| Quantity | Original | Tuned |
| --- | ---: | ---: |
| M1 grazing angle (°) | 0.40000 | 0.39843 |
| M3 radius (mm) | 349.063 | 349.018 |
| Vertical RMS divergence (µrad) | 0.78335 | 0.78171 |
| Vertical RMS spot (µm) | 10.6100 | 10.5985 |
| Slit transmission (%) | 36.235 | 36.301 |
| Response FWHM (meV) | 42.490 | 42.417 |
| Resolving power | 23,536 | 23,576 |

The fitted angle and radius had sample standard deviations of 0.00010°
and 0.025 mm. Changing M1 alone gave a 10.5986 µm spot. The extra benefit
from M3 varied in sign. Keep the nominal radius for this case.

Additional single runs with 30,000 fit and 60,000 validation rays gave
the following vertical RMS spot sizes. Each row was fitted separately.

| Energy (eV) | cff | Original (µm) | M1 only (µm) | Both (µm) |
| ---: | ---: | ---: | ---: | ---: |
| 200 | 2.25 | 22.178 | 22.173 | 22.174 |
| 2100 | 2.25 | 8.418 | 8.409 | 8.409 |
| 1000 | 5 | 6.366 | 6.382 | 6.383 |
| 1000 | 7 | 6.406 | 6.440 | 6.440 |

The minimum divergence setting can worsen the spot at higher cff.
These four checks did not measure the energy response. Keep the original
settings for general use unless a scan of the intended operating points
shows a consistent resolution benefit.
