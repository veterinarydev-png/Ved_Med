from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

package = json.loads((ROOT / "apps/desktop/package.json").read_text(encoding="utf-8"))
tauri = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
cargo_text = (ROOT / "apps/desktop/src-tauri/Cargo.toml").read_text(encoding="utf-8")
api_text = (ROOT / "apps/server/app/main.py").read_text(encoding="utf-8")

cargo_match = re.search(r'^version\s*=\s*"([^"]+)"', cargo_text, re.MULTILINE)
api_match = re.search(r'version="([^"]+)"', api_text)
if not cargo_match or not api_match:
    raise SystemExit("Could not locate Cargo.toml or FastAPI version metadata")

versions = {
    "desktop package": package.get("version"),
    "Tauri config": tauri.get("version"),
    "Rust package": cargo_match.group(1),
    "FastAPI": api_match.group(1),
}
unique = set(versions.values())
print("Vet med release versions:")
for component, version in versions.items():
    print(f"  {component}: {version}")
if len(unique) != 1 or None in unique:
    raise SystemExit("Version mismatch: all desktop/API package identifiers must match")
print(f"Version consistency: PASS ({next(iter(unique))})")
