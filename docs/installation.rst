Installation
*************
raypyng runs the simulations on **Linux**, **macOS**, and **Windows**.

.. warning::

   On **Windows**, multiprocessing uses Python's :code:`spawn` start method.
   Put the code that calls :code:`sim.run(...)` inside
   :code:`if __name__ == '__main__':` so worker processes do not re-run the
   whole script when they import it.

The installation has two parts that are common to every supported platform:

#. Install **RAY-UI**, the ray-tracing engine that raypyng drives.
#. Install the **raypyng** Python package.

On Linux there is one extra step: installing **xvfb** so that RAY-UI can run
headless. On macOS and Windows xvfb is **not** needed.

Pick the section for your operating system below.


Install RAY-UI
==============
Download the RAY-UI installer from `this link
<https://www.helmholtz-berlin.de/forschung/oe/wi/optik-strahlrohre/arbeitsgebiete/ray_en.html>`_
and run it. The installer is available for Linux, macOS, and Windows.

On macOS the installer creates a ``Ray-UI.app`` bundle inside the chosen
installation folder (for example ``~/Applications/RAY-UI/Ray-UI.app``). raypyng
detects this layout automatically.


Install raypyng (Python package)
================================
You will need Python 3.10 or newer. From a shell ("Terminal" on macOS), check
your current Python version:

.. code-block:: bash

  python3 --version

If that version is older than 3.10, update it before continuing.

We strongly recommend installing raypyng into a **virtual environment** so that
this installation does not interfere with any existing Python software. Setting
up and activating a virtual environment is outside the scope of this guide;
please refer to your preferred tool's documentation.

Once your environment is ready, install raypyng:

.. code-block:: bash

   python3 -m pip install --upgrade raypyng

For local development in this repository, you can also use the provided
bootstrap scripts to create a repo-local virtual environment:

- Linux/macOS: :code:`./tools/bootstrap.sh`
- Windows PowerShell: :code:`.\tools\bootstrap_windows.ps1`

On Windows, activate it with:

.. code-block:: powershell

   .\.venv\Scripts\Activate.ps1


Linux installation
===================
On Linux, RAY-UI needs a virtual X11 framebuffer to run without a visible
graphical display. This is provided by **xvfb**.

Install xvfb:

.. code-block:: bash

  sudo apt install xvfb

.. note::

  The ``xvfb-run`` script is part of the xvfb distribution and runs an
  application on a new virtual X11 server. raypyng uses it automatically to
  launch RAY-UI headlessly.

After installing RAY-UI, xvfb, and raypyng (see the sections above), you are
ready to run simulations.


macOS installation
===================
On macOS you only need to install **RAY-UI** and the **raypyng** Python package
(see the sections above). You do **not** need to install xvfb — raypyng skips it
automatically on macOS, and trying to install it is unnecessary.

.. note::

  While simulations are running on macOS, the system may sporadically show a
  dialog saying that **"Ray-UI is not responding" / "Ray-UI quit unexpectedly"**.
  This is harmless: it is just macOS noticing that the headless RAY-UI instances
  are being started and stopped rapidly. The simulations are not affected and
  complete normally — you can safely **ignore and dismiss these dialogs**.


Windows installation
====================
On Windows you only need to install **RAY-UI** and the **raypyng** Python
package. For local development in this repository, the easiest setup path is:

.. code-block:: powershell

   .\tools\bootstrap_windows.ps1
   .\.venv\Scripts\Activate.ps1

When running simulations with :code:`multiprocessing > 1`, wrap your script
entrypoint in :code:`if __name__ == '__main__':` so spawned workers do not
re-import and re-run the simulation setup.


Optional: rayx engine (experimental)
=====================================

.. warning::

   **The rayx integration is work in progress and not yet complete.**
   Results may differ from RAY-UI, particularly for beamlines containing
   diffraction gratings.  Use it for exploratory purposes only and always
   cross-check against a RAY-UI simulation.
   The paired CDR replay with a local Rayx candidate did not establish
   agreement within the 1% target.

raypyng can optionally use `rayx <https://github.com/hz-b/rayx>`_, a CPU or GPU
ray-tracing engine, as an alternative simulation backend.  The rayx engine and
the grating-efficiency library `graxpy <https://pypi.org/project/graxpy/>`_ are
both installed with:

.. code-block:: bash

   pip install "raypyng[rayx]"

For native geometry, install the matching local RAYX build after the extras.
Run the check below with the same interpreter and ``PYTHONPATH`` as the launcher.
Local builds with the same base version can expose different APIs and material
priorities. For native preparation RayPyNG checks for a callable resolver
before setting up a scan or generating RML files. An incompatible build
raises an error with the loaded module path. Check for older build directories
ahead of the virtual environment on ``PYTHONPATH``.

