"""Structural validation for factory work orders."""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError


class WorkOrderSchemaValidator:
    """Validate WorkOrder documents against a JSON Schema."""

    def __init__(self, schema_path: Path) -> None:
        self.schema_path = schema_path
        self.schema = self._load_schema()
        Draft202012Validator.check_schema(self.schema)
        self._validator = Draft202012Validator(self.schema)

    def _load_schema(self) -> dict[str, Any]:
        """Load the JSON Schema from disk."""
        with self.schema_path.open(encoding="utf-8") as schema_file:
            schema = json.load(schema_file)

        if not isinstance(schema, dict):
            raise ValueError("The WorkOrder schema must be a JSON object.")

        return schema

    def validate(self, work_order: dict[str, Any]) -> list[str]:
        """Return structural validation errors, if any."""
        errors: list[ValidationError] = list(self._validator.iter_errors(work_order))

        return [
            f"{'/'.join(str(part) for part in error.absolute_path)}: {error.message}"
            for error in errors
        ]

    def is_valid(self, work_order: dict[str, Any]) -> bool:
        """Return whether the WorkOrder is structurally valid."""
        return self._validator.is_valid(work_order)
