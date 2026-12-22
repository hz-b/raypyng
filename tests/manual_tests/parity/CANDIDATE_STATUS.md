# Rayx validation status

The current RayPyNG integration is retained on `develop` for exploratory use.
Rayx parity work is paused. Use Ray-UI to verify results that depend on
absolute throughput, resolving power, or the final focus.

The frozen CDR replay used Ray-UI 161.412, a local Rayx CPU build
`0.4.5.post6+cdrs7`, and GraxPy 0.6.3. Both backends completed 622 of
628 points. The run did not establish detector transmission agreement
within 1% at any point. At 39 points, the approximate pointwise confidence
interval placed the transmission difference beyond 1%.

- The SI7 coplanar-plane test verified that the same 47,837 ray paths reached
  Focus and the detector. Rayx exports retain the ray path ID, event ID, and
  event type.
- SI6 still loses detector signal at the first crystal. Rayx gave zero
  detector signal in 79 of 80 paired points and negligible signal in the last.
- At high energies, the Harmony-X SX700 preparation needs to reproduce M2's
  finite longitudinal aperture. A separate aperture-shift test reproduced
  the clipping.
- The SI8 Si(111) scan exposed a partially rotated CR1 frame at 3.85 keV.
  Reconstructing the crystal pair restored signal in a separate diagnostic.
  Automatic recovery of this case remains open.
- Two QMAP points lack a positive-grazing solution at 100 eV. Four HR-RIXS
  points exceed their supplied grating-efficiency table.

The RayPyNG repository includes its integration code and regression harness.
The native Rayx candidate used for the replay belongs to a separate local
checkout. Its engine changes are outside this repository, so the results
above describe that tested build. See the [suite instructions](README.md)
and [ray-path audit](RAY_PATH_AUDIT.md).
