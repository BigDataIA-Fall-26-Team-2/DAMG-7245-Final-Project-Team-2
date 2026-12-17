# Run the web app on EC2

Install Docker Engine and the Compose plugin. Allow inbound HTTPS and HTTP for
Caddy certificate issuance and redirects. The API listens on the Compose network.
Use an EC2 instance profile for S3 and Athena. If the API uses IMDSv2 over Docker's
bridge network, configure the instance metadata response hop limit for containers
and verify that the API can use its scoped role.

1. From `/opt/read-the-loans`, copy `deploy/api.env.example` to `deploy/api.env`
   and restrict it to the deployment user (`chmod 600 deploy/api.env`). Set
   `RTL_REPORT_CACHE_BUCKET` and `RTL_SEC_USER_AGENT` from the GitHub repository
   variables. Copy the actual SEC contact value before deploying. The instance
   role needs read and write access to the report preview cache prefix. Supply
   `ANTHROPIC_API_KEY` through runtime secret provisioning to enable Ask the Data.
   GitHub's image publishing job does not copy these settings to the host.
2. Copy `deploy/compose.env.example` to `.env` and set both image digest references.
3. Point the app hostname to the EC2 endpoint and run:

   ```sh
   docker compose config --quiet
   docker compose pull
   docker compose up -d --wait
   curl -fsS https://app.readtheloans.me/api/health
   ```

Compose uses the project name `read-the-loans`. Keep that name across releases. The
`memo-data` volume contains the SQLite database. Container replacement preserves
this volume. Keep a separate database backup for host or disk loss. Take backups
with SQLite's backup API so the copy is consistent even while the API is running:

```sh
umask 077
docker compose exec -T api python -c 'import os, sqlite3; os.umask(0o077); source=sqlite3.connect(os.environ["RTL_MEMO_DB"]); backup=sqlite3.connect("/tmp/rtl-memo-backup.sqlite3"); source.backup(backup); backup.close(); source.close()'
docker compose cp api:/tmp/rtl-memo-backup.sqlite3 ./rtl-memo-backup.sqlite3
chmod 600 ./rtl-memo-backup.sqlite3
```

To build locally, export the two image names and `VITE_CLERK_PUBLISHABLE_KEY`,
then run `docker compose -f compose.yaml -f compose.build.yaml build`.
The frontend publishable key is a build input. Runtime secrets belong in the API
environment file or host secret management with restricted access.

## Daily data pipeline

The `pipeline` service in `compose.yaml` runs the daily job (#57). `docker compose up`
does not start it. The systemd timer in `deploy/systemd/` starts it every day at 6 AM
New York time from `/opt/read-the-loans`.

Each run does three things:

1. **Pull.** It downloads the pipeline's files from
   `s3://lantern-team2-dvc-fall-2026/final-project/`. A new machine gets everything; after
   that, only files that changed in S3 are downloaded. The files are the state, the
   compressed loan files, the servicer reports, the loan Parquet and the evidence.
2. **Run.** It asks SEC for new filings and downloads, converts and checks them. Then it
   checks every month again.
3. **Publish.** This happens only when the run had no problem. It uploads the changed
   files, and S3 checks each one against its SHA-256. The two evidence files go last.
   systemd then restarts the API, which loads the new evidence from S3. After a run with a
   problem, nothing is uploaded and the app keeps the last good results.

Set-up on the server:

1. Copy `deploy/pipeline.env.example` to `deploy/pipeline.env` (`chmod 600`). Put the
   team's real SEC contact in `RTL_SEC_USER_AGENT`. On a machine with 4 GB of memory, set
   `RTL_PIPELINE_WORKERS=2`.
2. The instance role needs to list, read and write `final-project/` in the bucket. The
   container uses the instance role through IMDSv2, so it needs the same hop limit as the API.
3. Build the image once from a clone of the repository (any folder on the server):
   `docker build -f deploy/Dockerfile.pipeline -t read-the-loans-pipeline:local .`.
   The service then uses this image. A published image can be used instead by setting
   `RTL_PIPELINE_IMAGE` in `.env`. The timer runs plain `docker compose` in
   `/opt/read-the-loans`, and compose reads the whole file for every command, so that
   folder needs the `.env` with both image names and the API env file (web app steps 1
   and 2 at the top of this file).
4. Run it once by hand through systemd and read the log:

   ```sh
   sudo cp deploy/systemd/read-the-loans-daily.* /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl start read-the-loans-daily.service
   journalctl -u read-the-loans-daily.service
   sudo systemctl enable --now read-the-loans-daily.timer
   ```

The disk needs room for the files (about 6.5 GB) plus 15 GB free, because downloads stop
below that (`RTL_MIN_FREE_DISK_GB`). The files live in the Docker volumes `pipeline-raw`,
`pipeline-curated` and `pipeline-state`. They can be deleted at any time: the next run
downloads them from S3 again.
