#!/bin/sh
# Use a unique project so cleanup never removes an operator's ledger.
set -eu
project="sensor-evidence-test-$$"
compose() {
  docker compose -p "$project" -f compose.evidence.yaml "$@"
}
trap 'compose down -v' EXIT
compose up --build --exit-code-from report
log=$(compose logs --no-log-prefix report)
printf '%s\n' "$log" | grep -F 'Independent drill alert R2'
printf '%s\n' "$log" | grep -E '^partial .*INCOMPLETE_HISTORY.* open$'
printf '%s\n' "$log" | grep -E '^original .*UNSUPPORTED.* escalate$'
printf '%s\n' "$log" | grep -E '^fresh .*SUPPORTED.* quiet$'
printf '%s\n' "$log" | grep -E '^outage .*SOURCE_UNAVAILABLE.* remind$'
receipt=$(printf '%s\n' "$log" | awk '/^Original receipt sha256:/{print $3}')
test -n "$receipt"
compose down
audit=$(compose run --build --rm replay "$receipt")
printf '%s\n' "$audit" | grep -F 'Evidence R2 failed'
printf '%s\n' "$audit" | grep -F 'Replay REJECTED UNSUPPORTED'
