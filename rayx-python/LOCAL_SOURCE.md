# Independent macOS CPU source snapshot

Copied from `rayx-macos-cpu/rayx-python`.
Wrapper HEAD was bd77c0843c35e836f5aabddf9f7525dfbcc80e42.
Engine HEAD was 7965b98c7fa5fe36d99159cd02aa94a5c6e55a8f.
The snapshot includes uncommitted changes from both repositories, including CPU
compilation, package data discovery, bootstrap, and installed-package checks.
Dependencies are vendored as ordinary tracked files. This repository has no Git
remotes. Historical .gitmodules files describe upstream provenance only.

## Local optical-transmission corrections

The working copy now includes corrected atomic and molecular optical-table
loading, bounded lookup, coating order/top-layer/material import, interface
roughness, populated-layer material caching, and dipole critical energy,
rejection sampling, equal photon intensity, and energy-spread units. Grating
geometry transports the transverse field with unit efficiency. Grating groove
efficiency is not computed. The parity comparison explicitly disables grating
losses in both engines. Regression tests are in tests/test_transmission.py.
The validation report is in the parent project's
`tests/manual_tests/rayx_comparison/PARITY_AFTER_FIXES.md`.

The SI6 KB follow-up resolves paraboloid quadrics in the RML tangent frame
and respects the fixture's figure rotation mode. The local comparison uses
the `0.4.5.post6+cdrkb2` CPU candidate. Its KB aperture and detector
results are under the parent parity suite's
`output/full-replay/kb-investigation/` directory.
