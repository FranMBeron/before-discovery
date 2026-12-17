# Paper review

Open **Papers → Manuscript** in the workspace. Choose a destination and fill out the worksheet.
The notebook is copied only on request, into an empty manuscript field. The
manuscript field holds up to 32,768 UTF-16 code units. Switching destinations
keeps the draft but clears the destination detail and approval. Inspect the
preview, check for sensitive content and export before closing. Editing any
field clears confirmation. Drafts are session-only.

The native app writes a private, plaintext `review-<venue>-<timestamp>.json`
in its app data directory and displays the path. This is a `bd.review.v1`
worksheet to help fill in a form manually. It does not contain attachments or
represent a valid submission, acceptance or completed review. Copy the official
address to a separate browser when ready. Preparing or exporting a worksheet
never makes a network request. The app cannot submit papers or post reviews.

## Optional API lookup in 0.2.0

**Papers → API lookup** is separate from the manuscript. The installed
application makes a live read only after you choose a service, type the query,
check the one-request confirmation and press the lookup button. The workspace
simulation label refers to the synthetic field. Only use this panel with
identifiers or words you intend to disclose to the selected service.

- **arXiv** accepts an ID (including a version or an older archive prefix)
  or a short title phrase. It requests up to five records using the
  [Atom API](https://info.arxiv.org/help/api/user-manual.html). Results show
  identifiers, titles, publication dates, author previews and abstracts.
  Queries run serially. The app blocks another arXiv request for three seconds
  after completion or failure. Coordinate this limit across other instances
  and devices yourself.
- **OpenReview** accepts a submission invitation ID or a forum ID and an
  existing bearer access token. Never enter a password. A single API v2 GET
  retrieves the listed due date and form field names, or up to 20 forum notes
  visible to the account. Only selected fields appear, such as decisions,
  reviews and comments. Venue-specific fields may be missing. A successful
  lookup does not imply submission eligibility. Check the venue's own portal.
  See the [official client reference](https://openreview-py.readthedocs.io/en/latest/_modules/openreview/api/client.html).
- **Use invitation in draft** changes the destination and invitation ID and
  clears draft approval. It preserves the text. This is the only bridge between
  results and the editor. Closing the lookup view discards its results.
  An already dispatched request may still complete.

The token input is cleared at dispatch, on service changes and when leaving
the lookup view. The app does not save it or log request data. The token can
exist in process memory during a request. Treat lookup results as potentially
confidential. No keychain, sign-in, background sync or retry is used.

Rust constructs bodyless HTTPS requests to fixed endpoints on
`export.arxiv.org` and `api2.openreview.net`. The WebView retains its IPC-only
network policy. No redirects, caller-provided URLs, PDFs, drafts or attachments
are supported. Responses have a 512 KiB limit, an 18-second global timeout
and selected fields rendered as plain text. Large forums may need the website.
An empty result or an access error cannot establish the absence of a decision.

Tests and native smoke builds substitute a fixture transport. Browser smoke
tests intercept local assets and use a mock bridge. No live account or service
verification was performed during development.

## Official interfaces checked on 17 December 2026

| Destination | Supported preparation | External access and limits |
| --- | --- | --- |
| [AAS Journals](https://journals.aas.org/submission/) | Journal, authors, abstract, manuscript and checklist | Use the shared author portal. No public free author submission API identified in the submission instructions. Check charges separately. |
| [Astronomy & Astrophysics](https://nestor.aanda.org/) | Section, authors, abstract, manuscript and checklist | NESTOR requires author login. No public free submission API identified there. |
| [OpenReview](https://docs.openreview.net/getting-started/using-the-api) | Blind worksheet with a venue invitation ID and v2-style title and abstract fields | [Notes](https://docs.openreview.net/reference/api-v2/entities/note) cover submissions and reviews. [Invitations](https://docs.openreview.net/getting-started/objects-in-openreview/introductions-to-invitations) govern access and fields. The [client guide](https://docs.openreview.net/getting-started/using-the-api/installing-and-instantiating-the-python-client) requires authentication even to read public notes. No per-request fee was listed in these guides. |
| [arXiv](https://info.arxiv.org/help/submit/index.html) | Category, author metadata and preprint checklist | [Free metadata access](https://info.arxiv.org/help/api/tou.html) allows one legacy request every three seconds on a single connection across controlled machines. [SWORD deposits](https://info.arxiv.org/help/submit_sword.html) require separate authorization, registration and license setup. A preprint does not provide journal peer review. |

For OpenReview, the separate authors field is omitted. Common emails and ORCID
numbers are flagged. No heuristic guarantees anonymity. Inspect names, links,
citations, acknowledgments, contents and file metadata yourself. Confirm each
venue's current form, anonymity requirements, permissions, fees and deadline.
