#!/usr/bin/env bash
set -euo pipefail
umask 077
export DOCKER_CONFIG=/root/.docker
app=/opt/read-the-loans
image_pattern='^nandavarapus/read-the-loans@sha256:[0-9a-f]{64}$'
if [[ $# -ne 2 || ! $1 =~ $image_pattern || ! $2 =~ $image_pattern ]]; then
  echo "Expected two Read the Loans image digests." >&2
  exit 1
fi

cd "$app"
exec 9> rollout.lock
flock -n 9

mkdir -p releases
release=$(mktemp -d "$app/releases/release.XXXXXXXX")
trap 'rm -f -- current.next .env.next; rm -rf -- "$release"' EXIT
printf 'RTL_WEB_IMAGE=%s\nRTL_API_IMAGE=%s\nRTL_API_ENV_FILE=%s/current/api.env\n' \
  "$1" "$2" "$app" > "$release/compose.env"
aws secretsmanager get-secret-value --region us-east-1 \
  --secret-id read-the-loans/production/api-env --query SecretString --output text > "$release/api.env"
if ! grep -q '^CLERK_ISSUER=.' "$release/api.env" ||
   ! grep -q '^CLERK_AUTHORIZED_PARTIES=.' "$release/api.env"; then
  echo "The production API secret is missing Clerk runtime settings." >&2
  exit 1
fi

compose() {
  local config_dir=$1
  shift
  RTL_API_ENV_FILE="$config_dir/api.env" docker compose --env-file "$config_dir/compose.env" "$@"
}

if ! compose "$release" config --quiet >/dev/null 2>&1; then
  echo "Compose rejected the release configuration." >&2
  exit 1
fi
previous=$(readlink current || true)
ln -sfn "$release" current.next
if [[ $(readlink .env || true) != current/compose.env ]]; then
  if [[ -e .env || -L .env ]]; then
    if [[ ! -f .env ]]; then
      echo "Existing .env must be a regular file or link to a regular file." >&2
      exit 1
    fi
    backup=$(mktemp "$app/.env.before-rollout.XXXXXXXX")
    install -m 0600 .env "$backup"
    echo "Saved the previous Compose environment to $backup."
  fi
  ln -sfn current/compose.env .env.next
fi
# A manual installation has no current link. Refuse to replace running
# services unless their original Compose configuration is usable.
manual=false
if [[ ! -L current ]]; then
  running=$(compose "$release" ps --status running --services)
  if [[ -n "$running" ]]; then
    if [[ ! -f .env ]] || ! docker compose --env-file .env config --quiet; then
      echo "Cannot restore the existing deployment. Check the original .env." >&2
      exit 1
    fi
    manual=true
  fi
fi
compose "$release" pull
if ! compose "$release" up -d --wait --wait-timeout 120; then
  echo "Release did not become healthy. Restoring the previous state." >&2
  if [[ -L current ]]; then
    compose "$app/current" up -d --wait --wait-timeout 120
  elif "$manual"; then
    # .env is only switched after a healthy rollout.
    docker compose --env-file .env up -d --wait --wait-timeout 120
  else
    compose "$release" down
  fi
  exit 1
fi

mv -Tf current.next current
trap - EXIT
if [[ -L .env.next ]]; then
  mv -Tf .env.next .env
fi
if [[ "$previous" == "$app"/releases/release.* && "$previous" != "$release" ]]; then
  rm -rf -- "$previous"
fi
echo "Web and API rollout completed."
