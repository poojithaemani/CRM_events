"""Write the API's OpenAPI schema to ``frontend/openapi.json``.

The frontend generates its TypeScript types from this committed snapshot, so it builds without a running backend.
``tests/test_openapi_snapshot.py`` fails when the snapshot is stale. Run from ``backend/``::

    py scripts/export_openapi.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
SNAPSHOT_PATH = BACKEND_DIR.parent / "frontend" / "openapi.json"


def render_openapi() -> str:
    """The schema as committed: stable key order, 2-space indent, trailing newline."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.main import create_app

    schema = create_app(sync_on_startup=False).openapi()
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    SNAPSHOT_PATH.write_text(render_openapi(), encoding="utf-8", newline="\n")
    print(f"wrote {SNAPSHOT_PATH}")


if __name__ == "__main__":
    main()
