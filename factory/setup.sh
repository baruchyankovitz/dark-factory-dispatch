#!/usr/bin/env bash
# Stand up one fresh factory run.
#
#   factory/setup.sh <workspace> <run-name> [track]
#
# <workspace> holds the event kit checkout (tlv-buildathon-2026/). The run gets:
#   <workspace>/band-work/<run>/hub.git        the shared result repository (bare), with the
#                                              ownership hook as its pre-receive hook
#   <workspace>/band-work/<run>/seats/<seat>/  each seat's own clone and working directory
#   <workspace>/band-work/<run>/checks/        harness output folders
#   <workspace>/band-work/<run>/DISPATCH-*.txt the human messages, filled in
# Every run is fresh: a new hub, new clones, no memory carried over.
set -euo pipefail

WS=$(cd "${1:?workspace}" && pwd)
RUN=${2:?run name, e.g. r01}
TRACK=${3:-dispatch}
KITDIR=$(cd "$(dirname "$0")/.." && pwd)
EVENT="$WS/tlv-buildathon-2026"
OUT="$WS/band-work/$RUN"
SEATS=(architect implementer verifier optimizer)
CLAUDE_SEATS=(architect implementer verifier optimizer)

[ -d "$EVENT/challenges/$TRACK" ] || { echo "no $EVENT/challenges/$TRACK"; exit 1; }
[ ! -e "$OUT" ] || { echo "$OUT exists: every run starts fresh, pick a new name"; exit 1; }

# Preflight. Isolated harness runs build the harness runner image and every stage image
# inside Docker, which reaches Docker Hub, Debian, Alpine and PyPI. Fail here, before any
# room starts, rather than hours into a stage. Building the runner image also warms the
# cache, so the seats' isolated runs do not rebuild it. Skip with FACTORY_SKIP_PREFLIGHT=1.
if [ "${FACTORY_SKIP_PREFLIGHT:-0}" != 1 ]; then
  docker info >/dev/null 2>&1 || {
    echo "preflight: Docker is not running (colima start --dns 1.1.1.1 --dns 8.8.8.8)"; exit 1; }
  for image in python:3.12-slim python:3.12-alpine; do
    docker pull -q "$image" >/dev/null 2>&1 || {
      echo "preflight: cannot pull $image from Docker Hub (registry-1.docker.io)"; exit 1; }
  done
  docker run --rm python:3.12-slim python -c '
import sys, urllib.error, urllib.request
# HTTPS only: a filter that answers with its own block page fails certificate checks.
# The Debian probe also reads the body, since apt needs the real archive.
bad = []
for url in sys.argv[1:]:
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            if url.endswith("/Release") and not r.read(64).startswith(b"Origin: Debian"):
                bad.append(f"{url} (answered, but not with the Debian archive)")
    except urllib.error.HTTPError:
        pass                      # the real host answered over verified TLS: reachable
    except Exception as e:        # DNS failure, block page, refused, timeout
        bad.append(f"{url} ({e})")
if bad:
    sys.exit("preflight: unreachable from inside Docker:\n  " + "\n  ".join(bad))
' https://deb.debian.org/debian/dists/stable/Release \
    https://dl-cdn.alpinelinux.org/alpine/ \
    https://pypi.org/simple/pip/ \
    https://files.pythonhosted.org/ || exit 1
  docker build -q -t df-harness-runner -f "$EVENT/harness/Dockerfile" "$EVENT/harness" >/dev/null || {
    echo "preflight: the harness runner image does not build (see: docker build -t df-harness-runner -f $EVENT/harness/Dockerfile $EVENT/harness)"; exit 1; }
  echo "preflight: Docker, its network and the harness runner image are ready"
fi

mkdir -p "$OUT/seats" "$OUT/checks"

# The shared repository and its ownership rules.
git init -q --bare -b main "$OUT/hub.git"
cat > "$OUT/hub.git/hooks/pre-receive" <<EOF
#!/bin/sh
exec python3 "$KITDIR/factory/ownership.py"
EOF
chmod +x "$OUT/hub.git/hooks/pre-receive"

