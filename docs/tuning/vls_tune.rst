Monochromatic VLS focusing
==========================

See :doc:`the runnable example and its results </examples/optimization>`.

.. code-block:: python

    from raypyng import Simulate

    sim = Simulate("coherence_vertical.rml", engine="rayx")
    report = sim.tune_vls("results/vertical", energy=1000, rays=50000, verify=100000)
    print(report)

Alternatively use ``raypyng.tune_vls(rml, out)`` with a path or RMLFile.
Use an empty output directory and a native RayX build with geometry
resolution and selective recording. The input stays unchanged.

The routine sets zero energy spread for every trace and verifies the recorded
energies. It infers the dispersion axis from the plane grating roll, opens
the corresponding slit dimension for the fit and minimizes intensity-weighted
RMS size there. Two independent scans compare changing cff on the installed
grating and changing vlsParameter1 at fixed cff for design studies. Do not
apply both settings together. Higher coefficients stay fixed. The default
initial fractional half-width is ``span=0.02``. A boundary minimum triggers
a wider search up to 8%. Change ``seed`` for repeated checks.

The sample scan restores the real slit and keeps the original grating.
It uses the selected cff and checks up to two final curved mirrors. For
a triaxial ellipsoid, the design exit arm controls tangential focus and
shortHalfAxisC controls sagittal curvature. The two interact, so the study
also tests the fitted pair together. Compare both RMS widths and centroids
in focus-validation.csv. These are mirror design scans at a fixed detector.
Use ``final_focus=False`` for the grating alone.

Use ungrouped RAY Standard direct-coefficient plane VLS files with a
cardinal grating roll, unrotated slit and cff-driven geometry. Select
ambiguous elements by name with ``grating``, ``slit`` and ``sample``. Post-slit
image bundles are evaluated at currentPositionValue. The last image plane
is selected by default. This is a geometric spot study at one energy.
The output report.md links to plots, CSV measurements and resolved RMLs.
