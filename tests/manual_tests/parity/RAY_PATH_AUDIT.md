# Ray identity, outgoing exports and loss accounting

A Rayx `RawRaysOutgoing` CSV contains paths that emitted at the source or
successfully left the named element. It omits geometric misses and recorded
terminal events. RayPyNG exports `<element>_RN` as the Rayx path ID,
`<element>_PathEventID` as the recorded sequence number, and
`<element>_EventType` as the native event code. Join `_RN` across elements
from the same run to follow a path. Row order is not a ray identity.
Ray-UI `_RN` serves the same purpose within one native trace. Path IDs from
different engines, runs, seeds or rounds are independent.

For an image-plane bundle coincident with the following crystal, RayPyNG
replays the upstream prefix with the main trace's seed when the bundle is
exported. The physical trace proceeds directly from the upstream optics to
the crystal. Join the diagnostic bundle and physical trace by ray ID. The
event sequence numbers in the two traces describe their separate paths.

Three observables matter at each stage.

- **Recorded intersection or interaction.** A Rayx element can record a
  terminal event, such as a slit absorbing a ray. That event is in the event
  history and out of the outgoing CSV.
- **Outgoing path.** A path can leave an element with very little weight.
  Its next element may have no event at all. In sequential tracing with full
  recording, this means there was no accepted collision at that next element.
  That includes misses outside a finite surface cutout. An outgoing-only
  Ray-UI export can show that a path disappeared between exports, but cannot
  establish why.
- **Intensity.** Rayx `_W` is squared electric-field magnitude normalized to
  the incident source scale. RayPyNG's legacy `NumberRaysSurvived` sums
  `_W` in Rayx. In the native exports used here it counts surviving rows.
  The automatic GraxPy or absolute curve correction is applied downstream in
  the analyzed transmission and flux. It does not remove rows or modify
  raw weights in the CSV. RayPyNG uses those weights to calculate the
  FWHM energy bandwidth. The spatial centroid, focus width, and divergence
  calculations still use outgoing ray rows.

## Measured examples

In the 2 keV SI6 audit, Rayx carried 34,076 paths through the bundle. CR1
recorded two outgoing paths and no event for the other 34,074, and CR2 received
no successful collision. Ray-UI's independent trace had 33,597 outgoing paths
at the bundle, 2,223 at CR1, 579 at CR2 and 344 at focus. Every native downstream
ID was present in the previous export. This places the divergence in the
trace at CR1, before the export filter.

In the SI6 reconstructed-pose diagnostic, all 34,168 paths leaving M1
continued through CR1, CR2 and the detector. Their respective outgoing weights
were 2,169.14, 567.78 and 516.01. The absolute number of geometrically
propagated paths and their equivalent flux thus differ by orders of magnitude.

In SI7, the slit rejects paths by recording terminal absorption events. At
200 eV, replaying the same prepared RML and seed in both Rayx versions
produced the same 47,837 focus-slit path IDs. The old tracer recorded zero
detector hits. After the coplanar-plane fix, the detector recorded all 47,837
paths with the same ray numbers and one additional event each.
The audit output retains the per-stage accounting and actual outgoing CSVs
for that join.

## Reproduce

Use the candidate Rayx package and a prepared RML saved for the selected point.
Pass the original Rayx worker seed to reproduce the exact stochastic sample.

```bash
suite=tests/manual_tests/parity
.venv/bin/python "$suite/audit_rays.py" "$prepared_rml" \
    --seed "$worker_seed" --output "$suite/output/ray-path-audit/my-point" \
    --export Focus --export DetectorAtFocus
```

Add `--rayui-round PATH` for a native round directory containing matching
`0_ELEMENT-RawRaysOutgoing.csv` files. The audit checks path continuity
separately for each backend. It records stage counts and sample event paths
under the selected output directory. The old CSVs cannot recover discarded
Rayx path IDs; replay the same prepared RML and seed to write the new columns.
