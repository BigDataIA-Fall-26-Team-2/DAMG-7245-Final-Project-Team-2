# Trust dashboard

The React client lives in `frontend/`. FastAPI, its fixture and its Python requirements live in `api/`. Backend tests live in `tests/`.

Start the API from the repository root in a Python environment with the API dependencies installed.

```sh
python -m pip install -r api/requirements.txt
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Start the frontend in a second terminal from the repository root. Use Node 22.12 or later.

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open [the product page](http://127.0.0.1:5173/). It includes a saved CarMax example and links to the demo sign-in. Vite forwards local `/api` requests to FastAPI. A production web server must route `/api` to the API and remove that prefix.

The client uses the trust, measure and evidence endpoints in [the Evidence API guide](../docs/evidence_api.md). The current snapshot contains CarMax June and July 2022. The trend uses reconciled report-basis values and identifies unavailable or unreconciled periods. The monthly table shows both bases and their statuses.

Run `npm test` and `npm run build` in `frontend/`.

Use `analyst`, `reviewer`, or `viewer` for the local walkthrough. The demo password matches the username. These role labels and session state are browser-only. Before deployment, connect identity and enforce authorization on the API. Keep the public-data demo on localhost.

The top-right account menu opens Profile and Settings and includes sign-out. Settings holds appearance preferences. The trust field suggests names and SEC trust IDs returned by FastAPI as you type. The month picker uses the periods advertised for the selected trust. The CSV exports all measures for that trust and month, including statuses, denominator details and evidence IDs. Additional trusts become available when the backend serves their measures and evidence.

Open **Credit memo** in the workspace. Sign in as Analyst to save a draft, attach Evidence API figures and submit a revision. Sign out and use Reviewer in the same browser to inspect the linked evidence, request changes or approve. Viewer has read-only controls. This walkthrough stores one memo and its review history in browser storage. Automated claim-check verdicts require backend integration.

## Connect your Clerk application

1. In Clerk Dashboard, open the development instance and copy its **publishable** key into `frontend/.env.local` as `VITE_CLERK_PUBLISHABLE_KEY`. Use `.env.example` as the template. Never place a Clerk secret key in the frontend. This API verifies sessions with the application's public signing keys.
2. Start FastAPI with `RTL_AUTH_MODE=clerk`, `CLERK_ISSUER=https://<your-Clerk-frontend-API-domain>`, and `CLERK_AUTHORIZED_PARTIES=http://127.0.0.1:5173`. The issuer is the exact Clerk Frontend API origin for that instance. In deployment, use the deployed web origin and enable SPA fallback for `/sign-in`, `/sign-up`, and `/workspace`.
3. Configure email/password in Clerk to enable its recovery flow. Use Clerk Dashboard to assign optional server-managed user public metadata such as `{"rtl_role":"reviewer"}`. Customize the default session token with `{"rtl_role":"{{user.public_metadata.rtl_role}}"}`. Assign one of `analyst`, `reviewer`, or `viewer` explicitly. FastAPI denies accounts without a recognized assignment.
4. Restart Vite and open `/sign-in`. Verify account creation or an invited account, password recovery, sign-out, and the workspace. The API protects `/session`, `/trusts`, measures, and evidence when Clerk is configured. The existing browser-only credit memo demo is available in localhost demo mode. In Clerk mode the Credit memo tab uses the FastAPI memo route.

### Shared credit memo in Clerk mode

The workspace shares one memo with its review history. FastAPI allows Analysts to save and submit, Reviewers to request changes or approve a submitted revision, and Viewers to read. An edit creates a new draft revision, and a stale write is rejected. Evidence references resolve against the Evidence API snapshot.

SQLite defaults to `data/state/credit-memo.sqlite3`. Set `RTL_MEMO_DB` to a writable persistent path when running the app outside this local checkout. Browser-only demo drafts are not imported into the shared record.

In Clerk mode, **Download approved Word memo** appears when the current revision is approved. FastAPI checks the revision again before exporting and includes the cited figures and SEC hyperlinks. The evidence panel opens the full SEC report in a sandboxed iframe and highlights only verified source cells. Unsupported or ambiguous layouts still show the full filing. Saved memo citations and their inputs are retained in SQLite under their original Lantern publication ID.
