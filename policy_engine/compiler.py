"""
Canonical policy artifact compiler.

Builds a deterministic JSON artifact from the current policy files and computes
a SHA-256 hash over the policy content (excluding mutable metadata such as
git_commit and compiled_at so the hash depends only on policy content).

Hash input:
    SHA256(compact JSON of {schema_version, manifest, plans, discounts})
    - keys sorted alphabetically at every level
    - no extra whitespace
    - plans and discounts sorted by slug

The resulting artifact schema:
    {
        "schema_version": "0.1.0",
        "git_commit":    "<40-char SHA>",
        "compiled_at":   "<ISO-8601 UTC>",
        "policy_hash":   "sha256:<64-char hex>",
        "manifest":      { ... },
        "plans":         [ ... ],   # sorted by slug
        "discounts":     [ ... ]    # sorted by slug
    }
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._loader import load_policy_files_from_fs


# ─── Hash computation ─────────────────────────────────────────────────────────


def _canonical_bytes(body: dict[str, Any]) -> bytes:
    """Serialize a dict to deterministic, compact JSON bytes."""
    return json.dumps(
        body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")


def compute_hash(body: dict[str, Any]) -> str:
    """Return 'sha256:<hex>' of the canonical JSON of *body*."""
    return "sha256:" + hashlib.sha256(_canonical_bytes(body)).hexdigest()


# ─── Canonical body ───────────────────────────────────────────────────────────


def build_canonical_body(
    schema_version: str,
    manifest: dict,
    plans: list[dict],
    discounts: list[dict],
) -> dict[str, Any]:
    """
    Build the stable body that gets hashed.

    Only policy content is included here; mutable metadata (git_commit,
    compiled_at, policy_hash) is added to the full artifact afterwards.
    """
    return {
        "schema_version": schema_version,
        "manifest": manifest,
        "plans": sorted(plans, key=lambda p: p["slug"]),
        "discounts": sorted(discounts, key=lambda d: d["slug"]),
    }


# ─── Git helpers ──────────────────────────────────────────────────────────────


def get_git_commit(repo_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=repo_root,
        )
        return result.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


# ─── Public API ───────────────────────────────────────────────────────────────


def compile_artifact(repo_root: Path) -> dict[str, Any]:
    """
    Build the full policy artifact for the current working tree.

    Returns a dict suitable for JSON serialisation and transmission to the
    backend publish/dry-run endpoints.
    """
    schema_version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    manifest, plans, discounts = load_policy_files_from_fs(repo_root)
    body = build_canonical_body(schema_version, manifest, plans, discounts)
    policy_hash = compute_hash(body)

    return {
        **body,
        "git_commit": get_git_commit(repo_root),
        "compiled_at": datetime.now(UTC).isoformat(),
        "policy_hash": policy_hash,
    }


def verify_artifact_hash(artifact: dict[str, Any]) -> bool:
    """
    Re-derive the hash from artifact content and compare against stored hash.

    Returns True if the artifact is self-consistent, False if it has been
    tampered with or was built by a different compiler version.
    """
    body = build_canonical_body(
        artifact["schema_version"],
        artifact["manifest"],
        artifact["plans"],
        artifact["discounts"],
    )
    expected = compute_hash(body)
    return expected == artifact.get("policy_hash", "")
