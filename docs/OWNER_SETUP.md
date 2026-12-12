# Owner setup for "Contribute reticle shots"

The app can send reticle pictures plus Tweak Zone % and sensitivity as a public
issue on this repository. People sign in with GitHub so every send is tied to an
account. Nothing is stored on a server. Do this once:

1. **Create a GitHub App** (free): GitHub > Settings > Developer settings >
   GitHub Apps > New GitHub App.
   - Name: anything. Homepage URL: this repo's URL.
   - Tick **Enable Device Flow**.
   - Untick Webhook (Active).
   - Repository permissions: **Issues: Read and write**. Nothing else.
   - Where can it be installed: **Any account**.
2. Open the app's page and copy the **Client ID**.
3. **Install the app on this repository** (Install App > this repo only).
4. Put the Client ID in `contribute.py` (`CLIENT_ID = "..."`), commit, publish a
   release. Or test first by adding `"contribute": {"client_id": "..."}` to your
   `settings.json`.
5. In the repo, create the labels `needs-review`, `approved`, `imported`,
   `blocked` (Issues > Labels).

## Reviewing
New sends appear as issues titled `Contribution: ...` and get the label
`needs-review`. Look at the numbers and pictures (they are base64 text in the
comments). Add the label `approved` to the good ones. Then:

    python tools/import_contributions.py --repo OWNER/NAME
    python run_tests.py
    git add labeled_frames && git commit -m "New contributed frames"

Publish a release (bump `VERSION`) so everyone gets them in the next update.

## Blocking someone
Add their GitHub name on its own line to `.github/blocked_users.txt` and commit.
From then on their contribution issues are labelled `blocked` and closed with no
comment. They still see "Thank you" in the app. GitHub itself may still email
them that the issue was closed. To remove the issue entirely you can delete it
by hand (Issue page > Delete issue), which needs admin rights.

## Good to know
- Issues in a public repo are public. The app says so before anyone signs in.
- Sign-in tokens are stored on the contributor's PC, encrypted for their Windows
  user (`contrib_token.bin`, never committed).
- Each PC is limited to 5 sends a day. That is a courtesy limit, not security.
