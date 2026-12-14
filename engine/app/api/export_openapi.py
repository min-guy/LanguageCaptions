"""Export OpenAPI to contracts/openapi.json: `uv run python -m app.api.export_openapi`."""

from __future__ import annotations

import json
from pathlib import Path

from app.api.app import create_app

OUT = Path(__file__).resolve().parents[3] / "contracts" / "openapi.json"


def main() -> None:
    OUT.write_text(json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
