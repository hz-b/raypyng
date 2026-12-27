# PGM study · delixirs_1200

1000 eV · cff 2.25 · 10 µm exit slit · zero source bandwidth

Native RayX used 50,000 rays per fit and 100,000 per validation with independent seeds 42 and 43.

## Collimation and exit slit

| Setting | M1 grazing angle (°) | M3 radius (mm) | Divergence (µrad RMS) | Vertical RMS (µm) | E/ΔE |
|---|---:|---:|---:|---:|---:|
| nominal | 0.400000 | 349.06301 | 0.78443 | 10.62819 | 23,450 |
| angle_only | 0.398569 | 349.06301 | 0.78287 | 10.61583 | — |
| tuned | 0.398569 | 349.01454 | 0.78287 | 10.61612 | 23,509 |

M1 uses two virtual screens. M3 uses radius to minimize the vertical spot at ExitSlit with the slit opened vertically.

With the original aperture and fixed optics the geometric resolving power changed by +0.25%. The model assumes locally flat grating efficiency.
Keep the input PGM settings. This run did not show both a smaller spot and more than 1% resolution gain.
The radius adjustment alone added less than 0.1% spot reduction.

![PGM scans](tuning.png)

[PGM validation](validation.csv) · [M1](m1.csv) · [M3](m3.csv)


## Simulation files

[Resolved RML files and trace index](traces.zip) · [Settings](settings.json)

Each trace ends at its measurement plane. For energy offsets use the resolved geometry directly without recomputing the grating angles.
