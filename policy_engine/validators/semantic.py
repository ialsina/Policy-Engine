"""
Stage 5 — Semantic (Business Rule) Validation.

Checks that go beyond JSON schema — they encode business invariants that
cannot be expressed as structural constraints:

Plans
  - is_legacy: true  →  is_active must be false
  - overage_allowed: true  →  overage_price_cents_per_hour must be > 0
  - Every active pricing option must have price_cents > 0
  - An active plan must have at least one active pricing option
  - No duplicate billing intervals within a plan's pricing options

Discounts
  - type == "percentage"  →  percentage must not be null and must be in (0, 100]
  - type == "fixed_cents" →  fixed_cents must not be null and must be > 0
  - effective_until must be >= effective_from when both are present

These rules are intentionally domain-agnostic: they depend only on the
shared pricing/discount fields that all stores use, not on the store's
specific entitlement vocabulary.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from .._loader import load_policy_files_from_fs
from .._types import ValidationResult


def _parse_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


# ─── Plan rules ───────────────────────────────────────────────────────────────


def _validate_plan(plan: dict, result: ValidationResult) -> None:
    slug = plan.get("slug", "<unknown>")
    path = f"plans/{slug}.yaml"

    is_active = plan.get("is_active", False)
    is_legacy = plan.get("is_legacy", False)
    entitlements = plan.get("entitlements") or {}
    pricing = plan.get("pricing") or {}
    options = pricing.get("options") or []

    # Legacy plans must not be active
    if is_legacy and is_active:
        result.error(
            "is_legacy is true but is_active is also true; legacy plans must be inactive",
            path=path,
            field="is_active",
        )

    # Overage consistency (applies when store uses overage entitlements)
    if entitlements.get("overage_allowed"):
        overage_price = entitlements.get("overage_price_cents_per_hour")
        if not overage_price or overage_price <= 0:
            result.error(
                "overage_allowed is true but overage_price_cents_per_hour is missing or <= 0",
                path=path,
                field="entitlements.overage_price_cents_per_hour",
            )

    # Pricing options
    active_option_count = 0
    seen_intervals: set[str] = set()

    for i, option in enumerate(options):
        interval = option.get("interval", "")
        price_cents = option.get("price_cents", 0)
        option_active = option.get("is_active", False)

        if option_active:
            active_option_count += 1
            if price_cents <= 0:
                result.error(
                    f"Active pricing option has price_cents <= 0 ({price_cents})",
                    path=path,
                    field=f"pricing.options[{i}].price_cents",
                )

        if interval in seen_intervals:
            result.error(
                f"Duplicate billing interval '{interval}' in pricing options",
                path=path,
                field=f"pricing.options[{i}].interval",
            )
        if interval:
            seen_intervals.add(interval)

    if is_active and active_option_count == 0:
        result.error(
            "Active plan has no active pricing options",
            path=path,
            field="pricing.options",
        )


# ─── Discount rules ───────────────────────────────────────────────────────────


def _validate_discount(discount: dict, result: ValidationResult) -> None:
    slug = discount.get("slug", "<unknown>")
    path = f"discounts/{slug}.yaml"
    dtype = discount.get("type")

    if dtype == "percentage":
        pct = discount.get("percentage")
        if pct is None:
            result.error(
                "type is 'percentage' but percentage field is null",
                path=path,
                field="percentage",
            )
        elif not (0 < pct <= 100):
            result.error(
                f"percentage must be in (0, 100], got {pct}",
                path=path,
                field="percentage",
            )

    elif dtype == "fixed_cents":
        fc = discount.get("fixed_cents")
        if fc is None:
            result.error(
                "type is 'fixed_cents' but fixed_cents field is null",
                path=path,
                field="fixed_cents",
            )
        elif fc <= 0:
            result.error(
                f"fixed_cents must be > 0, got {fc}",
                path=path,
                field="fixed_cents",
            )

    # Date ordering
    effective_from = _parse_date(discount.get("effective_from"))
    effective_until = _parse_date(discount.get("effective_until"))
    if effective_from and effective_until and effective_until < effective_from:
        result.error(
            f"effective_until ({effective_until}) is before effective_from ({effective_from})",
            path=path,
            field="effective_until",
        )


# ─── Public entry point ───────────────────────────────────────────────────────


def validate_semantic(repo_root: Path) -> ValidationResult:
    result = ValidationResult(label="Semantic validation")
    _, plans, discounts = load_policy_files_from_fs(repo_root)

    for plan in plans:
        _validate_plan(plan, result)

    for discount in discounts:
        _validate_discount(discount, result)

    return result
