Working with the Compute Framework
============================

This guide covers how to use referia's compute framework, which inherits from and extends the lynguine compute system.

Understanding the Inheritance
--------------------------

The ``referia.assess.compute.Compute`` class inherits from ``lynguine.assess.compute.Compute``:

.. code-block:: text

    lynguine.assess.compute.Compute
        ↑
        └── referia.assess.compute.Compute

This inheritance relationship means:

1. All core compute methods from lynguine are available in referia
2. A configuration can call the functions registered by lynguine and vongole, and no others
3. Some methods are overridden to provide referia-specific functionality

Basic Usage
---------

Here's the basic pattern for using the compute framework:

.. code-block:: python

    from referia.assess.compute import Compute
    from referia.config.interface import Interface
    from lynguine.assess.data import CustomDataFrame
    
    # Load configuration
    interface = Interface.from_file("review_config.yml")
    
    # Create a compute object
    compute = Compute(interface=interface)
    
    # Load data
    data = CustomDataFrame.from_csv("reviews.csv")
    
    # Three-phase pipeline on every index (precompute → compute → postcompute)
    compute.run_all(data)
    # Focused row only: compute.run_pipeline(data)
    # Single-phase batch of interface["compute"] only:
    # compute.run_all(data, interface)

Two concepts: UI hooks vs interface phases
-----------------------------------------

Keep these distinct (lynguine CIP-0011):

- **Review UI hooks** — score items ``type: precompute`` / ``type: postcompute``
  collected onto the data frame and run via ``CustomDataFrame.compute_pre`` /
  ``compute_post`` (explicit phase keys into ``Compute.run``).
- **Interface phases** — top-level YAML ``precompute:`` / ``compute:`` /
  ``postcompute:`` stored on ``Compute`` and run via ``run_pipeline`` /
  ``run_all`` (optionally ``pre=`` / ``post=`` wrappers).

When the web reviewer runs the top-level ``compute:``
----------------------------------------------------

- **Side-by-side layout**: for a record, when that record is opened. This includes the
  first record, which opens when the review loads. Lists, filters and downloads do not
  run it for records that nobody has opened.
- **``inline_list`` layout**: for every record, when the review loads.

A value that is already there is kept, unless the entry has ``refresh: true`` or
``memo: inputs``. The values are written by the next Save.

If a compute fails for the record that is open, the record is still shown, the status
bar gives a warning, and the error is in the server log.

Earlier versions ran it for the first record only in a side-by-side review. A review
with an entry that fills in today's date, for example, now fills it in for each record
that is opened.

Showing the state of a review's files
-------------------------------------

Set ``store_status: true`` at the top level of the configuration, and views can read the
``store_status`` field:

.. code-block:: yaml

    store_status: true
    viewer:
    - liquid: "Saved {{ store_status.output.mtime }}"

It describes the files of the whole review, so every record gives the same value. It is
worked out when a view first reads it, and again after Reload, Save or a populate run. It
is never saved, so it does not need a column.

This replaces a pre-compute that calls ``named_store_status``, which runs each time a
record is opened and now gives an empty result. To move a review, remove the pre-compute, add the
setting, and take ``store_status`` out of any ``columns:`` list.

Before you take it out of a list, check whether the saved file already has a
``store_status`` column. If it does, and ``strict_columns`` is on, which is the default in
version 2, the review will not load without it. Leave it in the list, or remove the column
from the file as well. An old column does no harm, because the setting is used instead.

Core Methods (Inherited from lynguine)
-----------------------------------

The following methods are inherited from lynguine:

- ``prep``: Prepares a compute entry
- ``run``: Runs a **single** phase list (pass one of ``precompute`` /
  ``compute`` / ``postcompute``)
- ``run_pipeline``: Runs stored pre → compute → post on the focused index
- ``run_all``: Loops indices; omit ``interface`` for full pipeline, or pass
  ``interface`` for compute-only, or use ``pre=`` / ``post=`` wrappers
- ``preprocess``: Runs stored (or interface) ``precompute`` on the focused index

.. code-block:: python

    # Using inherited methods
    
    # Prepare a compute entry
    compute_entry = compute.prep(settings={"function": "word_count"}, data=data)
    
    # Single-phase runner (explicit phase key)
    compute.run(data, {"compute": [{"function": "word_count", "field": "wc"}]})
    
    # Full three-phase pipeline over all indices
    compute.run_all(data)

