Double KB nanofocus study
=========================

See :doc:`the runnable example and its results </examples/optimization>`.

.. literalinclude:: ../../examples/13_optimization/double_kb.py
   :language: python

Use a new output directory, native RayX with selective recording, and GraxPy.
The input must have two existing pairs of cylindrical ellipsoids with automatic
axes. A coincident ImagePlane and positive rectangular Aperture separate the
pairs. The last optic is followed by the sample ImagePlane. This is a design
study. Each position requires matched mirror figures. The total optical path
stays fixed but the folded beam can shift the sample in world coordinates.

The sample must be at least **600 mm** from the centre of the last KB
mirror along the beam. Set ``min_sample_distance`` in mm to change this
limit. The search tests the shortest permitted distance and the original
distance if feasible. The first pair stays in place. If no geometry fits
the fixed path length, the method raises a ValueError.

The default minimum distance from the centre of the second mirror in the
first KB pair to the intermediate aperture is **1000 mm** along the beam.
Set ``min_aperture_distance`` in millimetres to override it. The separate
mirror-edge clearance still applies. For example, to require 1.5 m and 750 mm respectively, use

.. code-block:: python

    sim.tune_double_kb(
        "results/kb", source_flux=spectrum,
        min_aperture_distance=1500, min_sample_distance=750,
    )

With ``aperture_distances=None``, the position
search spans the space between the inner mirror edges, reserving
``min_clearance`` on each side. It samples nine logarithmically spaced
locations, includes the original position when accessible, then refines
around the best feasible position for each final arm. Pass an explicit
list of distances from the second mirror to restrict the search. Explicit
positions below the minimum raise a value error. The input layout is
retained as the baseline even when it falls below a custom minimum.

The first pair is refigured for each candidate. The first vertical KB
is identified by orientation. Before clipping, the monochromatic rays
are projected to the position of minimum vertical variance using
``-cov(y, slope) / var(slope)``. The design exit arm is corrected by the
measured longitudinal error and retraced at the reference energy.
Validation checks the fixed design at each requested energy with a
separate seed. Positive offsets indicate a waist downstream of the
aperture. Resolving power is measured separately using the transmitted
spectrum. It is reported alongside the spot and flux.

The position, width and height are optimized together. Widths and heights
are full openings in µm. At each position the default grid combines
0.40–2.50 µm widths and 0.25–2.00 µm heights in 0.05 µm increments,
plus 4 and 8 µm on both axes. Pass ``aperture_widths`` and
``aperture_heights`` to customize these axes, or ``openings`` for a shared grid.

The largest opening is traced at every requested energy. Matching ray IDs
between the aperture and sample lets the search test every smaller rectangle.
One fixed opening must meet the photon flux target at every energy with
12% headroom after subtracting two Monte Carlo standard errors. Among
feasible combinations, the optimizer minimizes the geometric mean of both
FWHMs across all requested energies. If none pass, it stops with the search
tables for review. The heat map in ``aperture.png`` shows the selected plane.

Independent validation traces the physical opening at every requested energy.
The source table has Energy1[eV], Photons1, Energy3[eV], Photons3, etc.
Photons are per second per 0.1% bandwidth. The strongest available harmonic
is used. The input source size and divergence are retained. The white-band
trace provides flux, sample focus and E/ΔE from the intensity-weighted energy
FWHM. A separate zero-spread trace measures monochromatic focus.
The reported focus is a geometric profile convolved with the ideal KB sinc²
response. This is an estimate, especially when the pupil is underfilled.
By default there is no energy-dependent reopening. A failed validation
is flagged for review. Passing ``recovery_openings`` explicitly requests
additional diagnostics which do not count toward the fixed-opening result.
Runs with too few detected rays stop instead of reporting a spurious width.

Inspect report.md, focus.png, calibration.csv, grid.csv, energy.csv and the
resolved RMLs under simulations/. The spectra directory holds energy offsets
in eV and weights. The position scan is saved in positions.csv and positions.png.
