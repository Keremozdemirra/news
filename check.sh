#!/usr/bin/env bash
# One call that answers "is this shippable", cheapest failure first.
#   ./check.sh          full run
#   ./check.sh tests    just the suite
set -uo pipefail
cd "$(dirname "$0")" || exit 1

ROTA="${ROTA:-$HOME/agents/rota/tools}"
fails=0
step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }
bad() { printf '  FAIL: %s\n' "$1"; fails=$((fails + 1)); }

step "tests"
# every test module in parallel processes, the same tests discovery finds (scripts/run_tests.py)
if out=$(python3 scripts/run_tests.py 2>&1); then
  printf '  %s\n' "$(printf '%s' "$out" | tail -2 | tr '\n' ' ')"
else
  printf '%s\n' "$out" | tail -30
  bad "suite red"
fi
# the same tests once more as CI runs them: four shards, each in one process, where a setting one test leaks reaches
# the next (main was red for eight pushes on 2 Dec 2026 while the run above stayed green)
step "tests (CI shards)"
pids=()
for i in 0 1 2 3; do python3 scripts/ci_tests.py "$i" 4 --local > "${TMPDIR:-/tmp}/ci-shard-$i.$$.log" 2>&1 & pids+=($!); done
i=0
for p in "${pids[@]}"; do
  log="${TMPDIR:-/tmp}/ci-shard-$i.$$.log"
  if wait "$p"; then printf '  shard %s: %s\n' "$i" "$(grep -E '^(OK|Ran )' "$log" | tr '\n' ' ')"
  else grep -E '^(FAIL|ERROR):|::error::|^FAILED' "$log" | head -12; bad "CI shard $i red"; fi
  rm -f "$log"; i=$((i + 1))
done
[ "${1:-all}" = "tests" ] && exit $fails

step "prose (slopcheck)"
for f in README.md; do
  if o=$(python3 "$ROTA/slopcheck.py" "$f" 2>&1); then printf '  %s\n' "$o" | head -1
  else printf '%s\n' "$o"; bad "$f has hard failures"; fi
done

step "secrets"
# out/ is gitignored generated output; its "linkedin_post" fields trip the linkedin-client-id rule
if o=$(gitleaks git --no-banner . 2>&1 && gitleaks git --pre-commit --no-banner . 2>&1 && gitleaks git --staged --pre-commit --no-banner . 2>&1); then
  printf '  history, working changes and staged changes clean\n'
else
  printf '%s\n' "$o" | tail -5; bad "gitleaks"
fi
if [ -d .git ] && git ls-files | grep -qE '\.(key|pem)$|\.db$|\.env$'; then bad "a key, env or database is tracked"; fi

step "result"
if [ "$fails" -eq 0 ]; then printf '  ready to commit\n'; else printf '  %s check(s) failed\n' "$fails"; fi
exit $fails
