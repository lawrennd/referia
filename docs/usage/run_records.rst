Run Records
===========

Every run of a pipeline leaves a record in ``_runs/<run_id>/run.yml``, whether it was started
with ``referia run``, a ``RunButton`` or a button on a page. It says when the run started and
finished, how it ended, which commit and package versions it used, and how many rows each
button filled.

Dates and times
---------------

``started_at``, ``finished_at``
   When the run happened, in UTC.

``run_date``
   The date that the flows were given. This is the date in UTC when the command started, or the
   one given with ``--run-date``. A run has one date, even if it passes midnight. To repeat a
   run, give its date:

   .. code-block:: bash

      referia run --run-date 2026-10-01

   For a run started from a button on a page, it is the page's date: the date in UTC when the
   page last loaded its data. A page moves to a new day when it is next opened or refreshed with
   nothing unsaved. If that happens part-way through filling all rows, the rest is a new run.

   It is missing or empty in records made by earlier versions, which did not record it.

``stages[].run_date``
   Only for a stage whose flow sets its own ``run_date``, which is used instead.

``referia provenance --index`` shows the date behind each row.

When a value is changed on a page or in a notebook, referia also stores the time in
``<field>_modified``, and in ``<field>_created`` the first time. These are in UTC, and are the
time of the change, whatever the run date. Earlier versions stored them in the computer's local
time. No zone is stored with them, so the two cannot be told apart, and older values are left as
they were.

Row counts
----------

Each button of a stage has ``rows_total``, ``rows_ok``, ``rows_failed`` and ``rows_skipped``.
These are added when they are not zero:

``rows_cleared``
   Rows whose old result was emptied. Their input (``skip_empty``) is now empty, and the stage's
   own check marked them out of date. No compute is called for them.

``rows_kept``
   Rows with a result but no input, which the run left alone because no check marked them. This
   includes rows whose ``refresh_if`` box was ticked by hand. To remove such a result, delete it
   on the page.

``rows_still_marked``
   Other rows whose ``refresh_if`` box is still ticked after the run. Failed rows are not
   included.

A run with kept or still marked rows can be ``completed``, but ``referia run`` prints a warning
that names them, and so does ``--dry-run`` for the rows that would be kept.

Before the first button, a run works out each ``compute:`` entry that has ``refresh: true`` or
``memo: inputs`` for every record, whatever the page's layout. If that did not work for all of
them, the stage has a ``compute`` section:

``rows_failed``, ``errors``
   Records for which an entry raised an error. They count as failed rows, so the run stops after
   the stage is saved, unless it has ``--allow-partial``.

``rows_emptied``
   Records for which an entry with ``on_error: empty`` failed and stored an empty value. Their
   results may be out of date. ``referia run`` prints a warning, but the run can be ``completed``.

``left_out``
   Functions that were run for the first record only, because they are ``external`` or do not
   declare their effect. Put such work on a button. An ``inline_list`` stage runs them for every
   record.

A check is a compute under the stage's ``compute:`` or ``precompute`` that writes the
``refresh_if`` field. It is run again for the row without storing anything, to tell its mark
from one made by hand. This needs a check with a declared effect of ``pure``, ``pure-seeded`` or
``read-io``, which reads the box, if at all, through ``row_args``. Otherwise the result is kept.

Paths
-----

Paths are recorded so that they still work in another copy of the study:

``study.root``
   The study's path within its git repository, ``.`` if it is at the top, or empty if the study
   is not in a repository.

``stages[].path``
   The stage file, relative to the study. A file outside the study is recorded by name only and
   marked ``outside_study: true``.

``primary_root``
   For a run of a variant, the primary study, relative to the variant's folder.

Records made by earlier versions hold full paths here. They can still be read, and are not
rewritten.

Before sharing a record
-----------------------

A record holds no row values, source text or API keys, but check these before you commit or
send one:

``launched_by``
   Who launched the run. This is your user name on the computer, unless you set
   ``REFERIA_ACTOR``. To use a pseudonym, set it before the run:

   .. code-block:: bash

      export REFERIA_ACTOR=analyst-1

   For runs started from a page, set it before starting the server.

``parameters``
   Copied from the study's own files, so they include any path or name written there. Parameters
   whose names suggest a key or password are left out.

``error``, ``errors`` and ``problems``
   Messages from the run. Paths in the study are made relative, and those in the primary study
   or your home folder start with ``<primary>`` or ``~``. Other full paths are left as they are.
   Messages can also quote text from outside services.

``first``
   The identifier of the first row with each error, which may be the name of a document.

Only runs made after these changes are covered: a record that is already in git history still
holds what it held then.
