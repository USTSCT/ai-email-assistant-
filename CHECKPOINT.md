# Project checkpoint — 25 November 2026

## Where to resume

- Project folder: `C:\Users\Dell\Documents\Codex\2026-11-23\l\work\mail-assistant`
- Mail Assistant: `http://localhost:8000`
- Local n8n: `http://localhost:5678`
- The browser was left on the Mail Assistant inbox with a saved **demo** draft open for the fictional message `camille@example.test`.

## Completed

- Docker app and n8n are running locally.
- Gmail OAuth credential is connected in local n8n.
- n8n execution **#65** completed the full sync workflow successfully: **30 Gmail items in 29.032 seconds**. The workflow ran normalization, commit, and classification. The app still showed 55 messages afterward, so this does not establish 30 new imports.
- The bounded Gmail preview also fetched 30 items in 1.956 seconds without committing them.
- `Email Assistant - approved Gmail reply` is imported and published in local n8n with the Gmail credential selected.
- `Email Assistant - workflow error reporting` is imported and published in local n8n.
- A demo reply was generated and saved for fictional `camille@example.test`. It used a local template because `AI_API_KEY` is not configured.
- No real email was sent.

## Next steps

1. Assign `Email Assistant - workflow error reporting` as the error handler in the relevant n8n workflow settings.
2. Add an AI provider key to `.env` (do not paste it into chat), restart the app, then measure first-pass classification accuracy on the 30-message sample.
3. If verifying live Gmail reply delivery, use a test message that explicitly needs a reply. Review the exact reply before approving any real send. The two synced exercise messages say “No reply needed.”
4. Keep the project local; do not expose it to the internet.

## Notes

- Detailed walkthrough: `WALKTHROUGH.md`
- Measured results and limitations: `RAPPORT.md`
- Current milestones: `README.md`
