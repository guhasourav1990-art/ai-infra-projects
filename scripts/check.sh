#!/usr/bin/env bash
# Verifies every guide has the required structure, an honest status line, at least one diagram,
# and that every relative link resolves. Needs: bash, grep, python3. No network.
set -euo pipefail
cd "$(dirname "$0")/.."

required=(
  "## The problem"
  "## What it solves, and how it makes infrastructure easier"
  "## Architecture"
  "## Build it in phases"
  "## Failure modes"
  "## Alternatives and trade-offs"
  "## Interview talking points"
  "## Related"
)

fail=0
for f in projects/*.md; do
  echo "== $f"
  grep -q '^> \*\*Status:' "$f" || { echo "   missing status line"; fail=1; }
  grep -q '```mermaid' "$f" || { echo "   no diagram"; fail=1; }
  for h in "${required[@]}"; do
    grep -qF "$h" "$f" || { echo "   missing section: $h"; fail=1; }
  done
done

echo "== relative links resolve"
python3 - <<'PY'
import re, pathlib, sys
bad = 0
for md in list(pathlib.Path("projects").glob("*.md")) + [pathlib.Path("README.md")]:
    for m in re.finditer(r"\]\(([^)#\s]+)(#[^)]*)?\)", md.read_text()):
        target = m.group(1)
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        if not (md.parent / target).exists():
            print(f"   {md}: broken link {target}")
            bad += 1
sys.exit(1 if bad else 0)
PY
[[ "$fail" -eq 0 ]] || { echo "STRUCTURE CHECK FAILED"; exit 1; }
echo "ALL CHECKS PASSED"
