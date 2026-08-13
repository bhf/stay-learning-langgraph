#!/usr/bin/env bash
# Bring the self-hosted Langfuse v4 stack up with its keys already known, so nobody
# ever visits a signup form.
#
# One `.env` at the repo root serves both compose (--env-file) and the Python app
# (python-dotenv). One file means the keys the stack was bootstrapped with are
# definitionally the keys the SDK uses, which is the whole point of headless init.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE="$ROOT/infra/langfuse/docker-compose.yml"
ENV_FILE="$ROOT/.env"
HEALTH="http://localhost:3000/api/public/health"
PORTS=(3000 3030 5432 6379 8123 9000 9090 9091)

say() { printf '\033[0;36m%s\033[0m\n' "$*"; }
die() { printf '\033[0;31m%s\033[0m\n' "$*" >&2; exit 1; }

compose() { docker compose --env-file "$ENV_FILE" -f "$COMPOSE" "$@"; }

# ---------------------------------------------------------------------- checks

require_docker() {
  command -v docker >/dev/null || die "docker is not installed."
  if ! docker info >/dev/null 2>&1; then
    die "Cannot talk to a Docker daemon.

Context is '$(docker context show 2>/dev/null || echo unknown)'. Two things commonly
cause this, and both are one-time fixes:

  docker context use default      # if the active context points at a dead socket
  sudo usermod -aG docker \"\$USER\"  # then log out and back in

The pipeline does not need Docker. This is only for tracing, and everything runs
without it -- see 'graceful degradation' in the README."
  fi
}

check_ports() {
  local taken=()
  for port in "${PORTS[@]}"; do
    if command -v ss >/dev/null && ss -ltn "sport = :$port" 2>/dev/null | grep -q LISTEN; then
      taken+=("$port")
    fi
  done
  # Checked before pulling six images, because compose reports a bind collision as an
  # opaque error several minutes into the pull.
  [ ${#taken[@]} -eq 0 ] || die "Ports already in use: ${taken[*]}
Free them, or remap the host side in $COMPOSE (nothing outside the stack connects to
postgres, redis or clickhouse, so those host ports are safe to change)."
}

# Read one value out of the env file WITHOUT sourcing it. A .env is not a shell
# script: `LANGFUSE_INIT_ORG_NAME="Stay Learning"` is a perfectly good dotenv line and a
# syntax error in bash, and sourcing it turns a space in a display name into
# "Learning: command not found" three services before anything starts.
env_value() {
  sed -n "s/^$1=//p" "$ENV_FILE" | tail -1 | sed 's/^"\(.*\)"$/\1/'
}

verify_env() {
  ENCRYPTION_KEY="$(env_value ENCRYPTION_KEY)"
  LANGFUSE_PUBLIC_KEY="$(env_value LANGFUSE_PUBLIC_KEY)"
  LANGFUSE_SECRET_KEY="$(env_value LANGFUSE_SECRET_KEY)"
  # The single most common self-host failure: the container starts, then exits, and the
  # reason scrolls past in a wall of startup logs. Fail here instead.
  [[ "${ENCRYPTION_KEY:-}" =~ ^[0-9a-f]{64}$ ]] \
    || die "ENCRYPTION_KEY must be exactly 64 hex characters (openssl rand -hex 32)."
  [ -n "${LANGFUSE_PUBLIC_KEY:-}" ] || die "LANGFUSE_PUBLIC_KEY is not set in $ENV_FILE"
  [ -n "${LANGFUSE_SECRET_KEY:-}" ] || die "LANGFUSE_SECRET_KEY is not set in $ENV_FILE"

  # Where a password is set in one variable and consumed in another, check they agree.
  # A mismatch here surfaces as a restart loop several minutes later, with an error
  # naming the database rather than the credential.
  local pg minio
  pg="$(env_value POSTGRES_PASSWORD)"
  case "$(env_value DATABASE_URL)" in
    *":$pg@"*) ;;
    *) die "DATABASE_URL does not carry POSTGRES_PASSWORD. langfuse-web will restart-loop
with 'Applying database migrations failed', which looks like the database is down." ;;
  esac
  # Langfuse validates this with a stricter rule than RFC 5321: `dev@localhost` is a
  # real address and is rejected. The failure is another restart loop, reported as
  # "An error occurred while loading instrumentation hook" with the offending variable
  # named twenty lines earlier.
  case "$(env_value LANGFUSE_INIT_USER_EMAIL)" in
    ?*@?*.?*) ;;
    *) die "LANGFUSE_INIT_USER_EMAIL must look like name@host.tld -- Langfuse rejects
addresses without a dotted domain, and langfuse-web will restart-loop." ;;
  esac

  minio="$(env_value MINIO_ROOT_PASSWORD)"
  for var in LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY \
             LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY \
             LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY; do
    [ "$(env_value "$var")" = "$minio" ] \
      || die "$var does not match MINIO_ROOT_PASSWORD. Traces will be accepted and then
fail to persist, because the ingestion payloads go to object storage."
  done
}

# ----------------------------------------------------------------------- secrets

