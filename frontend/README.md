# Trust dashboard

The React client lives in `frontend/`. FastAPI and its Python requirements live in `api/`. Backend tests live in `tests/`.

Start the API from the repository root in a Python environment with the API dependencies installed.

```sh
python -m pip install -r api/requirements.txt
RTL_AUTH_MODE=local python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Start the frontend in a second terminal from the repository root. Use Node 22.12 or later.

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open [the product page](http://127.0.0.1:5173/). It includes a saved CarMax example and links to the demo sign-in. Vite forwards local `/api` requests to FastAPI. A production web server must route `/api` to the API and remove that prefix.

The client uses the trust, measure and evidence endpoints in [the Evidence API guide](../docs/evidence_api.md). The API loads the configured shared Parquet snapshot; available trusts and months come from that publication. The trend uses reconciled report-basis values and identifies unavailable or unreconciled periods. The monthly table shows both bases and their statuses.

Run `npm test` and `npm run build` in `frontend/`.

Use `analyst`, `reviewer`, or `viewer` for the local walkthrough. The demo password matches the username. These role labels and session state are browser-only. Before deployment, connect identity and enforce authorization on the API. Keep the public-data demo on localhost.

The top-right account menu opens Profile and Settings and includes sign-out. Settings holds appearance preferences. The trust field suggests names and SEC trust IDs returned by FastAPI as you type. The month picker uses the periods advertised for the selected trust. The CSV exports all measures for that trust and month, including statuses, denominator details and evidence IDs. Additional trusts become available when the backend serves their measures and evidence.

Open **Credit memo** in the workspace. Sign in as Analyst to save a draft, attach Evidence API figures and submit a revision. Sign out and use Reviewer in the same browser to inspect the linked evidence, request changes or approve. Viewer has read-only controls. This walkthrough stores one memo and its review history in browser storage. Automated claim-check verdicts require backend integration.

## Connect your Clerk application

1. In Clerk Dashboard, open the development instance and copy its **publishable** key into `frontend/.env.local` as `VITE_CLERK_PUBLISHABLE_KEY`. Use `.env.example` as the template. Never place a Clerk secret key in the frontend. This API verifies sessions with the application's public signing keys.
2. Start FastAPI with `RTL_AUTH_MODE=clerk`, `CLERK_ISSUER=https://<your-Clerk-frontend-API-domain>`, and `CLERK_AUTHORIZED_PARTIES=http://127.0.0.1:5173`. The issuer is the exact Clerk Frontend API origin for that instance. In deployment, use the deployed web origin and enable SPA fallback for `/sign-in`, `/sign-up`, and `/workspace`.
3. Configure email/password in Clerk to enable its recovery flow. Use Clerk Dashboard to assign optional server-managed user public metadata such as `{"rtl_role":"reviewer"}`. Customize the default session token with `{"rtl_role":"{{user.public_metadata.rtl_role}}"}`. Assign one of `analyst`, `reviewer`, or `viewer` explicitly. FastAPI denies accounts without a recognized assignment.
4. Restart Vite and open `/sign-in`. Verify account creation or an invited account, password recovery, sign-out, and the workspace. The API defaults to protected access for `/session`, `/trusts`, measures, and evidence; missing Clerk configuration fails closed. The existing browser-only credit memo demo is available in localhost demo mode. In Clerk mode the Credit memo tab uses the FastAPI memo route.

### Shared credit memo in Clerk mode

The workspace shares one memo with its review history. FastAPI allows Analysts to save and submit, Reviewers to request changes or approve a submitted revision, and Viewers to read. An edit creates a new draft revision, and a stale write is rejected. Evidence references resolve against the Evidence API snapshot.

SQLite defaults to `data/state/credit-memo.sqlite3`. Set `RTL_MEMO_DB` to a writable persistent path when running the app outside this local checkout. Browser-only demo drafts are not imported into the shared record.

In Clerk mode, **Download approved Word memo** appears when the current revision is approved. FastAPI checks the revision again before exporting and includes the cited figures and SEC hyperlinks. The evidence panel opens the full SEC report in a sandboxed iframe and highlights only verified source cells. Unsupported or ambiguous layouts still show the full filing. Saved memo citations and their inputs are retained in SQLite under their original Lantern publication ID.

## Authentication defaults and report previews

The backend defaults to Clerk authentication. With auth settings absent, protected evidence, dashboard and memo requests fail closed (503); `/health` remains available. Deployed hosts must set `RTL_AUTH_MODE=clerk`, a valid HTTPS `CLERK_ISSUER`, and `CLERK_AUTHORIZED_PARTIES` containing their exact frontend origin. Missing sessions receive 401 once Clerk is configured. Provision an explicit supported role for each account.

