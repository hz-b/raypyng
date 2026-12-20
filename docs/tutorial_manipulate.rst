Manipulate an RML File
**********************

Using the :code:`RMLFile` class it is possible to inspect and manipulate a
beamline file produced by RAY-UI.

.. code-block:: python

    from raypyng.rml import RMLFile

    rml = RMLFile('rml/dipole_beamline.rml')
    print(rml)

Output:

.. code-block:: text

    RMLFile('rml/dipole_beamline.rml', template='rml/dipole_beamline.rml')

The filename can be accessed with the :code:`filename` attribute:

.. code-block:: python

    print(rml.filename)

Output:

.. code-block:: text

    rml/dipole_beamline.rml

and the beamline is available under:

.. code-block:: python

    beamline = rml.beamline
    print(beamline)

Output:

.. code-block:: text

    XmlElement(name = beamline, attributes = {}, cdata = )

It is possible to list all the elements present in the beamline using the
:code:`objects()` method:

.. code-block:: python

    for i, oe in enumerate(beamline.objects()):
        print('OE ', i, ':', oe.resolvable_name())

In a similar way one can print all the available parameters of a certain
element:

.. code-block:: python

    for param in beamline.Dipole.parameters():
        print('Dipole param: ', param.id)

Any parameter can be read and modified through its :code:`cdata` attribute:

.. code-block:: python

    print(beamline.Dipole.photonEnergy.cdata)
    beamline.Dipole.photonEnergy.cdata = str(2000)
    print(beamline.Dipole.photonEnergy.cdata)

Once you are done with the modifications, you can save the RML file using the
:code:`write()` method:

.. code-block:: python

    rml.write('rml/new_dipole_beamline.rml')

RML 2.0.0 beamlines and groups
=================================

Run the following examples from the repository root. The same reader accepts
RML 1.x and draft 2.0 files. Writing preserves the input version.

.. code-block:: python

    from pathlib import Path
    from raypyng import RMLFile

    fixtures = Path("tests/data/rml/rml200")
    doc = RMLFile(fixtures / "sx700-canonical.rml")
    assert doc.version == "2.0.0"
    bl = doc.beamline
    assert bl.PGM.PlaneGrating is bl.PlaneGrating
    bl.Dipole.photonEnergy.cdata = "120"
    bl.PGM.PlaneGrating.lineDensity.cdata = "1100"
    doc.set_number_rays(20000)
    assert bl.Dipole.numberRays is doc.number_rays()
    doc.write("sx700-edited.rml")

Use ``bl.objects()`` for trace order through nested groups and
``bl.PGM.members()`` for direct members. Each owner's ``parameters()``
includes direct parameters and those in ``placement``,
``opticalSourceProperties`` and ``opticalSurfaceProperties``.
Looking up an ID shared across chapters raises
``AmbiguousParameterError``. RAY-UI recalculates derived ``world*`` values.

Tracing
-------

``number_rays()`` returns the central parameter, falling back to the first
available source-local count in older files. It returns ``None`` if absent.
``set_number_rays(count)`` requires an existing parameter and a Python integer
from 0 through 2147483647. In RML 2.0.0 a beamline requires one tracing block
with ``numberRays`` followed optionally by ``sourceRef``. After direct
``cdata`` edits, call ``doc.validate_tracing()`` to check the block.
Reading and serialization also run this check. Invalid tracing raises
``ValueError`` before ``write()`` opens the destination.

Typed models and standalone components
--------------------------------------

Use paths relative to the model for nested parameters. A missing parameter
raises ``KeyError``. If several surfaces match, ``parameter()`` raises
``AmbiguousParameterError``. Select the surface by ID first.

.. code-block:: python

    source = RMLFile(fixtures / "source-dipole.rml")
    print(source.tracing.sourceRef.cdata)
    emission = source.sources()[0].sourceModel
    emission.parameter("emission/spectralSelection/photonEnergy").cdata = "345"
    source.write("source-edited.rml")

    lens = RMLFile(fixtures / "optical-lens-component.rml")
    assert lens.beamline is None and lens.tracing is None
    model = lens.component.objects()[0].opticalModel
    print(model.surface("exit").parameter("radius").cdata)

A component has no independent tracing settings. Editing a surface does
not recalculate its reference point or the lens design. Check these
constraints separately before tracing the assembled beamline.
