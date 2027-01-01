Showing Local Documents
=======================

A review often needs files that are already on the computer, such as a submitted PDF, an image or
a page of guidance. Name them in the configuration, and referia shows them next to the review form
on web pages and opens them in the notebook.

================== ======================================= =========
Setting            Files                                   Web pages
================== ======================================= =========
``localfile``      Any type                                Yes
``localpdf``       PDFs                                    Yes
``localdocx``      Older name, treated as ``localfile``    Yes
``localvideo``     Older name, treated as ``localfile``    Yes
``localipynb``     Older name, treated as ``localfile``    Yes
``localdirectory`` Folders                                 No
================== ======================================= =========

To copy a PDF so that it can be annotated, or to show some of its pages, use ``editpdf``.

Naming the files
----------------

.. code-block:: yaml

   localfile:
   - directory: ../files
     field: ReportFile
     name: report
   - directory: ../files
     file: guidance.html
     name: guidance
     order: 10

Each entry says which file to show, in one of these ways:

``field``
   A column that holds the file's name, so that each record has its own file.

``file``
   A fixed name, so that every record has the same file.

``liquid``
   A template that gives the name.

An entry can also have:

``directory``
   The folder that holds the file. On web pages, a relative folder starts from the folder of the
   configuration. In the notebook, it starts from the folder where the notebook is running.

``name``
   The heading for the document. Web pages only.

``order``
   A number that sets the position in the list of documents. Entries without one count as 0. Web
   pages only.

``visible_if``
   A column that must be true for the document to be listed. Web pages only.

``temp_file``
   Set to ``true`` to open a temporary copy. Notebook only.

``fetch``
   A compute that gets the file if it is missing when the document is opened. Web pages and
   ``localpdf`` only.

If a column holds a list of files, the notebook opens all of them. Web pages show "File not
found", so use an entry for each file.

How each type is shown
----------------------

On web pages, the file's extension decides:

======================================== ==========================
Type                                     Shown as
======================================== ==========================
PDF                                      In the page
PNG, JPEG, GIF, WebP                     In the page
HTML, XHTML, SVG                         In the page, with limits
Text, Markdown, CSV                      In the page, as plain text
MP4, Word, Excel, PowerPoint, notebooks  A download link
Anything else                            A download link
======================================== ==========================

The notebook opens each file in its usual program.

HTML and SVG files are limited because a script in one could otherwise read the review or change
it. In these files:

- scripts do not run, so interactive plots do not work;
- forms do not work; and
- links that open a new tab do not work.

For an interactive plot, use a ``PlotlyFigure`` viewer.

If a file's name ends in ``.pdf`` but it is not a PDF, a message says so when it is opened.

Moving from ``localpdf`` to ``localfile``
-----------------------------------------

``localpdf`` used to show any type of file. It is now for PDFs only. Other files are still shown,
with a warning on the page and in the log, but a later release will stop showing them.

Leave an entry that has a ``fetch`` block under ``localpdf``. ``localfile`` ignores ``fetch`` and
gives no message, so missing files would no longer be fetched.

To move any other entry, put it under ``localfile`` and change nothing else:

.. code-block:: yaml

   # Before
   localpdf:
   - directory: ../files
     file: guidance.html

   # After
   localfile:
   - directory: ../files
     file: guidance.html

Entries for PDFs can stay where they are. If a column names PDFs for some records and other types
for the rest, use ``localfile``, which also shows PDFs, unless the entry has a ``fetch`` block.

``referia check`` lists the ``localpdf`` entries that have a fixed ``file`` of another type. It
cannot check a name that comes from a column or a template, so look for the warning on the page.

Earlier versions of referia ignore ``localfile`` and give no message. Update referia everywhere the
configuration is used before moving an entry.
