#!/usr/bin/env bash
# Pin a version of the shopstack-api contract into contract/shopstack-api.openapi.json.
#
#   scripts/update_api_contract.sh v1.1.0                 # from a released shopstack-api tag on GitHub
#   scripts/update_api_contract.sh ../shopstack-api       # from a local checkout (before it is released)
#
# Then run `make test`: failures mean this web release is not compatible with that
# API version. Commit the updated file together with any web changes it needs.
set -euo pipefail

cd "$(dirname "$0")/.."
source="${1:?usage: $0 <shopstack-api tag, e.g. v1.0.0> | <path to a shopstack-api checkout>}"
repo="${API_REPO:-gopal-devops-labs-internal/shopstack-api}"
target=contract/shopstack-api.openapi.json
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

if [[ -d "$source" ]]; then
  cp "$source/contract/openapi.json" "$tmp"
else
  curl -fsSL "https://raw.githubusercontent.com/$repo/$source/contract/openapi.json" -o "$tmp"
fi
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print("pinned shopstack-api contract", d["info"]["version"])' "$tmp"
mv "$tmp" "$target"
trap - EXIT
git --no-pager diff --stat -- "$target" 2>/dev/null || true
