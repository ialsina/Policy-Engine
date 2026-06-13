"""
Stage 3b — Contracts Schema Validation (optional).

When a store configures a contracts repository (via store.yaml or the
--contracts-dir flag), this validator:

1. Verifies local schema/*.json files match contracts/policy/*.json.
2. Validates authoring YAML against the contracts policy schemas.
3. (Optional) Validates a compiled artifact against artifact.schema.json.

When no contracts directory is configured or found, the check is skipped with
a warning rather than failing the pipeline. This makes the stage gracefully
optional for stores that do not maintain a separate contracts repository.

store.yaml integration
----------------------
If store.yaml contains a `contracts_dir` key pointing to a local path, that
directory is used automatically without requiring the --contracts-dir flag.

    # store.yaml
    contracts_dir: ../protocol-contracts   # relative to repo root
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from .._loader import load_store_config
from .._types import ValidationResult
from .schema import _issue_path, _load_json, _validate_file

POLICY_SCHEMAS = (
    "plan.schema.json",
    "discount.schema.json",
    "policy-manifest.schema.json",
)


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def resolve_contracts_repo(
    repo_root: Path,
    contracts_dir: Path | None = None,
) -> Path | None:
    """
    Return the contracts repo root, or None when not configured.

    Resolution order:
    1. Explicit --contracts-dir argument
    2. contracts_dir key in store.yaml (relative paths resolved from repo root)
    3. protocol-contracts submodule at repo_root/protocol-contracts
    4. Sibling directory at repo_root/../protocol-contracts
    """
    if contracts_dir is not None:
        return contracts_dir

    store_cfg = load_store_config(repo_root)
    cfg_dir = store_cfg.get("contracts_dir")
    if cfg_dir:
        candidate = Path(cfg_dir)
        if not candidate.is_absolute():
            candidate = (repo_root / candidate).resolve()
        if candidate.is_dir():
            return candidate

    submodule = repo_root / "protocol-contracts"
    if submodule.is_dir() and (submodule / "policy").is_dir():
        return submodule

    sibling = repo_root.parent / "protocol-contracts"
    if sibling.is_dir() and (sibling / "policy").is_dir():
        return sibling

    return None


def _verify_schema_sync(
    repo_root: Path,
    contracts_policy_dir: Path,
    result: ValidationResult,
) -> None:
    local_schema_dir = repo_root / "schema"

    for schema_name in POLICY_SCHEMAS:
        local_path = local_schema_dir / schema_name
        remote_path = contracts_policy_dir / schema_name

        if not local_path.exists():
            result.error(f"Missing local schema file schema/{schema_name}")
            continue
        if not remote_path.exists():
            result.error(
                f"Missing contracts schema policy/{schema_name}",
                path=str(remote_path),
            )
            continue

        local_obj = _load_json(local_path)
        remote_obj = _load_json(remote_path)
        if _canonical_json(local_obj) != _canonical_json(remote_obj):
            result.error(
                f"schema/{schema_name} differs from contracts/policy/{schema_name}. "
                "Copy the updated schema or run the contracts sync script.",
                path=f"schema/{schema_name}",
            )


def _validate_authoring_yaml(
    repo_root: Path,
    contracts_policy_dir: Path,
    result: ValidationResult,
) -> None:
    plan_schema = _load_json(contracts_policy_dir / "plan.schema.json")
    discount_schema = _load_json(contracts_policy_dir / "discount.schema.json")
    manifest_schema = _load_json(contracts_policy_dir / "policy-manifest.schema.json")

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


def _validate_file_with_refs(
    data: Any,
    schema_path: Path,
    label: str,
    result: ValidationResult,
) -> None:
    schema = _load_json(schema_path)
    schema_dir = schema_path.resolve().parent
    store = {path.name: _load_json(path) for path in sorted(schema_dir.glob("*.schema.json"))}
    resolver = jsonschema.RefResolver(
        base_uri=f"{schema_dir.as_uri()}/",
        referrer=schema,
        store=store,
    )
    validator_cls = jsonschema.validators.validator_for(schema)
    validator = validator_cls(
        schema,
        resolver=resolver,
        format_checker=jsonschema.FormatChecker(),
    )
    for error in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
        result.error(
            error.message,
            path=label,
            field=_issue_path(error.absolute_path),
        )


def _validate_artifact(
    artifact_path: Path,
    contracts_policy_dir: Path,
    result: ValidationResult,
) -> None:
    if not artifact_path.exists():
        result.error(f"Artifact file not found: {artifact_path}")
        return

    artifact_schema_path = contracts_policy_dir / "artifact.schema.json"
    if not artifact_schema_path.exists():
        result.warning(
            f"artifact.schema.json not found in {contracts_policy_dir}; skipping artifact validation"
        )
        return

    with artifact_path.open(encoding="utf-8") as fh:
        artifact = json.load(fh)

    _validate_file_with_refs(
        artifact,
        artifact_schema_path,
        artifact_path.name,
        result,
    )


def validate_contracts(
    repo_root: Path,
    contracts_dir: Path | None = None,
    artifact_path: Path | None = None,
) -> ValidationResult:
    result = ValidationResult(label="Contracts validation")

    contracts_repo = resolve_contracts_repo(repo_root, contracts_dir)

    if contracts_repo is None:
        result.warning(
            "No contracts repository configured; skipping contracts validation. "
            "Set contracts_dir in store.yaml or pass --contracts-dir to enable."
        )
        return result

    contracts_policy_dir = contracts_repo / "policy"
    if not contracts_policy_dir.is_dir():
        result.error(
            f"Contracts policy schemas not found at {contracts_policy_dir}. "
            "Expected a 'policy/' subdirectory in the contracts repository.",
            path=str(contracts_policy_dir),
        )
        return result

    _verify_schema_sync(repo_root, contracts_policy_dir, result)
    _validate_authoring_yaml(repo_root, contracts_policy_dir, result)

    if artifact_path is not None:
        _validate_artifact(artifact_path, contracts_policy_dir, result)

    return result
