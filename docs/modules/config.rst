Configuration Module
===================

The ``config`` module provides configuration and interface functionality for referia.
It extends the configuration system from lynguine with referia-specific functionality.

.. contents:: Contents
   :local:
   :depth: 2

Interface
--------

.. autoclass:: referia.config.interface.Interface
   :members:
   :undoc-members:
   :show-inheritance:
   :inherited-members:

The ``Interface`` class extends lynguine's interface system with additional functionality for handling:

- Review-specific configuration
- Assessment settings
- Document management

For details on the base functionality, see :py:class:`lynguine.config.interface.Interface`.

Inheritance Relationship
---------------------

The configuration system in referia inherits from and extends lynguine's approach:

.. code-block:: text

    lynguine.config.interface.Interface
        ↑
        └── referia.config.interface.Interface

    lynguine.config.context.Context
        ↑
        └── (used directly in referia)

The configuration system uses the Context class from lynguine directly, while extending the
Interface class to add referia-specific functionality.

``inherit.reuse`` (CIP-001C) is a referia opt-in list. After the usual
forced ignore of parent ``compute`` and ``review``, each listed key is
removed from ``inherit.ignore`` so a child catalog view can share those
sections. See :doc:`../usage/catalog_schedule`.

Configuration File Format
----------------------

Referia configuration files follow the same format as lynguine configurations, with additional
fields specific to review processes. Prefer the canonical **v2** dialect and declare
``referia_config_version`` (see :doc:`../usage/config_dialect`):

.. code-block:: yaml

    referia_config_version: 2

    # Base configuration (inherited from lynguine)
    input:
      type: csv
      filename: data.csv
      index: Name

    output:
      type: csv
      filename: reviews.csv
      index: Name
      columns:
        - Score

    # Referia-specific configuration
    review:
      - type: IntSlider
        field: Score
        args:
          min: 1
          max: 5

Legacy **v1** convenience keys (``allocation``, ``scores``, ``scorer``, …) still
load: ``Interface`` normalises them in memory. Use ``referia migrate`` to stamp
or rewrite files on disk.

Dialect API
-----------

.. automodule:: referia.config.dialect
   :members: DialectReport, detect_config_dialect, normalise_referia_config, SUPPORTED_CONFIG_VERSION
   :undoc-members:
   :show-inheritance:

Usage Example
-----------

.. code-block:: python

    from referia.config.interface import Interface
    
    # Load a configuration file
    interface = Interface.from_file("config.yml")
    
    # Access configuration values
    input_config = interface["input"]
    review_config = interface["review"]