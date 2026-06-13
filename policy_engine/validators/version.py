"""
Stage 7 — Version Consistency Validation.

Compares the current working-tree policy files against a base ref (default:
origin/main) and enforces:

  - Version numbers must not regress (current >= base).
  - If policy content changed, the version must have been incremented.
  - If policy content is unchanged, the version must not have changed.

New plans/discounts (not present in base) are always accepted without
version constraints.

When the base ref cannot be resolved (e.g. first push to a new repo), the
check is skipped with a warning rather than failing the pipeline.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .._loader import load_policy_files_from_fs, load_policy_files_from_git
from .._types import ValidationResult


def _content_equal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Compare two policy objects ignoring the 'version' field."""
    drop = {"version"}
    return {k: v for k, v in a.items() if k not in drop} == {
        k: v for k, v in b.items() if k not in drop
    }


def _resolve_base_ref(repo_root: Path) -> str | None:
    for candidate in ("origin/main", "main"):
        r = subprocess.run(
            ["git", "rev-parse", "--verify", candidate],
            capture_output=True,
            cwd=repo_root,
        )
        if r.returncode == 0:
            return candidate
    return None


def _check_monotonicity(
    current_items: list[dict],
    base_map: dict[str, dict],
    kind: str,
    result: ValidationResult,
) -> None:
    for item in current_items:
        slug = item.get("slug", "<unknown>")
        current_version: int = item.get("version", 0)
        path = f"{kind}/{slug}.yaml"

        if slug not in base_map:
            continue  # new item, no history to compare

        base = base_map[slug]
        base_version: int = base.get("version", 0)

        if current_version < base_version:
            result.error(
                f"Version regressed from {base_version} → {current_version} "
                f"(must be >= {base_version})",
                path=path,
                field="version",
            )
        elif current_version == base_version and not _content_equal(item, base):
            result.error(
                f"Content changed but version was not incremented (still {current_version})",
                path=path,
                field="version",
            )
        elif current_version > base_version and _content_equal(item, base):
            result.warning(
                f"Version incremented ({base_version} → {current_version}) "
                "but content is unchanged",
                path=path,
                field="version",
            )


def validate_versions(
    base_ref: str | None = None,
    repo_root: Path | None = None,
) -> ValidationResult:
    if repo_root is None:
        repo_root = Path.cwd()

    result = ValidationResult(label="Version consistency validation")

    if base_ref is None:
        base_ref = _resolve_base_ref(repo_root)

    if base_ref is None:
        result.warning("Cannot resolve origin/main or main; skipping version monotonicity check")
        return result

    try:
        _, base_plans, base_discounts = load_policy_files_from_git(base_ref, repo_root)
    except subprocess.CalledProcessError as exc:
        result.warning(f"Could not load base ref '{base_ref}' ({exc}); skipping version check")
        return result

    _, current_plans, current_discounts = load_policy_files_from_fs(repo_root)

    base_plan_map = {p["slug"]: p for p in base_plans}
    base_discount_map = {d["slug"]: d for d in base_discounts}

    _check_monotonicity(current_plans, base_plan_map, "plans", result)
    _check_monotonicity(current_discounts, base_discount_map, "discounts", result)

    return result
