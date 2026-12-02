<!-- page 1 -->

Field handbook: document intake
This handbook covers the intake pipeline for scanned and digital documents.
Every file that reaches the pipeline is identified by its bytes, never by its file
extension. A document that claims to be a PDF and is really a Word file is routed to the
Word reader.
Pages are read in parallel. A page that the primary engine cannot handle is read a
second time by the local fallback, and the margin records which engine produced the text
you are reading.
Tables are rebuilt as pipe tables. Merged cells are flattened, because a pipe table has
no way to express them.
page 1 of 5

<!-- page 2 -->

Routing
PDF files are read page by page. The first attempt sends a rendered page image to the
remote engine at 150 dots per inch.
Word files are read in document order, so a paragraph that sits between two tables stays
between them.
Slide decks are read slide by slide, each slide becoming a section.
Web pages are reduced to their main article before anything else happens, so navigation
and cookie notices do not reach the output.
page 2 of 5

<!-- page 3 -->

Failure
A page that both engines fail on is marked as failed. The document still returns, with
the failure recorded in metadata rather than in the text.
Transient network errors are retried with a backoff that honours the server's own retry
window. A permanent rejection is not retried.
Reports of incomplete extraction travel with the document so that a caller never has to
guess whether it received everything.
page 3 of 5

<!-- page 4 -->

Reading the output
Page markers are HTML comments. They are invisible in every markdown renderer, which is
why they can stay in the file.
Mathematics is preserved exactly as the remote engine emits it, in dollar delimiters.
A copy of the output can be downloaded as a markdown file, or copied straight to the
clipboard.
page 4 of 5

<!-- page 5 -->

Limits
Two hundred pages is the ceiling for a single document. Larger files are refused before
any page is rendered.
No confidence score is reported, because the remote engine does not produce one.
A page that is a photograph of text yields nothing from the local fallback. The margin
will say so.
page 5 of 5