.. code-block:: bash

   python -c 'import rayx; print(rayx.get_info()); assert callable(getattr(rayx, "resolve_rml", None))'

Switch the engine by passing
``engine="rayx"`` to :class:`~raypyng.Simulate`:

.. code-block:: python

   sim = Simulate('beamline.rml', hide=True, engine='rayx')

RayPyNG uses the CPU backend. Check the installed extension and available devices
with ``python -c 'import rayx; print(rayx.get_info()["cpp_module"], rayx.list_devices())'``.
For a parallel macOS build, install Homebrew's ``libomp`` and follow the CPU build
instructions in the local ``rayx-python/README.md``. Keep libomp installed at runtime.

.. code-block:: python

   sim.run(multiprocessing="optimized")              # automatic CPU budget
   sim.run(multiprocessing=2, rayx_threads=4)        # needs at least eight CPUs
   sim.run(multiprocessing=1, rayx_threads=1)        # one thread

With ``CpuParallel``, each worker gets the available CPU count divided by the
maximum number of concurrent workers, rounded down. The thread count stays
fixed while the optimized scheduler adjusts the number of active points.
An explicit ``rayx_threads`` reduces the automatic worker limit if needed.
Explicit worker and thread counts that together exceed CPU capacity raise
``ValueError``. With ``CpuSerial``, each worker traces on one thread and an
explicit request for more threads raises ``ValueError``.

After a threaded trace, RayPyNG starts fresh worker interpreters. This adds
startup time for small scans. A single-thread worker can use the existing
macOS pool when the parent is idle and has never traced. RAYX simulations never launch Ray-UI.
The default ``rayx_prepare="native"`` requires a RAYX extension with ``resolve_rml``.
Use ``rayx_prepare="direct"`` only for already resolved geometry.

For Rayx runs, Raypyng automatically detects gratings in the prepared RML.
It uses GraxPy's Nevière solver for plane blazed and laminar gratings with a
bare substrate or one coating. For standard RAY VLS gratings the efficiency
model averages the selected order over 11 GraxPy VLS quadrature positions,
assuming uniform parallel illumination across the full grating length. It uses
the six prepared RAY Standard coefficients and the nominal incidence angle.
The actual beam footprint can differ from this uniform aperture. This feature requires Python
3.12 or 3.13. VLS efficiency requires GraxPy 0.6.4rc2 or later.

Raypyng computes the nominal efficiency for p polarization at each point's
source energy and grating incidence angle. It checks convergence of the
Fourier orders and profile resolution, then applies the efficiency to analyzed
flux and transmission at and after the grating. Raw Rayx exports retain their
original weights. The efficiency CSV and Python reproduction snippet record the
settings used. Ray-UI continues to use its own grating efficiency calculation.

Pass an absolute efficiency table as
``grating_efficiency_overrides={"PG": table}`` for either backend. The table
must contain unique positive ``Energy[eV]`` values and ``Efficiency`` values
between zero and one. Raypyng interpolates within the covered energy range,
applies that factor from the named grating onward, and records the factor in a
point CSV. The override replaces the native or automatic grating loss.
Existing supplemental ``sim.efficiency`` curves still multiply the result.

Use ``graxpy_efficiency=False`` to disable automatic Rayx grating losses. In automatic mode an
unsupported grating, missing model input, or failed convergence stops the point
with an error. For manual numerical control, set ``graxpy_fourier_orders``,
``graxpy_x_resolution_nm``, or ``graxpy_z_resolution_nm`` on
:class:`~raypyng.Simulate`. Settings left at ``None`` are selected by convergence.

Caching GraxPy efficiencies
~~~~~~~~~~~~~~~~~~~~~~~~~~~

RayPyNG shares computed grating efficiencies across RayX workers, scans and
projects for the current user. This is enabled by default. A change to the
optical inputs, solver settings, GraxPy version or packaged material data
triggers a new calculation. The cache stores only solver results. Ray tracing
and detector analysis still run for each scheduled point.

To rerun an existing scan with fresh efficiency calculations, use::

    sim = Simulate("beamline.rml", engine="rayx", graxpy_cache=False)
    # Configure parameters and exports as usual.
    sim.run(force=True)

``force=True`` alone reruns the scan and allows reuse of efficiencies.
``graxpy_cache=False`` skips all result cache reads and writes and leaves
saved entries intact. It keeps grating losses enabled.

The cache lives in the user's cache directory under ``raypyng/graxpy`` on
macOS and Linux and ``raypyng/Cache/graxpy`` under local application data
on Windows. If storage is unavailable or an entry is damaged, RayPyNG
recomputes the efficiency. Remove the directory while no scans are running
to reclaim space.
