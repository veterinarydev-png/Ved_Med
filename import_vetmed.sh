#!/usr/bin/env bash
set -euo pipefail

echo "=========================================="
echo " Vet med 0.4.11 - AUTO IMPORT"
echo "=========================================="

REPO_DIR="$(git rev-parse --show-toplevel)"
CURRENT_BRANCH="$(git -C "$REPO_DIR" branch --show-current)"
if [[ "$CURRENT_BRANCH" == "main" || "$CURRENT_BRANCH" == "master" ]]; then
  echo "ERROR: This legacy importer is disabled on protected default branches."
  echo "Switch to a review branch before importing; never overwrite or push an old baseline to main."
  exit 1
fi
EXPECTED_SHA="2643b737683b4c98ecc4b7e42c91cc1670fac64109285be327dec00581beb35c"

echo
echo "[1/10] Repository:"
echo "$REPO_DIR"

echo
echo "[2/10] Searching for Vet med archive..."

ARCHIVE="$(find "$REPO_DIR" \
  -type f \
  \( -name "Vet_med_0.4.11_baseline.tar.xz" -o -name "*.tar.xz" \) \
  -not -path "*/.git/*" \
  -print -quit)"

if [[ -z "$ARCHIVE" ]]; then
  echo
  echo "ERROR: No Vet_med .tar.xz archive found."
  echo "Upload the archive somewhere inside the main Codespace project."
  exit 1
fi

echo "Archive found:"
echo "$ARCHIVE"

echo
echo "[3/10] Verifying SHA-256..."

ACTUAL_SHA="$(sha256sum "$ARCHIVE" | awk '{print $1}')"

echo
echo "Expected:"
echo "$EXPECTED_SHA"
echo
echo "Actual:"
echo "$ACTUAL_SHA"

if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
  echo
  echo "=========================================="
  echo " ERROR: SHA-256 MISMATCH"
  echo "=========================================="
  echo "Do NOT change the expected hash."
  exit 1
fi

echo
echo "SHA-256 VERIFIED."

echo
echo "[4/10] Moving archive to canonical location..."

CANONICAL="$REPO_DIR/Vet_med_0.4.11_baseline.tar.xz"

if [[ "$ARCHIVE" != "$CANONICAL" ]]; then
  mv "$ARCHIVE" "$CANONICAL"
fi

echo "Canonical archive:"
echo "$CANONICAL"

echo
echo "[5/10] Extracting archive..."

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

tar -xJf "$CANONICAL" -C "$TMP_DIR"

if [[ ! -d "$TMP_DIR/Vet_med" ]]; then
  echo "ERROR: Archive does not contain Vet_med/."
  exit 1
fi

echo "Extraction successful."

echo
echo "[6/10] Importing full source..."

rsync -a \
  --exclude='.git/' \
  "$TMP_DIR/Vet_med/" \
  "$REPO_DIR/"

echo "Source imported."

echo
echo "[7/10] Checking required files..."

REQUIRED_FILES=(
  "apps/desktop/package.json"
  "apps/desktop/src/App.tsx"
  "apps/server/app/main.py"
  "apps/server/alembic.ini"
  "scripts/build-desktop-windows.ps1"
  "scripts/check-release-version.py"
  ".github/workflows/windows-release.yml"
)

for FILE in "${REQUIRED_FILES[@]}"; do
  if [[ ! -f "$REPO_DIR/$FILE" ]]; then
    echo "ERROR: Missing required file:"
    echo "$FILE"
    exit 1
  fi

  echo "OK: $FILE"
done

echo
echo "[8/10] Removing temporary archive..."

rm -f "$CANONICAL"

echo
echo "[9/10] Creating Git commit..."

cd "$REPO_DIR"

git add -A

if git diff --cached --quiet; then
  echo "No Git changes detected."
else
  git commit -m "chore: import Vet med 0.4.11 source baseline"
fi

echo
echo "[10/10] Pushing to GitHub..."

echo "Automatic push is disabled. Review this branch and submit its changes through a pull request."

echo
echo "=========================================="
echo " SOURCE IMPORT COMPLETE"
echo "=========================================="

echo
echo "Latest commit:"
git log -1 --oneline

echo
echo "Git status:"
git status --short

echo
echo "=========================================="
echo " NEXT: BASIC VERIFICATION"
echo "=========================================="

echo
echo "[A] Backend Python compile..."

cd "$REPO_DIR/apps/server"
python -m compileall -q app

echo "Backend compile: OK"

echo
echo "[B] Version consistency..."

cd "$REPO_DIR"
python scripts/check-release-version.py

echo "Version consistency: OK"

echo
echo "=========================================="
echo " ALL COMPLETED"
echo "=========================================="
