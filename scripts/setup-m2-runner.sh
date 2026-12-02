#!/usr/bin/env bash
# setup-m2-runner.sh --repo lioilsources/<App> [--host m2.local] [--dry-run]
#
# Registers a self-hosted GitHub Actions runner for one repo on the M2 Mac and runs it
# as a launchd service. Run it from the MacBook (needs `gh` logged in and `ssh <host>`).
# Personal-account repos cannot share an org runner, so every app gets its own instance:
#
#   <root>/<RepoName>/     name m2-ios-<RepoName>, labels self-hosted,macOS,ARM64,m2-ios
#
# The runner binaries are copied from the existing Doodlebugs install on the M2 (same
# version, nothing is downloaded). That install and its service are only read, never
# changed. Idempotent: an already registered instance is only checked and (re)started.
#
# The registration token is fetched only when a registration is needed, travels over
# ssh stdin and reaches config.sh as ACTIONS_RUNNER_INPUT_TOKEN — never argv, a file
# or the log. Then point the repo's iOS release at it:
#   gh variable set IOS_RUNNER --repo lioilsources/<App> --body '["self-hosted","m2-ios"]'
set -euo pipefail

HOST=m2.local
SRC=/Volumes/Unity_Storage/actions-runner      # existing m2-unity install (read only)
ROOT=/Volumes/Unity_Storage/actions-runners     # new instances live only under here
LABEL=m2-ios
REPO=""; DRY=""
while [ $# -gt 0 ]; do
  case $1 in
    --repo) REPO=$2; shift ;;
    --host) HOST=$2; shift ;;
    --dry-run) DRY=1 ;;
    -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "usage: $0 --repo owner/name" >&2; exit 2; }
NAME=${REPO#*/}
RUNNER=m2-ios-$NAME
DIR=$ROOT/$NAME

gh api "repos/$REPO" --jq .full_name >/dev/null
REMOTE_ID=$(gh api "repos/$REPO/actions/runners" --paginate \
  --jq ".runners[] | select(.name == \"$RUNNER\") | .id" | head -1)

# Remote half. Arguments: mode (check|register) src root dir name url labels.
# Prints "state=<configured|empty|foreign>" in check mode.
read -r -d '' REMOTE <<'SH' || true
set -euo pipefail
MODE=$1 SRC=$2 ROOT=$3 DIR=$4 NAME=$5 URL=$6 LABELS=$7
case "$DIR" in "$ROOT"/?*) ;; *) echo "refusing: $DIR is outside $ROOT" >&2; exit 1 ;; esac
if [ "$MODE" = check ]; then
  if [ -f "$DIR/.runner" ]; then
    if grep -q "\"gitHubUrl\": \"$URL\"" "$DIR/.runner" && grep -q "\"agentName\": \"$NAME\"" "$DIR/.runner"; then
      echo state=configured
    else echo state=foreign; fi
  else echo state=empty; fi
  exit 0
fi
if [ "$MODE" = register ]; then
  IFS= read -r ACTIONS_RUNNER_INPUT_TOKEN
  export ACTIONS_RUNNER_INPUT_TOKEN
  [ -n "$ACTIONS_RUNNER_INPUT_TOKEN" ] || { echo "no registration token on stdin" >&2; exit 1; }
  VER=$("$SRC/bin/Runner.Listener" --version)
  [ -d "$SRC/bin.$VER" ] && [ -d "$SRC/externals.$VER" ] || { echo "no bin.$VER/externals.$VER in $SRC" >&2; exit 1; }
  mkdir -p "$DIR"
  cd "$DIR"
  # Same layout as the runner's own updater: versioned dirs + bin/externals symlinks.
  [ -d "bin.$VER" ] || cp -cR "$SRC/bin.$VER" "bin.$VER"
  [ -d "externals.$VER" ] || cp -cR "$SRC/externals.$VER" "externals.$VER"
  ln -sfn "$DIR/bin.$VER" bin
  ln -sfn "$DIR/externals.$VER" externals
  for f in config.sh env.sh run.sh run-helper.sh.template run-helper.cmd.template safe_sleep.sh; do
    [ -e "$f" ] || cp "$SRC/$f" "$f"
  done
  # Job environment (.env/.path are written by env.sh from the current shell). A plain ssh
  # shell lacks Homebrew, and CocoaPods needs a UTF-8 locale.
  export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
  export PATH=/opt/homebrew/opt/ruby/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
  ./config.sh --unattended --url "$URL" --name "$NAME" --labels "$LABELS" \
    --work _work --replace
  unset ACTIONS_RUNNER_INPUT_TOKEN
fi
cd "$DIR"
# Default Xcode for jobs: the machine's current one, frozen into .env so a later
# xcode-select change does not move the apps. vars.IOS_DEVELOPER_DIR overrides it per repo.
RESTART=""
if ! grep -q '^DEVELOPER_DIR=' .env 2>/dev/null; then
  echo "DEVELOPER_DIR=$(xcode-select -p)" >> .env; RESTART=1
fi
grep '^DEVELOPER_DIR=' .env
[ -x svc.sh ] || { echo "svc.sh missing in $DIR (config.sh did not finish)" >&2; exit 1; }
PLIST=$(cat .service 2>/dev/null || true)
if [ -z "$PLIST" ] || [ ! -f "$PLIST" ]; then ./svc.sh install; fi
[ -z "$RESTART" ] || ./svc.sh stop >/dev/null 2>&1 || true
./svc.sh start >/dev/null 2>&1 || true
sleep 3
./svc.sh status | grep -E 'Started|Stopped|not installed' || ./svc.sh status
SH

remote() {  # remote <mode> — stdin is forwarded
  ssh -o BatchMode=yes "$HOST" "bash -c $(printf '%q' "$REMOTE") _ $(printf '%q ' \
    "$1" "$SRC" "$ROOT" "$DIR" "$RUNNER" "https://github.com/$REPO" "$LABEL")"
}

STATE=$(remote check </dev/null | sed -n 's/^state=//p')
echo "== $REPO → $HOST:$DIR ($RUNNER); local: $STATE, GitHub: ${REMOTE_ID:+registered #$REMOTE_ID}${REMOTE_ID:-not registered}"
if [ "$STATE" = foreign ]; then
  echo "$DIR holds a different runner registration; not touching it." >&2; exit 1
fi
if [ -n "$DRY" ]; then echo "(dry run, nothing changed)"; exit 0; fi

if [ "$STATE" = configured ] && [ -n "$REMOTE_ID" ]; then
  remote service </dev/null
elif [ "$STATE" = configured ]; then
  echo "$DIR is configured but GitHub no longer lists $RUNNER. Remove it on the M2 first:" >&2
  echo "  (cd $DIR && ./svc.sh uninstall && ./config.sh remove --token <removal token>)" >&2
  exit 1
else
  # Registration token: valid 1 h, only ever held in this variable and on ssh stdin.
  TOKEN=$(gh api -X POST "repos/$REPO/actions/runners/registration-token" --jq .token)
  printf '%s\n' "$TOKEN" | remote register
  unset TOKEN
fi

gh api "repos/$REPO/actions/runners" --paginate \
  --jq ".runners[] | select(.name == \"$RUNNER\") | \"GitHub: \(.name) \(.status) busy=\(.busy) labels=\([.labels[].name] | join(\",\"))\""
echo "Next: gh variable set IOS_RUNNER --repo $REPO --body '[\"self-hosted\",\"$LABEL\"]'"
