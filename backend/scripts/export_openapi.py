"""Write the API contract for the frontend developer:  python -m scripts.export_openapi  ->  ../docs/openapi.json"""
import json
import os
from pathlib import Path

os.environ.setdefault("DEBUG", "true")
from app.main import app  # noqa: E402

out = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False))
print(f"wrote {out} ({len(app.openapi()['paths'])} paths)")
