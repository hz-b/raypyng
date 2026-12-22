# Independent CDR fixes and validation

The source, PGM and aperture baseline and its intermediate checkpoints remain
in [REPORT.md](REPORT.md). The follow-up used the isolated CPU Rayx wheel
`0.4.5.post6+cdrs7`, the current RayPyNG checkout, GraxPy 0.6.3 and Ray-UI
build 161.412. Both backends used the original ray count at each matched
point. This was focused regression validation. The 628-point paired campaign
and its 1% acceptance test remain open.

| Workstream | Change and measured result | Open finding |
| --- | --- | --- |
| SI6 crystals and KB mirrors | The native saved first-crystal axes point along the incident chief ray even though the recorded grazing angle is 81.34°. An isolated two-crystal pose reconstruction gives 568 weighted photons at CR2 versus 573 native surviving photons at 2 keV. | The probe gives 516 versus 351 at the detector. Ray-UI's horizontal KB accepts 60.2% of CR2 survivors with ideal KB reflectivity, while the probe geometrically accepts the full bundle. The SI6 monitor and downstream geometry remain an open case. |
| SI8 DCM | The prepared Rayx path reconstructs a symmetric Si pair when the authored RML shows a straight-through mount with the second crystal on the chief ray. It uses the native-calculated grazing angle, before translating the downstream train with the physical second crystal. The guarded correction restores detector throughput at both tested energies. | Rayx transmission is +0.82% at 2.0 keV and −1.91% at 2.4 keV relative to Ray-UI. The pointwise uncertainty does not establish 1% equivalence. |
| SI7 detector | The focus slit and image plane are coplanar. The sequential tracer accepts a detector intersection at zero distance within 1e-8 mm after an element hit, preserving rejection of genuinely upstream detectors. Both full-count points now have detector rays. | Transmission differs by −0.59% at 200 eV and −1.42% at 600 eV. Vertical RMS spot width differs by −3.67% and +2.80%, respectively. |
| SI4 grating facet | An exactly vertical falling facet is represented by GraxPy's sawtooth reset. The original 400 l/mm grating now converges and reaches the detector at 150 eV. | Detector transmission is 10.94% lower, outside the sampling interval around parity. |
| Absolute efficiency curves | RayPyNG applies a per-grating absolute override from that grating onward for both backends. Both prepared RMLs have native grating loss flags disabled at the override, no GraxPy solve for it, and identical recorded factors. Tests cover downstream scope and rejection outside the table range. | The Harmony-X 2400 l/mm transmission point estimate differs by +0.47%. Its sampling interval still crosses the 1% limit. HR-RIXS 6000 at 150 eV has too few detector rays to establish parity. |
| Standard VLS efficiency | RayPyNG uses the prepared reference line density for the GraxPy periodic efficiency model, while Rayx traces the original VLS groove law. The SI2 VLS1 100 eV solve reproduces 20.43%; both SI5 layouts converge at 300 eV. A same-seed direct trace reproduced the workflow's raw detector exports for all three points. | SI2 VLS1 was +10.48% with sparse native statistics. SI5 horizontal and vertical transmission are 11.45% and 14.57% lower. A nominal model alone has not established parity. |

## Reproduce the checks

Use the [suite instructions](README.md) with the candidate wheel installed in
a separate environment. For the matched samples run each command with
`--engine rayx` and `--engine ray-ui`, using the same output directory within
each pair. Defaults preserve the frozen inputs and one round.

| Case | Arguments to `reproduce.sh` |
| --- | --- |
| SI8 | `--match simulation_dcm111.py --index 0` and `--index 8` |
| SI7 | `--match simulation_STXM_B3_Rh.py --index 0` and `--index 16` |
| SI4 vertical facet | `--match simulation_HRRIXS_400.py --limit 1` |
| Absolute curves | `--match simulation_2400_micro.py --limit 1` and `--match simulation_HRRIXS_6000.py --limit 1` |
| VLS | `--match simulation_vls1_coherent.py --limit 1`, then `--match cdr_vls_refocus/simulation_performance.py --scan horizontal_flux --limit 1` and `--scan vertical_flux --limit 1` |
| SI6 fault isolation | `--match simulation_Si111_1st_hutch.py --limit 1 --stage ImagePlaneBundle --stage CR1 --stage CR2 --stage KB_hor --stage KB_ver --stage DetectorAtFocus`. The scratch crystal corrections and ideal-mirror comparisons are documented in the SI6 investigation under `output/si6-investigation/`. |

Run `compare.py OUTPUT` after both runs. The measured candidate data,
including pointwise intervals, geometry, raw exports, plots, correction
records, and logs, is under `output/independent-fixes/`.
