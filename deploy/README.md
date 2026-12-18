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

## Tag-triggered EC2 rollout

The publication workflow passes both image digests to the `ReadTheLoansDeploy`
Systems Manager command document. The host retrieves its API configuration using
its instance profile and runs Compose with the two pinned images. Configure the
following once before enabling the deploy job.

1. Use the existing Docker Hub read-only login under the root account on EC2.
   Install AWS CLI v2 on EC2. Verify the host identity with
   `sudo aws sts get-caller-identity`. It should be the EC2 instance role.
2. As an AWS administrator, place the complete production API env file in
   the Secrets Manager plaintext secret `read-the-loans/production/api-env`
   in `us-east-1`. Use `deploy/api.env.example` as the starting point.
   Include the team's SEC contact and the Anthropic key. Give the instance
   role `secretsmanager:GetSecretValue` on that secret's exact ARN. If using
   a customer-managed key, grant scoped `kms:Decrypt` for that key.
3. Copy `compose.yaml` and `deploy/rollout.sh` from the reviewed revision
   to `/opt/read-the-loans/compose.yaml` and
   `/opt/read-the-loans/rollout.sh`. Keep them root-owned and make the script
   executable with mode 0750. Register `deploy/ssm-deploy.yaml` as a
   Systems Manager Command document named `ReadTheLoansDeploy` in
   `us-east-1`.
4. Configure GitHub's AWS OIDC provider and deploy role. In the role trust
   policy require audience `sts.amazonaws.com` and subject
   `repo:BigDataIA-Fall-26-Team-2/DAMG-7245-Final-Project-Team-2:environment:production`.
   Give the deploy role `ssm:SendCommand` only on the custom document and
   the EC2 instance ARN, and `ssm:ListCommandInvocations` on `*` for polling.
   Restrict the GitHub `production` environment to version tags. Set
   repository variables `RTL_EC2_DEPLOY_ROLE_ARN`, `RTL_EC2_INSTANCE_ID`
   and, when ready, `RTL_EC2_DEPLOY_ENABLED=true`.
5. At go-live, point `app.readtheloans.me` to the EC2 endpoint and allow
   public HTTP and HTTPS for Caddy. After the rollout, verify
   `https://app.readtheloans.me/api/health` and sign in with each demo role.

The host writes a root-only release configuration and keeps a `current` symlink
to the last healthy deployment. After the first successful rollout, `.env` points
to `current/compose.env`, which selects `current/api.env`. Run normal Compose
commands from `/opt/read-the-loans` with the deployment user's permissions.
An existing manual `.env` is backed up as a root-only `.env.before-rollout.*`
file before it is replaced.

Set `DOCKERHUB_REPOSITORY` to `nandavarapus/read-the-loans`. The command
document and rollout script only accept digests from this repository.

A failed replacement attempts to restore the
previous deployment. A failed initial deployment removes the containers and
preserves named volumes. The GitHub job reports the SSM command ID and status.

## Web and API logs in CloudWatch

To opt in on EC2, create the log groups `/read-the-loans/production/web` and
`/read-the-loans/production/api` in `us-east-1` and set retention to 14 days.
Grant the EC2 instance role `logs:CreateLogStream` and `logs:PutLogEvents` on
these groups' log streams only. For account `396608783247`, the two resources
are:

```text
arn:aws:logs:us-east-1:396608783247:log-group:/read-the-loans/production/web:log-stream:*
arn:aws:logs:us-east-1:396608783247:log-group:/read-the-loans/production/api:log-stream:*
```

After those prerequisites, stage the service entries in
`deploy/compose.cloudwatch.yaml` in `/opt/read-the-loans/compose.override.yaml`.
If the host already has an override, back it up and merge the two `logging`
entries into its existing `services` mapping so the pipeline scratch mount
remains configured. Run `sudo docker compose config --quiet` from the deployment
directory. The next rollout recreates web and API with the logging driver.
If the new log driver prevents the rollout, restore the previous override and
re-run the rollout. Docker uses the instance profile and a separate
stream per container. The bounded non-blocking buffer can drop logs if it fills.
This ships existing container stdout and stderr. The web service ships Caddy
operational logs and the API ships its process logs.

After rollout, verify that both groups have fresh streams. Load the public app
and call `/api/health`, then look for an API request and fresh container startup
logs. Check the daemon journal if delivery fails. The pipeline alarm and timers
use their existing configuration.

Local Compose uses its default driver. To validate only the production
configuration without sending logs to AWS:

