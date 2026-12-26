# Rayx handoff

## Active work — standalone CDR validation

The project .venv uses native preparation and the OpenMP wheel `0.4.5.post6+native2`. No Ray-UI fallback. SI5 needs a real energy edit in the development reference to refresh the premirror frame. SI2 needed automatic toroid radii and ellipsoid axes in Resolve.cpp. [26 sampled points](cdr_recheck.csv) passed the pose checks. [Five repeats](cdr_repeat.csv) still flag SI5 vertical flux OY width at 300 eV. QMAP excluded by request. See [sampling instructions](README.md).

- **Crystal frames and SI6 screen bundle.** `src/raypyng/crystal.py` reconstructs the symmetric pairs in SI6 and SI8. `src/raypyng/rayx_runner.py` samples the coincident bundle in a separate seeded prefix trace. Tests are in `tests/unit/test_rayx_crystal_geometry.py`. [Validation](output/full-replay/crystal-fixes/REPORT.md)
- **Energy bandwidth.** `src/raypyng/postprocessing.py` uses Rayx intensity weights for energy FWHM. Tests are in `tests/unit/test_postprocess_unit.py`.
- **SI6 KB acceptance.** The independent local `rayx-python` checkout contains the tangent-frame and plane-figure paraboloid fix in `extern/rayx/Intern/rayx-core/src/Element/Surface.cpp` and `src/Rml/DesignElementWriter.h` under the same core directory. The validated CPU wheel is `0.4.5.post6+cdrkb2`. Ideal horizontal KB acceptance at 2 keV was 61.60% in Rayx and 61.63% in Ray-UI. [Validation and build artifacts](output/full-replay/kb-investigation/REPORT.md)
- **Overlay.** `tests/manual_tests/parity/plot_cdr_replay.py` keeps Ray-UI solid and Rayx dashed. The latest PDF uses weighted Rayx bandwidth and the coated SI6 KB-fix reruns at 2.0 and 3.9 keV. [PDF](output/full-replay/cdr-figures/CDR-Rayx-vs-Ray-UI-overlay-SI6-KB-fix.pdf)

The native paraboloid fix is commit `d048f04` on local `develop` in the independent
`rayx-python` checkout. Generated validation products are under the parity
suite's ignored `output/` directory.