For a local-only walkthrough without sign-in, explicitly set `RTL_AUTH_MODE=local` and leave both Clerk settings unset; bind the API to `127.0.0.1`. Never use local mode on the deployed host. Partial Clerk configuration does not enable local bypass. Memo approval and export still require a signed-in role.

Report previews use `RTL_SEC_ARCHIVE_DIR` (default `data/raw`) or the configured S3 report cache. Production code never reads the test fixture directory. Put local reports at `<archive>/<cik>/<accession>/ex991.htm`; compact and dashed accession folders are supported. Missing reports return 404 when no cache is configured. The cache's host-local file locking requires Linux/macOS; its tests are skipped on Windows when `fcntl` is unavailable.

Cell highlighting is a viewer convenience, separate from the pipeline's reconciliation status. Unsupported report layouts still display the full filing and explain that highlighting is unavailable.

### Check claims on the Credit memo

Analysts (next to **Save draft**) and reviewers (under the memo text) can select **Check claims**. It sends the memo text, a trust and a default month to `POST /memo/check` (see [the Evidence API guide](../docs/evidence_api.md#memo-claim-check)). A memo with attached figures is checked against their trust, with the latest month cited for it as the default, even when the Trust dashboard shows another trust (for example after a page reload, or for a reviewer opening the memo); the card then says "from the memo’s attached figures". A memo without figures uses the trust and month selected on the Trust dashboard. Each sentence is checked against that trust; its months come from the sentence itself, and the default month is used only when a sentence names none. When the attached figures come from another trust than the dashboard shows, the analyst sees a note and a **Use** button that switches the dashboard to the memo's trust, so new figures come from the same trust. The **Claim check** card starts with a one-line count (for example "1 supported · 1 contradicted · 1 needs review") and lists each sentence with its verdict, a plain-language reason (dashboard measure labels, months, dollars and percents), any suggested wording with a **Copy** button (it only copies to the clipboard), any clarifying question, and buttons that open the cited evidence in the evidence panel. Results are advice only: they are not saved and do not change, approve or reject the memo. Editing the memo text, changing its attached figures, or a change to the trust or default month it would be checked against marks them **Out of date** until the analyst checks again; the comparison uses what was checked when the button was pressed, so a reply that arrives after a change is marked out of date too. Checking works on up to 5,000 characters; above that the button is disabled with a note, while saving still works and nothing is cut off. In the local walkthrough (`RTL_AUTH_MODE=local`) the check uses the rules only and never calls the model.

### Ask the Data

Sign in with an assigned Clerk role and open **Ask the Data**. Answers read plainly (#80). A single value gets one sentence written by code from the evidence record (for example "CarMax 2019-1: late share was 5.9794% in July 2022. Reconciled."; the API's `answer_line`). The table uses the dashboard's measure labels, months and formatted values, drops the unit column once values are formatted, and shows evidence as buttons that open the evidence panel. Definitions are listed only for the trusts in the answer, with a short prospectus link. The answer is a card (#89): a status badge, the question asked, the answer line, **Where this came from** buttons that open the evidence panel, and tabs for the table, evidence, definitions and the SQL that ran (the table shows first). The green **Answered from verified data** badge needs proof in the answer: the SQL reads only `verified_measures`, every row holds one of the answer's evidence IDs whatever the column is called (or, for a total, the server listed the records behind it), and no status other than reconciled appears. Held, not-reconciled, mixed, definition and other results say **Query completed**, and the card warns when rows are not reconciled or have no verified evidence. When the agent cannot answer, the badge follows the API's `reason`, so a missing model shows **Service unavailable** rather than a gap in the data. While the server works, a waiting card lists its three steps with a seconds counter. The page is a chat. Saved chats are listed on the left with **New chat** and a delete button; opening one shows its questions and saved answers. The server keeps each chat in the memo database, visible only to its owner, and nothing is written to browser storage, since a question may quote a memo. A follow-up in a chat sends the last three earlier questions, with the SQL that answered each or the clarifying question asked, back to the agent, so “And in November?” keeps the trust and measure. The rows of earlier answers are never sent back. A saved answer keeps a copy of the evidence records it cites (as memos do), so its source buttons still open the original numbers after the next data update. A question asked in a chat that was deleted meanwhile is not saved. Suggested questions come from the last Claim check in the browser session (contradicted and needs-review sentences first; only verdicts and evidence IDs are kept in session storage, not the memo text), or are general examples for the selected trust and month. They fill the question box and never run on their own. **Ask about this** on a Claim check sentence opens Ask the Data with a question about that sentence's figures filled in. Set `ANTHROPIC_API_KEY` on FastAPI to enable live queries. A missing key returns a visible limitation. The server uses Shravya’s guarded SQL workflow and builds the read-only query store from the same Lantern publication as the dashboard. The workspace shows query rows, source references, definitions and the SQL that ran. Each question keeps the existing per-question model budget, follow-ups included.


Ask the Data remains available to signed-in analysts, reviewers, and viewers through the same guarded read-only query workflow. Viewer access does not grant memo editing or approval permissions. The suggested question uses the approved term “late share.” Result `value` cells use each row’s unit (or its measure/evidence ID when the unit is omitted): USD with two decimal places, percentages with four, and whole-number loan counts. Identifiers and query outputs without a known unit remain unchanged; arbitrary SQL aliases are not assigned guessed units.

The API passes a persistent `CallLog` to the agent, appending model usage to `logs/model_calls.jsonl` independently of the server’s INFO log settings. Records contain token usage, cost when known, outcome, and a question hash—not the question text, API key, or authorization token. Run the API from the repository root and keep `logs/` writable and on persistent storage if logs must survive container replacement. Model budgets and allowed agent tools remain unchanged.


The implemented endpoint is `POST /ask` on FastAPI (`/api/ask` through the frontend proxy). The shared query store accepts one active question per API process. While it is busy, another request receives HTTP 429 with `Retry-After: 1` and a visible retry message; retry manually after the running question finishes. Rejected requests do not call the model. This is query-store concurrency protection, not a per-user quota or a daily spending cap. Viewer access remains enabled.

Clarification responses show the agent's question; limitation responses show the reason message. Neither displays a results table or evidence links. HTTP regressions exercise both response types, concurrent rejection/retry, and recovery after a query error. Frontend tests render these response states using Vite SSR and React's server renderer without starting a listening server.

The Ask integration dependencies in `api/requirements.txt` are pinned to the locally validated versions: DuckDB 2.0.1, sqlglot 30.40.0, and Anthropic SDK 2.21.0. Install that requirements file for API deployments. The project conda environment includes the same pinned Anthropic SDK. SDK construction and structured-output method signatures are checked locally; a paid provider call is not part of the offline test suite.

Usage-file write failures preserve the paid answer and emit the sanitized call record to the server ERROR log as a fallback. Monitor that error and restore writable persistent log storage. `environment.yml` now includes the pinned Anthropic SDK; a missing SDK returns a no-model limitation instead of a server error. The SDK uses a 30-second request timeout with automatic retries disabled, and token-count time is charged to the per-question budget before generation proceeds.

Joined results, duplicate metadata columns and conflicting measure/unit metadata are left as exact unformatted strings rather than risking a loan count displayed as currency. Before a question is answered, the Ask tab shows the selected trust's latest reporting period and evidence-check timestamp. Returned answers carry the timing and latest coverage of the whole publication, labeled separately; this does not imply every trust reports through that month.

### SEC filings (analysts and reviewers)

Analysts and reviewers see an **SEC filings** tab; viewers do not, and the API refuses them with HTTP 403. The tab lists the 501 auto-loan trusts from the SEC search of 2 December 2026 (`data/reference/trusts_auto_loan.csv`, which `deploy/Dockerfile.api` copies into the API image). Filter by lender, deal year, still filing or finished, a month the trust was filing in, or a name or SEC ID. Picking a trust reads its filings from the SEC submissions API (cached for an hour) and shows a calendar: green months have a loan filing, a small **C** marks a corrected filing (ABS-EE/A), and grey months have none. **Filed from** and **Filed to** narrow the calendar to filings SEC received between two days. A month is the smallest unit: each loan file covers one calendar month.

Picking a month shows each filing with its form, filing date, file name and size, an **Open SEC filing** link and a **Download XML** button. A correction is offered only with a loan file of its own; otherwise the card says "Corrected XML unavailable", its button is off, and the month's original filing stays downloadable. When SEC keeps an original filing's loan file in the month's 10-D instead (Santander), the card names that 10-D and links to it. The download is the loan file exactly as filed, streamed from SEC through `GET /sec-files/trusts/{cik}/filings/{accession}/xml` (`/api/...` through the proxy) and saved as, for example, `AmeriCredit-2019-3-2024-03.xml`. Nothing is stored on our side and the pipeline is not run, so analysts still do not start pipeline runs. Some months are hundreds of megabytes and take a minute or more.