bootstrap_env() {
  # Refuses to run twice. Regenerating ENCRYPTION_KEY against an existing volume set
  # makes every stored secret undecryptable, and there is no way back.
  [ -f "$ENV_FILE" ] && { say "$ENV_FILE exists; leaving it alone."; return; }

  local pk="pk-lf-$(openssl rand -hex 16)"
  local sk="sk-lf-$(openssl rand -hex 16)"

  # Held in shell variables first, because two of these are needed in *two* places
  # each and generating them inline would silently produce a different value in the
  # second. See the DATABASE_URL and S3 comments below.
  local pg_pass minio_pass
  pg_pass="$(openssl rand -hex 16)"
  minio_pass="$(openssl rand -hex 16)"

  cat > "$ENV_FILE" <<EOF
# Generated by scripts/langfuse.sh on $(date -u +%FT%TZ). Never commit this file.
# Regenerating ENCRYPTION_KEY against existing volumes is unrecoverable: every secret
# Langfuse has stored becomes undecryptable.

# --- infrastructure ---------------------------------------------------------
#
# Two of these are split across a server variable and a client one, and setting only
# the server side is the failure this block exists to prevent. It does not look like a
# credential problem: langfuse-web restart-loops with "Applying database migrations
# failed", which reads like the database is unreachable.
#
#   postgres  POSTGRES_PASSWORD sets it; DATABASE_URL carries it inline
#   minio     MINIO_ROOT_PASSWORD sets it; three LANGFUSE_S3_* keys carry it
#
# ClickHouse and Redis use the same variable on both sides, so they need no pairing.
POSTGRES_PASSWORD=$pg_pass
DATABASE_URL=postgresql://postgres:$pg_pass@postgres:5432/postgres

MINIO_ROOT_PASSWORD=$minio_pass
LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=$minio_pass
LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY=$minio_pass
LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY=$minio_pass

CLICKHOUSE_PASSWORD=$(openssl rand -hex 16)
REDIS_AUTH=$(openssl rand -hex 16)
CLICKHOUSE_MEMORY_LIMIT=6g

# --- Langfuse server --------------------------------------------------------
NEXTAUTH_SECRET=$(openssl rand -base64 32)
SALT=$(openssl rand -base64 32)
# Exactly 64 hex characters. \`openssl rand -hex 32\` is 32 bytes = 64 chars.
ENCRYPTION_KEY=$(openssl rand -hex 32)
TELEMETRY_ENABLED=false

# --- headless bootstrap (first boot only, and idempotent) -------------------
# Applied once, when the database is empty. Changing these later does nothing:
# use the UI, or \`./scripts/langfuse.sh reset\`.
LANGFUSE_INIT_ORG_ID=stay-learning
LANGFUSE_INIT_ORG_NAME="Stay Learning"
LANGFUSE_INIT_PROJECT_ID=stay-learning-langgraph
LANGFUSE_INIT_PROJECT_NAME="Stay Learning (LangGraph)"
LANGFUSE_INIT_PROJECT_PUBLIC_KEY=$pk
LANGFUSE_INIT_PROJECT_SECRET_KEY=$sk
LANGFUSE_INIT_USER_EMAIL=${LANGFUSE_USER_EMAIL:-dev@example.com}
LANGFUSE_INIT_USER_NAME="Local Dev"
LANGFUSE_INIT_USER_PASSWORD=$(openssl rand -hex 12)

# --- what the SDK reads -----------------------------------------------------
# The same keys the stack was bootstrapped with, which is why they are in one file.
# LANGFUSE_BASE_URL is canonical in v4; LANGFUSE_HOST still works but is deprecated.
LANGFUSE_PUBLIC_KEY=$pk
LANGFUSE_SECRET_KEY=$sk
LANGFUSE_BASE_URL=http://localhost:3000
LANGFUSE_TRACING_ENABLED=true
EOF
  chmod 600 "$ENV_FILE"
  say "Wrote $ENV_FILE with fresh secrets."
}

# ---------------------------------------------------------------------- commands

cmd_up() {
  require_docker
  bootstrap_env
  verify_env
  check_ports

  say "Starting Langfuse. First boot runs ClickHouse migrations and takes 3-5 minutes."
  compose up -d

  printf 'waiting for %s ' "$HEALTH"
  for _ in $(seq 1 120); do
    if curl -fsS "$HEALTH" >/dev/null 2>&1; then
      printf '\n'
      say "Langfuse is up: $(env_value LANGFUSE_BASE_URL)"
      say "  sign in as $(env_value LANGFUSE_INIT_USER_EMAIL) (password is in $ENV_FILE)"
      say "  the pipeline needs nothing further; the keys are already in $ENV_FILE"
      return 0
    fi
    printf '.'
    sleep 5
  done
  printf '\n'
  die "Still not healthy after 10 minutes. Look at:  ./scripts/langfuse.sh logs"
}

cmd_down() {
  require_docker
  # Never -v. Only `reset` destroys volumes, and it asks first.
  compose down
  say "Stopped. Traces and keys are kept; ./scripts/langfuse.sh up brings them back."
}

cmd_status() {
  require_docker
  compose ps
  if curl -fsS "$HEALTH" >/dev/null 2>&1; then
    say "health: ok"
  else
    say "health: not responding on $HEALTH"
  fi
}

cmd_logs() {
  require_docker
  compose logs -f --tail=100 "${1:-}"
}

cmd_reset() {
  require_docker
  # The one command here that cannot be undone, so it is interactive on purpose. It
  # deletes .env in the same breath as the volumes: keys that no longer match the
  # database they were minted against are worse than no keys.
  printf 'This destroys every trace, score, dataset and API key, and deletes %s.\n' "$ENV_FILE"
  read -r -p 'Type the word reset to continue: ' reply
  [ "$reply" = "reset" ] || die "Cancelled."
  compose down -v
  rm -f "$ENV_FILE"
  say "Gone. ./scripts/langfuse.sh up starts fresh."
}

case "${1:-}" in
  up)     cmd_up ;;
  down)   cmd_down ;;
  status) cmd_status ;;
  logs)   shift; cmd_logs "${1:-}" ;;
  reset)  cmd_reset ;;
  *)      die "usage: $0 {up|down|status|logs [service]|reset}" ;;
esac
