# Paper review

Open **Papers** in the workspace. Choose a destination and fill out the worksheet.
The notebook is copied only on request, into an empty manuscript field. The
manuscript field holds up to 32,768 UTF-16 code units. Switching destinations
keeps the draft but clears the destination detail and approval. Inspect the
preview, check for sensitive content and export before closing. Editing any
field clears confirmation. Drafts are session-only.

The native app writes a private, plaintext `review-<venue>-<timestamp>.json`
in its app data directory and displays the path. This is a `bd.review.v1`
worksheet to help fill in a form manually. It does not contain attachments or
represent a valid submission, acceptance or completed review. Copy the official
address to a separate browser when ready. No network client, password, portal
session, publication or automatic submission is involved.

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
The app does not resolve invitation IDs, validate categories remotely, read
review decisions or check anyone's account.
