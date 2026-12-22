# Rayx validation status

The current RayPyNG integration is intended for exploratory use. Use Ray-UI
to verify results that depend on absolute throughput, resolving power, or the
final focus.

## Crystal geometry follow-up

RayPyNG reconstructs supported symmetric silicon crystal pairs using the
authored mount and the prepared grazing angle. This also repairs a partially
rotated crystal frame at the SI8 3.85 keV point. The SI6 mount uses the bundle
frame as its incoming reference. A bundle coincident with CR1 is exported
from a separate diagnostic trace of the upstream optics with the same seed.
It therefore samples the original plane independently of which side of that
plane the tilted crystal intersects a ray.

The crystal-only candidate still overaccepted rays at the horizontal KB
mirror. All four tested SI6 configurations recovered signal through CR2. Their
transmission point estimates at CR2 are 0.26% to 6.04% higher in Rayx.
The intervals are wider than the 1% target. The three tested SI8 points at
3.50, 3.85 and 4.25 keV have detector transmission point estimates within
1%, with wider sampling intervals. At 3.85 keV the detector transmission
is 5.162% in Rayx and 5.155% in Ray-UI.

## Horizontal KB follow-up

The local Rayx CPU build `0.4.5.post6+cdrkb2` expresses paraboloids in
the tangent frame used by the finite aperture and respects the plane
figure's zero sagittal curvature. At 2 keV with ideal coatings, horizontal
KB acceptance was 61.60% in Rayx and 61.63% in Ray-UI. A one-million-ray
run with the original coatings gave 0.13513% versus 0.13360% detector
transmission. The point estimate differs by 1.15% and the sampling
interval remains too wide to classify agreement at 1%.

## Original frozen replay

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
