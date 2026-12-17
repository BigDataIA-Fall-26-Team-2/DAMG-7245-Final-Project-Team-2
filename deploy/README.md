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

The daily timer uses `/opt/read-the-loans` and requires a `pipeline` service.
Adding that service and its SEC contact configuration is tracked in #57.
