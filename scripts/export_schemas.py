"""Write the JSON Schemas of RawRecord and Job to schemas/ (run after changing models.py).

    uv run python scripts/export_schemas.py

Other tools, such as the browser extension, validate their output against these files.
"""

import json
from pathlib import Path

from jobmarket.models import Job, RawRecord

OUT = Path(__file__).resolve().parents[1] / "schemas"

for model, name in [(RawRecord, "raw-record"), (Job, "job")]:
    path = OUT / f"{name}.schema.json"
    path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(OUT.parent)}")
