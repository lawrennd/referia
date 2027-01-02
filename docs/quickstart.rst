Quick Start Guide
=================

This guide sets up a small review, opens it in a browser and then reads the results in Python.
Install referia first: see :doc:`installation`.

The files
---------

Make a folder with two files. The first, ``submissions.csv``, holds what is being reviewed:

.. code-block:: text

    Name,Title,Abstract
    smith,Learning from little data,We show that small data sets can be enough. The method is simple.
    jones,A survey of surveys,We review forty surveys and find that most agree.

The second, ``_referia.yml``, says how to review it:

.. code-block:: yaml

    referia_config_version: 2
    title: Abstract review

    input:
      type: csv
      filename: submissions.csv
      index: Name

    output:
      type: csv
      filename: reviews.csv
      index: Name
      columns:
        - Score
        - Comments
        - Words

    # Worked out by referia when a record is opened
    compute:
      - function: word_count
        field: Words
        memo: inputs
        row_args:
          text: Abstract

    viewer:
      - liquid: |
          ## {{ Title }}

          {{ Abstract }}

          {{ Words }} words

    review:
      - type: IntSlider
        field: Score
        args:
          min: 1
          max: 5
          description: Score
      - type: Textarea
        field: Comments
        args:
          description: Comments
      - type: SaveButton

Review in a browser
-------------------

Run this in the folder, and open the address that it prints:

.. code-block:: bash

    referia serve

The abstract is on the left and the form is on the right. Save writes ``reviews.csv``.

To check a configuration for mistakes, run ``referia check --root .``.

Use the results in Python
-------------------------

.. code-block:: python

    from referia.data import Data

    data = Data(user_file="_referia.yml", directory=".")
    data.set_index("smith")
    print(data.get_value_column("Score"))

In a Jupyter notebook, the same review can be shown with widgets:

.. code-block:: python

    from referia.display import Scorer

    Scorer(user_file="_referia.yml", directory=".").run()

Next steps
----------

1. :doc:`examples/index` lists complete reviews that you can open.
2. :doc:`usage/compute` lists the functions that a configuration can call, and how to add your own.
3. :doc:`usage/config_dialect` explains configuration versions.
4. :doc:`inheritance` explains how referia relates to lynguine.