Referia-Specific Extensions
------------------------

Referia extends the compute framework with additional methods and functionality:

- ``copy_screen_capture``: Captures screenshots for review processes
- Extended preprocessing capabilities in ``preprocess``

.. code-block:: python

    # Using referia-specific extensions
    
    # Capture a screenshot
    image_data = compute.copy_screen_capture()
    
    # Call text functions from Python
    from referia.util.text import word_count, named_entities
    word_count_result = word_count("Sample text")
    entities = named_entities("John reviewed the paper")

Available Compute Functions
---------------------------

A configuration can call only registered functions, which come from lynguine and vongole. To list them:

.. code-block:: bash

    python -c "from referia.config.compute_rules import profile_effects; print(*sorted(profile_effects()), sep='\n')"

These are some of them:

1. **Text**: ``word_count``, ``paragraph_split``, ``sentence_split``, ``named_entities``,
   ``text_summarizer`` and ``render_liquid``

2. **Documents**: ``extract_references``, ``extract_form_fields`` and ``pdf_outline_ranges``

3. **Language models**: ``llm_complete``, ``llm_summarise``, ``llm_extract``, ``llm_classify`` and
   ``llm_chat``. See ``docs/llm_integration.md``.

4. **Numbers**:

   - ``sum``, ``max``, ``len``: Aggregation helpers already in the registry
   - ``add``, ``subtract``, ``multiply``: Scalar or element-wise arithmetic
   - ``gte``, ``lte``: Threshold compare (pass/fail style fields)
   - ``matmul``, ``dot``: Criteria×weights style products

   .. code-block:: yaml

       compute:
         - function: multiply
           field: weighted_score
           row_args:
             a: score
             b: weight

         - function: gte
           field: passes_threshold
           row_args:
             value: weighted_score
           args:
             threshold: 50

         - function: matmul
           field: criteria_total
           row_args:
             a: criteria_row
             b: weight_vector

   Runnable demo: ``examples/numeric_scoring/`` (see :doc:`../examples/index`).

Example Configuration
---------------------

Each entry names a function, the field to fill, and where the function's arguments come from.
``row_args`` takes them from columns of the record, and ``args`` gives fixed values:

.. code-block:: yaml

    compute:
      - function: word_count
        field: wordCount
        memo: inputs
        row_args:
          text: review_text

      - function: text_summarizer
        field: summary
        memo: inputs
        row_args:
          text: review_text
        args:
          fraction: 0.2

      - function: named_entities
        field: people
        memo: inputs
        row_args:
          text: review_text
        args:
          ent_type: PERSON

      # Entries run in order, so this one can use the first result
      - function: gte
        field: longEnough
        memo: inputs
        row_args:
          value: wordCount
        args:
          threshold: 100

Without the spaCy language model, ``named_entities`` returns an empty list. See :doc:`../installation`.

Using your own functions
------------------------

Put them in ``_compute/__init__.py``, in the folder that you serve, and register each one:

.. code-block:: python

    from vongole import Spec
    from vongole.candidates import candidate


    @candidate("review_score", Spec(
        inputs={"clarity": "float", "impact": "float", "weight": "float"},
        outputs="float", effect="pure"))
    def review_score(clarity, impact, weight=0.5):
        """A weighted mean of two scores."""
        return weight * clarity + (1 - weight) * impact

``effect`` says what the function touches: ``pure`` for none, ``read-io`` if it reads files, and
``external`` if it calls a service. referia asks before it runs external work on many rows.

The configuration calls it like any other:

.. code-block:: yaml

    compute:
      - function: review_score
        field: total
        memo: inputs
        row_args:
          clarity: Clarity
          impact: Impact
        args:
          weight: 0.7

These functions are used only with the development profile:

.. code-block:: bash

    referia serve --compute-profile development

Package examples
----------------

Runnable demos under ``examples/`` are listed in :doc:`../examples/index`.
Open them with ``uv run referia serve --directory examples/<name>``.
Offline numeric scoring (``add`` / ``multiply`` / ``gte``) lives in
``examples/numeric_scoring/``.
