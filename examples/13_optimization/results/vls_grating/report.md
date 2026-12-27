# VLS focus · refocused_vertical

1000 eV · zero bandwidth · vertical dispersion · 30 µm slit

Native RayX traced 50,000 rays per scan point and 100,000 per independent validation. The vertical opening at ExitSlit was widened for the spot measurement.

Grating **PG** · slit **ExitSlit** · seeds 42 and 43

## Exit slit validation

| Trial | cff | vlsParameter1 | RMS (µm) | Inside slit |
|---|---:|---:|---:|---:|
| input | 1.60000000 | 0.000149837419 | 5.87819 | 98.907% |
| cff | 1.60024143 | 0.000149837419 | 5.87739 | 98.906% |
| design | 1.60000000 | 0.0001498652461 | 5.87793 | 98.902% |

**Use cff 1.6 with the original grating.**
The two fits are alternatives. Changing vlsParameter1 requires a different grating design. Higher coefficients are fixed.
Keep the original VLS coefficient.
A change needs at least 0.1% RMS improvement and less than 1% relative loss of signal or slit fraction. This monochromatic study measures focus only.

![VLS focus scans](vls.png)

[Operating scan](cff.csv) · [Design scan](vlsParameter1.csv) · [Validation](validation.csv)


## Simulation files

[Resolved RML files and trace index](traces.zip) · [Settings](settings.json)

Each trace ends at its measurement plane. For energy offsets use the resolved geometry directly without recomputing the grating angles.
