Inheritance Relationships
=======================

Referia extends the lynguine framework through class inheritance. This page documents the key inheritance relationships to help developers understand which functionality is provided by lynguine vs. implemented specifically in referia.

Compute Class
------------

.. code-block:: text

    lynguine.assess.compute.Compute   # engine + access registry
        ↑
        └── referia.assess.compute.Compute   # app shell: profile default, review helpers

    vongole admitted registry  ──composed by profile──▶  lynguine engine

``referia.assess.compute.Compute`` inherits directly from
``lynguine.assess.compute.Compute``. Vongole is not a class in the chain.
Its admitted functions (``add``, ``word_count``, ``max``, …) are added to
the lynguine engine's registry according to the compute profile.

**The YAML compute surface.** A ``function:`` name in a config resolves only
to a lynguine access function or a vongole-admitted function. Referia adds
no YAML names of its own: ``_compute_functions_list`` returns the parent
registry unchanged, and no registry entry binds a method (``self._…``) or
passes ``data=self``. A name outside that set fails at lookup.

**Profiles.**

- ``restricted`` is the default. It is used when neither the caller nor the
  interface sets ``compute_profile``.
- ``unrestricted`` may be set on the interface or passed explicitly.
- ``development`` adds confined candidate code (``candidate_paths``). Only
  the operator can choose it, with ``referia serve --compute-profile development``.
  Setting it, or ``candidate_paths``, in a page or interface config raises an error.

**What referia keeps.** Review-domain helpers, such as grain proposals,
comparisons and store status, remain Python methods and module functions.
Widgets, drivers and notebooks call them directly. They are not YAML-callable,
and a new one should not be added to the compute registry.

Inherited methods include ``prep``, ``run`` and ``run_all``. Referia does
not reimplement them.

**Choosing the engine class.** ``referia.assess.data.CustomDataFrame.from_flow``
and ``compute_from_flow`` accept lynguine's ``compute``, ``compute_cls`` and
``compute_profile`` arguments, and pass them on. The default ``compute_cls`` is
``referia.assess.compute.Compute``. Passing another class, such as
``vongole.assess.compute.Compute``, still works.

**See also**: :py:class:`referia.assess.compute.Compute`,
:py:class:`lynguine.assess.compute.Compute`

Data Classes
-----------

.. code-block:: text

    lynguine.assess.data.CustomDataFrame
        ↑
        └── referia.assess.data.CustomDataFrame

Referia's ``CustomDataFrame`` extends lynguine's. Its ``from_flow`` and
``compute_from_flow`` build referia's ``Compute`` by default, as described above.

**See also**: :py:class:`referia.assess.data.CustomDataFrame`,
:py:class:`lynguine.assess.data.CustomDataFrame`

Configuration System
------------------

.. code-block:: text

    lynguine.config.interface.Interface
        ↑
        └── referia.config.interface.Interface

The configuration system in referia extends lynguine's approach, with referia-specific enhancements for handling review processes.

**See also**: :py:class:`referia.config.interface.Interface`, :py:class:`lynguine.config.interface.Interface`

Utility Functions
---------------

Referia uses many utility functions from lynguine directly, while adding its own domain-specific utilities:

- ``lynguine.util.*`` - Core utilities
- ``referia.util.*`` - Referia-specific utilities including text processing, file management, and visualization

Best Practices for Developers
---------------------------

When working with referia's codebase, keep these guidelines in mind:

1. **Check parent class first**: When using a method from a referia class that inherits from lynguine, check the parent class documentation to understand the base functionality.

2. **Docstring references**: Docstrings in referia should reference the parent class methods when extending functionality.

3. **Parameter consistency**: When overriding methods, maintain the same parameter names and types as the parent class to ensure compatibility.

4. **Method signatures**: Ensure that overridden methods match the signatures of the parent methods to prevent unexpected behavior.

5. **Clear documentation**: Always document when functionality is inherited vs. referia-specific to help other developers navigate the codebase. 