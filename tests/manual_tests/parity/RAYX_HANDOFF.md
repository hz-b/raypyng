# Rayx handoff

- **Crystal frames and SI6 screen bundle.** `src/raypyng/crystal.py` reconstructs the symmetric pairs in SI6 and SI8. `src/raypyng/rayx_runner.py` samples the coincident bundle in a separate seeded prefix trace. Tests are in `tests/unit/test_rayx_crystal_geometry.py`. [Validation](output/full-replay/crystal-fixes/REPORT.md)
- **Energy bandwidth.** `src/raypyng/postprocessing.py` uses Rayx intensity weights for energy FWHM. Tests are in `tests/unit/test_postprocess_unit.py`.
- **SI6 KB acceptance.** The independent local `rayx-python` checkout contains the tangent-frame and plane-figure paraboloid fix in `extern/rayx/Intern/rayx-core/src/Element/Surface.cpp` and `src/Rml/DesignElementWriter.h` under the same core directory. The validated CPU wheel is `0.4.5.post6+cdrkb2`. Ideal horizontal KB acceptance at 2 keV was 61.60% in Rayx and 61.63% in Ray-UI. [Validation and build artifacts](output/full-replay/kb-investigation/REPORT.md)
- **Overlay.** `tests/manual_tests/parity/plot_cdr_replay.py` keeps Ray-UI solid and Rayx dashed. The latest PDF uses weighted Rayx bandwidth and the coated SI6 KB-fix reruns at 2.0 and 3.9 keV. [PDF](output/full-replay/cdr-figures/CDR-Rayx-vs-Ray-UI-overlay-SI6-KB-fix.pdf)

The changes are in the local working trees. The main checkout is on `develop`
and contains concurrent work. The native Rayx fix lives in a separate Git
repository and needs its own integration. Generated validation products are
under the parity suite's ignored `output/` directory.
