"""Export FastAPI OpenAPI 3.1 schema offline for TypeScript type generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from hextool.data_store import DataStore  # noqa: E402
from hextool.server import create_app  # noqa: E402


def main() -> None:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT_DIR / "frontend" / "openapi.json"
    fixture_dir = ROOT_DIR / "tests" / "fixtures" / "mini_dataset"
    ds = DataStore(cache_dir=fixture_dir)
    ds.load()
    app = create_app(store=ds, start_workers=False)
    try:
        schema = app.openapi()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Exported OpenAPI schema to {out_path}")
    finally:
        app.state.controller.stop()


if __name__ == "__main__":
    main()
