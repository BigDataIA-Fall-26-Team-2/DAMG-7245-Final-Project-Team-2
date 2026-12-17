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

Before the first automated rollout, keep the running manual deployment's
original .env, API env file and pinned images available. The script validates
that configuration before replacing running services and uses it to restart
them if the first health check fails. Test the restored service after any failure.
