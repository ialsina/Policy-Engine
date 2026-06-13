"""
Stage 3 — JSON Schema Validation.

Validates every plan, discount, and the policy manifest against the JSON Schema
files bundled with policy-engine.

Entitlements extension
----------------------
If the store provides schema/entitlements-extension.json, it is merged into the
base plan schema using JSON Schema allOf so the store's domain-specific
entitlement fields are validated in addition to the generic structural rules.

Extension format (JSON Schema object fragment):
    {
        "required": ["field_a", "field_b"],
        "properties": {
            "field_a": { "type": "integer", "minimum": 0 },
            "field_b": { "type": ["boolean", "null"] }
        }
    }
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from .._types import ValidationResult

# Base schemas ship inside the policy-engine package itself.
_SCHEMA_DIR = Path(__file__).parent.parent / "schema"


def _load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _issue_path(absolute_path: Any) -> str:
    if not absolute_path:
        return ""
    parts = []
    for p in absolute_path:
        if isinstance(p, int):
            parts.append(f"[{p}]")
        else:
            parts.append(str(p))
    return ".".join(p for p in parts if not p.startswith("[")).replace(".[", "[")


def _validate_file(
    data: Any,
    schema: dict,
    label: str,
    result: ValidationResult,
) -> None:
    validator_cls = jsonschema.validators.validator_for(schema)
    validator = validator_cls(schema, format_checker=jsonschema.FormatChecker())
    for error in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
        result.error(
            error.message,
            path=label,
            field=_issue_path(error.absolute_path),
        )


def _merge_entitlements_extension(base_plan_schema: dict, extension: dict) -> dict:
    """
    Return a copy of the base plan schema with the store's entitlements
    extension merged in via allOf on the entitlements property.

    The base schema's entitlements block uses additionalProperties to allow
    any keys; the extension constrains the store's specific fields.
    """
    schema = copy.deepcopy(base_plan_schema)
    entitlements_prop = schema.get("properties", {}).get("entitlements", {})

    # Wrap the existing entitlements schema together with the extension using allOf.
    merged_entitlements = {
        "allOf": [
            entitlements_prop,
            extension,
        ]
    }
    schema.setdefault("properties", {})["entitlements"] = merged_entitlements
    return schema


def validate_schema(repo_root: Path) -> ValidationResult:
    result = ValidationResult(label="Schema validation")

    plan_schema = _load_json(_SCHEMA_DIR / "plan.schema.json")
    discount_schema = _load_json(_SCHEMA_DIR / "discount.schema.json")
    manifest_schema = _load_json(_SCHEMA_DIR / "policy-manifest.schema.json")

    # Merge store-specific entitlements extension when present.
    ext_path = repo_root / "schema" / "entitlements-extension.json"
    if ext_path.exists():
        extension = _load_json(ext_path)
        plan_schema = _merge_entitlements_extension(plan_schema, extension)

    for f in sorted((repo_root / "plans").glob("*.yaml")):
        with f.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        _validate_file(data, plan_schema, f"plans/{f.name}", result)

    for f in sorted((repo_root / "discounts").glob("*.yaml")):
        with f.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        _validate_file(data, discount_schema, f"discounts/{f.name}", result)

    with (repo_root / "policy-manifest.yaml").open(encoding="utf-8") as fh:
        manifest_data = yaml.safe_load(fh)
    _validate_file(manifest_data, manifest_schema, "policy-manifest.yaml", result)

    return result
