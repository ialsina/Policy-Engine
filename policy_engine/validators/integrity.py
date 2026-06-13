"""
Stage 2 — Repository Integrity Validation.

Checks:
  - Plan slug field matches file name (without .yaml)
  - Discount slug field matches file name
  - No duplicate plan slugs across files
  - No duplicate discount slugs across files
  - Every active_plans entry has a corresponding file with is_active: true
  - Every active_discounts entry has a corresponding file with is_active: true
  - Discount applies_to_plans references existing plan slugs (when not null)
"""

from __future__ import annotations

from pathlib import Path

from .._loader import load_yaml
from .._types import ValidationResult


def validate_integrity(repo_root: Path) -> ValidationResult:
    result = ValidationResult(label="Integrity validation")

    manifest_path = repo_root / "policy-manifest.yaml"
    plans_dir = repo_root / "plans"
    discounts_dir = repo_root / "discounts"

    manifest = load_yaml(manifest_path)

    # ── Load plans and check filename-slug match ──────────────────────────────
    plan_by_slug: dict[str, dict] = {}
    seen_plan_slugs: set[str] = set()

    for f in sorted(plans_dir.glob("*.yaml")):
        plan = load_yaml(f)
        filename_slug = f.stem
        file_slug = plan.get("slug", "")

        if file_slug != filename_slug:
            result.error(
                f"slug field '{file_slug}' does not match file name '{f.name}'",
                path=f"plans/{f.name}",
                field="slug",
            )

        canonical_slug = file_slug or filename_slug
        if canonical_slug in seen_plan_slugs:
            result.error(
                f"Duplicate plan slug '{canonical_slug}'",
                path=f"plans/{f.name}",
                field="slug",
            )
        seen_plan_slugs.add(canonical_slug)
        plan_by_slug[canonical_slug] = plan

    # ── Load discounts and check filename-slug match ──────────────────────────
    discount_by_slug: dict[str, dict] = {}
    seen_discount_slugs: set[str] = set()

    for f in sorted(discounts_dir.glob("*.yaml")):
        discount = load_yaml(f)
        filename_slug = f.stem
        file_slug = discount.get("slug", "")

        if file_slug != filename_slug:
            result.error(
                f"slug field '{file_slug}' does not match file name '{f.name}'",
                path=f"discounts/{f.name}",
                field="slug",
            )

        canonical_slug = file_slug or filename_slug
        if canonical_slug in seen_discount_slugs:
            result.error(
                f"Duplicate discount slug '{canonical_slug}'",
                path=f"discounts/{f.name}",
                field="slug",
            )
        seen_discount_slugs.add(canonical_slug)
        discount_by_slug[canonical_slug] = discount

    # ── Manifest: active_plans cross-reference ────────────────────────────────
    for slug in manifest.get("active_plans", []):
        if slug not in plan_by_slug:
            result.error(
                f"active_plans includes '{slug}' but plans/{slug}.yaml does not exist",
                path="policy-manifest.yaml",
                field="active_plans",
            )
        elif not plan_by_slug[slug].get("is_active", False):
            result.error(
                f"active_plans includes '{slug}' but plans/{slug}.yaml has is_active: false",
                path=f"plans/{slug}.yaml",
                field="is_active",
            )

    # ── Manifest: active_discounts cross-reference ────────────────────────────
    for slug in manifest.get("active_discounts", []):
        if slug not in discount_by_slug:
            result.error(
                f"active_discounts includes '{slug}' but discounts/{slug}.yaml does not exist",
                path="policy-manifest.yaml",
                field="active_discounts",
            )
        elif not discount_by_slug[slug].get("is_active", False):
            result.error(
                f"active_discounts includes '{slug}' but discounts/{slug}.yaml has is_active: false",
                path=f"discounts/{slug}.yaml",
                field="is_active",
            )

    # ── Discount applies_to_plans: referenced slugs must exist ───────────────
    for slug, discount in discount_by_slug.items():
        applies_to = discount.get("applies_to_plans")
        if applies_to is not None:
            for ref_slug in applies_to:
                if ref_slug not in plan_by_slug:
                    result.error(
                        f"references unknown plan slug '{ref_slug}'",
                        path=f"discounts/{slug}.yaml",
                        field="applies_to_plans",
                    )

    return result
