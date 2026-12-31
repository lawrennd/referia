Run Records
===========

Every run of a pipeline leaves a record in ``_runs/<run_id>/run.yml``, whether it was started
with ``referia run``, a ``RunButton`` or a button on a page. It says when the run started and
finished, how it ended, which commit and package versions it used, and how many rows each
button filled.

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