# The operator's set-up commit: nothing the band builds, only the repository's first commit.
SETUP=$(mktemp -d)
git -C "$SETUP" init -q -b main
printf '# Work in progress\n\nThis repository is written by the band. README and FACTORY.md follow after the run.\n' > "$SETUP/README.md"
printf '__pycache__/\n*.pyc\nnode_modules/\n.pytest_cache/\n.claude/\n' > "$SETUP/.gitignore"
git -C "$SETUP" add -A
git -C "$SETUP" -c user.name=operator -c user.email=operator@factory.local commit -q -m "operator: empty result repository"
git -C "$SETUP" push -q "$OUT/hub.git" main 2>/dev/null || git -C "$SETUP" push -q "$OUT/hub.git" main
git -C "$OUT/hub.git" rev-parse -q --verify main >/dev/null || { echo "set-up push failed"; exit 1; }
rm -rf "$SETUP"

CLOSED="$EVENT/challenges/$TRACK/test"
for t in "$EVENT"/challenges/*/test; do [ "$t" = "$CLOSED" ] || CLOSED="$CLOSED:$t"; done

for seat in "${SEATS[@]}"; do
  dir="$OUT/seats/$seat"
  git clone -q "$OUT/hub.git" "$dir"
  git -C "$dir" config user.name "$seat"
  git -C "$dir" config user.email "$seat@factory.local"
  git -C "$dir" config pull.rebase true
done

for seat in "${CLAUDE_SEATS[@]}"; do
  dir="$OUT/seats/$seat"
  mkdir -p "$dir/.claude"
  cat > "$dir/.claude/settings.json" <<EOF
{
  "env": {
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "BASH_DEFAULT_TIMEOUT_MS": "600000",
    "BASH_MAX_TIMEOUT_MS": "3600000",
    "FACTORY_CLOSED": "$CLOSED",
    "FACTORY_SECRETS": "$HOME/.config/factory:$WS/band-work/seat-config:$WS/band-work/seat-config-practice",
    "FACTORY_SPECS": "$EVENT/challenges/$TRACK/spec",
    "FACTORY_HUB": "$OUT/hub.git",
    "FACTORY_SEAT": "$seat"
  },
  "hooks": {
    "PreToolUse": [
      {"matcher": "Read|Grep|Glob|Bash|NotebookRead",
       "hooks": [{"type": "command", "command": "python3 $KITDIR/factory/guard.py"}]}
    ]
  }
}
EOF
done

# The verifier runs Claude Code on DeepSeek, through DeepSeek's Anthropic-compatible API: a
# different model checks the code, as the kickoff advised, and the verifier's many tool calls
# stay off the Claude subscription. The harness stays Claude Code, so the guard and the
# usage logs work as for every other seat. The key is read by apiKeyHelper from a file
# outside the kit; it never enters the seat's environment, and the guard refuses that path.
#   FACTORY_VERIFIER_PROVIDER=deepseek|claude   default: deepseek when the key file exists
DEEPSEEK_KEY="$HOME/.config/factory/deepseek-api-key"
VERIFIER_MODEL=${FACTORY_VERIFIER_MODEL:-deepseek-v4-pro}
if [ -f "$DEEPSEEK_KEY" ]; then default_provider=deepseek; else default_provider=claude; fi
VERIFIER_PROVIDER=${FACTORY_VERIFIER_PROVIDER:-$default_provider}
if [ "$VERIFIER_PROVIDER" = deepseek ]; then
  [ -s "$DEEPSEEK_KEY" ] || { echo "verifier on DeepSeek: put the API key in $DEEPSEEK_KEY (chmod 600)"; exit 1; }
  python3 - "$OUT/seats/verifier/.claude/settings.json" "$DEEPSEEK_KEY" "$VERIFIER_MODEL" <<'PY'
import json, sys
path, key, model = sys.argv[1:4]
s = json.load(open(path))
s["apiKeyHelper"] = f"cat '{key}'"
s["env"].update({
    "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
    "ANTHROPIC_MODEL": model,
    "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
    "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-flash",
    "CLAUDE_CODE_SUBAGENT_MODEL": "deepseek-flash",
    "API_TIMEOUT_MS": "600000",
})
json.dump(s, open(path, "w"), indent=2)
PY
  echo "verifier: Claude Code on DeepSeek ($VERIFIER_MODEL). Check it once before a stage:"
  echo "  cd $OUT/seats/verifier && CLAUDE_CONFIG_DIR=$WS/band-work/seat-config claude -p 'Reply with one word: ready'"
  echo "  and see the request appear in the DeepSeek platform's usage page."
else
  echo "verifier: Claude Code on the Claude subscription. Set its mandate's Model: line to match."
fi

# The Sonnet seats can run on an Anthropic API key instead of the Claude subscription, so a
# stage never stops at the subscription's five-hour limit. The key is read by apiKeyHelper
# from a file outside the kit, as for the verifier.
#   FACTORY_SONNET_AUTH=api|subscription   default: api when the key file exists
ANTHROPIC_KEY="$HOME/.config/factory/anthropic-api-key"
if [ -f "$ANTHROPIC_KEY" ]; then default_auth=api; else default_auth=subscription; fi
SONNET_AUTH=${FACTORY_SONNET_AUTH:-$default_auth}
if [ "$SONNET_AUTH" = api ]; then
  [ -s "$ANTHROPIC_KEY" ] || { echo "Sonnet seats on the API: put the key in $ANTHROPIC_KEY (chmod 600)"; exit 1; }
  for seat in architect implementer optimizer; do
    python3 - "$OUT/seats/$seat/.claude/settings.json" "$ANTHROPIC_KEY" <<'PY'
import json, sys
path, key = sys.argv[1:3]
s = json.load(open(path))
s["apiKeyHelper"] = f"cat '{key}'"
json.dump(s, open(path, "w"), indent=2)
PY
  done
  echo "architect, implementer, optimizer: Claude Code on the Anthropic API key"
else
  echo "architect, implementer, optimizer: Claude Code on the Claude subscription (five-hour limit applies)"
fi

if [ -f "$EVENT/challenges/$TRACK/test/world.py" ]; then  # the guard closes test/; the simulator is meant for seats
  mkdir -p "$OUT/sim" && cp "$EVENT/challenges/$TRACK/test/world.py" "$OUT/sim/world.py"
fi

render() {  # $1 = scope sentence, $2 = output file
  sed -e "s#<WORKSPACE>#$WS#g" -e "s#<RUN>#$OUT#g" -e "s#<KIT>#$KITDIR#g" -e "s#<TRACK>#$TRACK#g" \
      -e "s#<SCOPE>#$1#" -e "s#<SPECS>#$3#" "$KITDIR/DISPATCH.md" \
    | sed -n '/^-----BEGIN-----$/,/^-----END-----$/p' | sed '1d;$d' > "$OUT/DISPATCH.tmp"
  if [ -f "$EVENT/challenges/$TRACK/test/world.py" ]; then sed 's/^SIM|//' "$OUT/DISPATCH.tmp"
  else grep -v '^SIM|' "$OUT/DISPATCH.tmp"; fi > "$2"
  rm "$OUT/DISPATCH.tmp"
}
render "build all four stages of the $TRACK track, in order, each in its own complete, buildable folder." "$OUT/DISPATCH-all.txt" "stage-1.md to stage-4.md"
for n in 1 2 3 4; do
  if [ "$n" = 1 ]; then prev="start from an empty folder."; else prev="continue from the accepted stage-$((n-1))/ in the result repository."; fi
  render "build stage $n of the $TRACK track in stage-$n/, a complete, buildable folder; $prev" "$OUT/DISPATCH-stage-$n.txt" "stage-$n.md"
done

cat <<EOF
Run ready: $OUT

Point each Band seat's working directory at its clone:
$(for s in "${SEATS[@]}"; do echo "  $s -> $OUT/seats/$s"; done)

Heavy-job lock:  $KITDIR/factory/heavy <command>
Dispatch texts:  $OUT/DISPATCH-stage-<N>.txt (one room per stage) or $OUT/DISPATCH-all.txt (one room)
EOF
