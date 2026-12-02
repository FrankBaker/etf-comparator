#!/usr/bin/env bash
# Weekly data refresh for ETF Comparator.
#
#   ./scripts/weekly_update.sh            # fetch, validate, test, then ask before committing and pushing
#   ./scripts/weekly_update.sh --no-push  # stop after the checks; commit yourself
#
# Fetches USD/ZAR, the USD and ZAR cash rates (FRED) and Yahoo prices for every ETF
# without an issuer NAV file. Stops at the first failure, before anything is committed.

set -uo pipefail

PUSH=1
[[ "${1:-}" == "--no-push" ]] && PUSH=0

cd "$(dirname "$0")/.." || exit 1
echo "== ETF Comparator weekly update ($(date '+%Y-%m-%d %H:%M'))"

if [[ -f .venv/bin/activate ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
else
    echo "ERROR: no .venv here. Create it first: python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt"
    exit 1
fi

if [[ -z "${FRED_API_KEY:-}" ]]; then
    echo "WARNING: FRED_API_KEY is not set, so FRED may time out."
    echo "         Add 'export FRED_API_KEY=...' to ~/.zshrc (never to a file in this folder)."
fi

step() {
    echo
    echo "== $1"
    shift
    if ! "$@"; then
        echo
        echo "STOPPED: '$*' failed. Nothing has been committed. Fix the problem above and rerun."
        exit 1
    fi
}

step "Fetching prices, exchange rate and cash rates" python scripts/fetch_prices.py
step "Validating metadata"                           python scripts/validate_metadata.py --summary
step "Running tests"                                 python -m pytest -q

echo
echo "== Changes"
if [[ -z "$(git status --porcelain)" ]]; then
    echo "No changes to commit. Done."
    exit 0
fi
git status --short

if [[ $PUSH -eq 0 ]]; then
    echo
    echo "Checks passed. To publish: git add . && git commit -m \"Weekly data refresh\" && git push"
    exit 0
fi

echo
read -r -p "Commit these changes and push to GitHub (Posit will redeploy)? [y/N] " answer
if [[ "$answer" =~ ^[Yy]$ ]]; then
    git add . && git commit -m "Weekly data refresh $(date +%Y-%m-%d)" && git push
    echo "Done. Posit Connect Cloud will redeploy in a minute or two."
else
    echo "Not committed. Your changes are still in the folder."
fi