```sh
docker compose -f compose.yaml -f deploy/compose.cloudwatch.yaml config --quiet
```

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
   The service uses this local image. The timer runs plain `docker compose` in
   `/opt/read-the-loans`. For tag-triggered deployments, finish the first web and API
   rollout so the generated `.env` points to the active release. For manual
   deployments, use the `.env` and API env file from the web app setup above.
4. Run it once by hand through systemd and read the log:

   ```sh
   sudo cp deploy/systemd/read-the-loans-daily.* /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl start read-the-loans-daily.service
   journalctl -u read-the-loans-daily.service
   ```

   After verifying the run and its S3 output, enable the timer with
   `sudo systemctl enable --now read-the-loans-daily.timer`.

The disk needs room for the files (about 6.5 GB) plus 15 GB free, because downloads stop
below that (`RTL_MIN_FREE_DISK_GB`). The files live in the Docker volumes `pipeline-raw`,
`pipeline-curated` and `pipeline-state`. They can be deleted at any time: the next run
downloads them from S3 again.

### Evidence publication for #57

Deploy the updated API reader before enabling this publisher. Under
`curated/evidence/`, grant readers GetObject for `current.txt` and
`runs/*` as well as the legacy pair. Allow ListBucket so a missing pointer
returns NoSuchKey during migration. AccessDenied stops startup. Give the
publisher write access to the new keys. Verify these permissions before rollout.

Both readers resolve current.txt once, then read both files under the same
content digest. Only a missing pointer selects the original flat files.
After migration the flat files stay at their old version. External readers
must follow current.txt too. Retain active and recently referenced generations
for in-flight readers. Failed uploads may leave unreferenced objects.
The pointer covers only the evidence pair, not the rest of the pipeline.

### Intraday EDGAR updates

The intraday service checks recent filing metadata for the configured trust cohort
every 15 minutes. It uses the SEC's
[EDGAR Submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
and the pipeline's existing SEC user agent and request pacing. A new report, loan
filing, or amendment queues the existing validation and S3 publication path. An
unchanged check after initial reconciliation leaves the pipeline and API alone.
The first check records a baseline without notifying on historical filings. The
dashboard inbox displays detected filings and identifies evidence ready only when
the loaded API snapshot contains the corresponding filing accession. Check the
pipeline disk-space prerequisites above before the first run. The production
16 GiB root device may need more working space or a dedicated data volume.

Prepare the pipeline image, environment, and S3 access described above. Deploy
the updated Compose and application before enabling the watcher. On EC2, install
the units and create a directory writable by the application containers:

```sh
sudo install -d -o 10001 -g 10001 -m 0750 /opt/read-the-loans/edgar-watch
sudo install -m 0644 deploy/systemd/read-the-loans-edgar.service deploy/systemd/read-the-loans-edgar.timer deploy/systemd/read-the-loans-edgar.path /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start read-the-loans-edgar.service
sudo journalctl -u read-the-loans-edgar.service -n 100 --no-pager
```

After verifying the first check and publication, enable only the 15-minute
schedule if it is off:

```sh
sudo systemctl enable --now read-the-loans-edgar.timer
```

For an existing host, stage the reviewed `compose.yaml` before the web and API
rollout. The rollout must recreate the API container with the writable
`edgar-watch` bind mount. Once the release is healthy, run from the reviewed
checkout:

```sh
sudo bash deploy/enable-edgar-refresh.sh
systemctl is-active read-the-loans-edgar.path read-the-loans-edgar.timer
systemctl is-active read-the-loans-daily.timer
```

The setup script verifies the running API mount and write access before enabling
the path trigger and creating the availability marker. The path invokes the same
locked service as the 15-minute timer. The setup script leaves both timer states
alone. The last status command should report `inactive` for a host that runs only
intraday checks. If both schedules are ever used, install the updated daily unit
first so both services use the same host lock for publication.

To verify manual refresh, sign in as an Analyst and select **Data status →
Refresh** between scheduled runs. Check that the next service invocation begins
before the scheduled time and that the dashboard updates **Checked against SEC**
after a clean check. Reviewers and Viewers cannot queue a check.

To turn off manual requests and dashboard watcher status, remove
`edgar-watch/enabled` and disable the EDGAR path unit. Disable the EDGAR timer
separately to stop scheduled checks. The rolling filing history is separate
from the S3 evidence publication and remains in `edgar-watch/watch.json`. The
watcher logs failures immediately and triggers its CloudWatch failure hook on
the third consecutive failed check. A successful cycle resets the count.

While the watcher is enabled, each clean check (every trust answered and nothing
left to publish) also counts as the API's freshness check. Unchanged evidence then
stays current without the daily run. The dashboard shows stale data when
neither the pipeline nor the watcher has completed a clean check for 24 hours.
