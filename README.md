# job-buddy

A personal browser extension that helps me triage and apply to job listings: extract the listing, score it against my profile, tailor a LaTeX CV, prefill the application form and track applications.

It is a **human-driven assistant, not a bot**: read-only on the page I'm viewing, every action is a click, nothing is ever auto-submitted. You are responsible for complying with each site's terms of service.

## Layout

- `server/` — local companion server (Python, FastAPI, SQLite). Binds to `127.0.0.1` only.
- `extension/` — Chrome/Edge (MV3) extension built with WXT + React + TypeScript.
- `data/` — local database, pairing token, generated files (git-ignored).

## Run it

Server (Python 3.13+, [uv](https://docs.astral.sh/uv/)):

```bash
cd server
uv sync
uv run python -m app          # prints the pairing token
uv run pytest                 # tests
```

Extension (Node 22+):

```bash
cd extension
npm install
npm run build                 # then load extension/.output/chrome-mv3 via chrome://extensions → Load unpacked
npm run dev                   # or: dev mode with hot reload
```

Click the toolbar icon to open the side panel, paste the pairing token once, and the status turns green.

On a job page, click the toolbar icon (or **Analyze this page** in the panel): the job is read from the page in front of you and saved to the local database.

Fill in your profile (the panel's **Edit profile** button opens a full-page editor): experience, projects, skills and job preferences. Matching and CV tailoring only ever use what is there. JSON import/export is built in.

## AI (Eden AI)

Models are set in `server/config.yaml` (`provider/model` naming); the key goes in `server/.env` as `EDENAI_API_KEY` (git-ignored, see `.env.example`). Restart the server after changing either. In the side panel, **AI connection → Test AI connection** sends one word to each model to check the key and the models.

Tests: `cd extension && npm test` (extractors, run against HTML fixtures in `extension/test/fixtures`).
After changing the server API: `cd extension && npm run gen:api` regenerates the TypeScript types.
