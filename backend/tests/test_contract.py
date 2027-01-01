import json
from pathlib import Path

from app.city_client import schemas
from app.events.webhook import adapter


def test_all_official_examples_validate():
    spec = json.loads((Path(__file__).parents[2] / "openapi.json").read_text(encoding="utf-8-sig"))
    for name, schema in spec["components"]["schemas"].items():
        model = getattr(schemas, name)
        for example in schema.get("examples", []):
            model.model_validate(example)


def test_event_union():
    event = {"kind": "CONNECTION_CHECK", "run_id": "R-0", "n": 0, "at": "2027-01-01T23:00:00+06:00"}
    assert adapter.validate_python(event).kind == "CONNECTION_CHECK"
