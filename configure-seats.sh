#!/usr/bin/env bash
# Run this in YOUR OWN terminal (Terminal.app / iTerm), not inside Claude:
# Band refuses these changes from an agent process.
# Usage: bash factory-kit/configure-seats.sh <run> <owner>
set -euo pipefail
RUN=${1:?run name}
OWNER=${2:?Band owner handle}
KIT=$HOME/dev/factory-kit
WORK=$HOME/dev/band-work/$RUN

for seat in architect implementer verifier optimizer; do
  h="$OWNER/$seat"
  echo "=== $h: before"
  band runtime template show --as "$h"

  band agent instructions set --as "$h" --instructions-file "$KIT/mandates/$seat.md"

  # The optimizer reasons about the decision logic, where the value score comes from.
  # The verifier runs on DeepSeek (see factory/setup.sh): a different model checks the code.
  # If Band refuses the DeepSeek model id, use VERIFIER_MODEL=claude-opus-5-5, which
  # DeepSeek's endpoint maps to deepseek-v4-pro.
  model=claude-sonnet-5-5; effort=medium
  [ "$seat" = optimizer ] && effort=high
  [ "$seat" = verifier ] && { model=${VERIFIER_MODEL:-deepseek-v4-pro}; effort=high; }
  band runtime template set --as "$h" \
    --spawn-cwd "$WORK/seats/$seat" \
    --runtime-model "$model" \
    --runtime-effort "$effort" \
    --apply-and-restart

  echo "=== $h: after"
  band runtime template show --as "$h"
  band agent instructions show --as "$h"
  echo
done
