#!/usr/bin/env bash
# Update ShelfGuard on a server to the latest commit of its branch, keeping the server's own rules.
#
#   sudo -iu shelfguard /opt/shelfguard/deploy/update.sh
#   sudo systemctl restart shelfguard
#
# Why a script and not a plain `git pull`: running the app rewrites files that git tracks.
# - research/scorecard.md (every pipeline run), research/benchmark.* and research/techniques.json
#   (the benchmarks) are results: the committed copy is put back, and the next run writes them again.
# - usecase/rules.yaml is changed by the Rules page. Those changes are the server's own settings, so
#   they are kept: the update's own changes to the file are merged in under them. If both changed the
#   same line, the server's file is kept as it is and the update's file is left beside it as
#   usecase/rules.yaml.new to compare by hand.
set -euo pipefail

cd "$(dirname "$0")/.."
command -v uv >/dev/null 2>&1 || source "$HOME/.local/bin/env"

# Check the tools first, so a missing one stops the update before anything changes
node_ok=$(node -e 'const [a, b] = process.versions.node.split(".").map(Number); console.log(a > 20 || (a === 20 && b >= 19) ? 1 : 0)' 2>/dev/null || echo 0)
if [ "$node_ok" != 1 ]; then
  echo "Node.js 20.19 or newer is needed to build the app (found: $(node -v 2>/dev/null || echo none)). Nothing was changed."
  exit 1
fi
command -v uv >/dev/null 2>&1 || { echo "uv is not installed for this user. Nothing was changed."; exit 1; }

RULES=usecase/rules.yaml
RESULTS=(research/scorecard.md research/benchmark.json research/benchmark.md research/techniques.json)

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

before=$(git rev-parse HEAD)
cp "$RULES" "$work/server.yaml"
git show "$before:$RULES" >"$work/base.yaml"

# Back to the committed copies, so the pull can only fast-forward
git checkout -- "$RULES" "${RESULTS[@]}"
git pull --ff-only

after=$(git rev-parse HEAD)
git show "$after:$RULES" >"$work/update.yaml"

if cmp -s "$work/server.yaml" "$work/base.yaml"; then
  echo "Rules: no changes on this server; using the update's $RULES."
elif cmp -s "$work/base.yaml" "$work/update.yaml"; then
  cp "$work/server.yaml" "$RULES"
  echo "Rules: kept this server's $RULES (the update did not change it)."
else
  cp "$work/server.yaml" "$work/merged.yaml"
  if git merge-file -q "$work/merged.yaml" "$work/base.yaml" "$work/update.yaml"; then
    cp "$work/merged.yaml" "$RULES"
    echo "Rules: kept this server's changes and merged in the update's."
  else
    cp "$work/server.yaml" "$RULES"
    cp "$work/update.yaml" "$RULES.new"
    echo "Rules: this server and the update changed the same lines. Kept this server's $RULES;"
    echo "       the update's version is in $RULES.new to compare by hand."
  fi
fi

uv sync --all-extras
if ! uv run python -m shelfguard.rules_config show >/dev/null; then
  cp "$work/update.yaml" "$RULES"
  cp "$work/server.yaml" "$RULES.server"
  echo "Rules: the kept rules did not pass the checks; using the update's $RULES."
  echo "       This server's rules are in $RULES.server."
fi

(cd frontend/roizor-studio && npm ci --no-audit --no-fund && npm run build)

echo
echo "Updated ${before:0:7} -> ${after:0:7}: $(git log -1 --format=%s)"
echo "Now restart the service: sudo systemctl restart shelfguard"
