# Double KB nanofocus · harmonyx_1200_nano.rml

Intermediate aperture **IntermediateFocus** · sample **DetectorAtFocus** · spectrum **IVU28-HL.csv**

The search used 200,000 rays per point and seed 42. The broadband and monochromatic checks used seeds 43 and 44.

**Review the design.** The candidate did not demonstrate both the required flux margin and a benefit.

Lowest estimated candidate flux 1.63e+10 photons/s at 3000 eV. Target 1e+10 photons/s. The lower estimate subtracts two Monte Carlo standard errors and excludes systematic uncertainty.

Minimum distance from the second KB mirror centre to the intermediate aperture along the beam is 1000 mm.

Minimum distance from the last KB mirror centre to the sample along the beam is 600 mm.

| Geometry | Input | Candidate |
|---|---:|---:|
| Second mirror to aperture (mm) | 1000 | 1554.31 |
| Full width (µm) | 1 | 1.15 |
| Full height (µm) | 1 | 0.9 |
| Last mirror centre to sample (mm) | 600 | 600 |

Nominal edge clearance 300 mm. The assumed minimum is 100 mm.
The second pair keeps its 620 mm centre spacing. The path from the second mirror to the sample stays at 15720 mm.
Sample displacement in world coordinates (X, Y, Z) is (+0.000, -0.000, +0.000) mm.

The upstream optics, mirror rolls, lengths and grazing angles stay fixed. New conjugates require different mirror figures. Moving the original mirrors alone does not produce this focus.

## Joint aperture search

Scored 9,578 of 22,230 position, arm and opening combinations. The others lacked sufficient rays or flux margin. The same opening must clear the flux threshold at all 7 energies, with 12% search headroom after subtracting two standard errors.

![Position and opening search](aperture.png)

## Intermediate vertical focus

The first vertical KB, **KB_ver**, is refitted at each position to put the monochromatic waist on the aperture. The fitted geometry stays fixed across energies.

Of 13 position and spacing trials, 13 had an opening with the required search margin. The largest absolute candidate waist offset on the validation scan was 0.0389 mm.

[Position scan](positions.csv) · [Energy-dependent waist and resolution](energy.csv)

| Mirror | Axis | Input design q (mm) | Candidate design q (mm) |
|---|---|---:|---:|
| KB_ver | vertical | 1305.0000 | 1859.4118 |
| KB_hor | horizontal | 1000.0000 | 1554.3060 |
| KB2_hor | horizontal | 1220.0000 | 1220.0000 |
| KB2_ver | vertical | 600.0000 | 600.0000 |

![Focus and mirror NA limits](focus.png)

| eV | Input H × V (nm) | Candidate H × V (nm) | Candidate mono H × V (nm) | NA limits H × V (nm) | Candidate photons/s | Lower estimate | Input E/ΔE | Candidate E/ΔE |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 500 | 668.3 × 292.1 | 667.9 × 291.7 | 667.5 × 289.0 | 616.3 × 264.0 | 4.23e+10 | 3.77e+10 | 11,983 | 12,048 |
| 580 | 588.9 × 259.5 | 592.9 × 257.6 | 593.0 × 257.0 | 531.3 × 227.6 | 1.7e+10 | 1.54e+10 | 11,040 | 11,901 |
| 1000 | 404.0 × 178.6 | 411.9 × 178.5 | 413.2 × 177.2 | 308.2 × 132.0 | 1.2e+11 | 1.12e+11 | 8,497 | 8,922 |
| 1500 | 341.2 × 153.3 | 343.0 × 151.1 | 352.3 × 148.9 | 205.4 × 88.0 | 9.93e+10 | 9.44e+10 | 6,976 | 7,614 |
| 2000 | 313.1 × 142.4 | 322.4 × 146.0 | 328.8 × 139.1 | 154.1 × 66.0 | 1.94e+10 | 1.85e+10 | 6,340 | 6,446 |
| 2500 | 299.0 × 135.3 | 298.2 × 143.9 | 317.0 × 133.8 | 123.3 × 52.8 | 2.07e+10 | 1.99e+10 | 5,778 | 5,577 |
| 3000 | 287.9 × 127.1 | 299.5 × 127.6 | 318.8 × 121.7 | 102.7 × 44.0 | 1.63e+10 | 1.57e+10 | 5,271 | 5,250 |

## Interpretation

Resolving power is the nominal photon energy divided by the intensity-weighted spectral FWHM transmitted to the sample. The CSV includes the bandwidth and centroid offset in eV. The archived spectra contain individual energy offsets and intensity weights.

Validation used 1,000,000 launched rays per energy and layout in a 0.1% white band. Flux uses the strongest tabulated harmonic at each energy, GraxPy efficiency, mirror weights and accepted paths. The mono check uses zero source bandwidth.
The search reimages the first pair onto each aperture location and changes the second pair conjugates to match. It tests centred rectangular openings by matching intermediate and final ray IDs, then retraces the selected physical aperture. The objective is the geometric mean of both FWHMs across all energies.

For each axis the NA is the sine of half the angle between the two edge rays of the final elliptical mirror, using its grazing angle and conjugates. The independent angular span of accepted rays is in energy.csv.
The ideal uniformly filled KB line-spread FWHM is 0.443 λ / NA ([NanoMAX, Eq. 1](https://journals.iucr.org/s/issues/2021/06/00/ye5008/)). Each estimated width is the central peak FWHM after convolution of the intensity-weighted geometric profile with a one-dimensional sinc² response.
This approximation omits coherent propagation through the intermediate aperture, phase errors and nonuniform pupil illumination. Geometric RMS and centroids are recorded separately.

[Energy results](energy.csv) · [Aperture grid](grid.csv) · [Source and grating](calibration.csv) · [Simulations and spectra](traces.zip) · [Settings](settings.json)
