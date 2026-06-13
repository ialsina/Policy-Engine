"""Utilities for loading policy YAML files from the filesystem or a git ref."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import yaml


def load_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_store_config(repo_root: Path) -> dict[str, Any]:
    """
    Load store.yaml from the repo root.

    Returns an empty dict when the file does not exist so callers can safely
    use .get() without branching on existence.
    """
    path = repo_root / "store.yaml"
    if not path.exists():
        return {}
    return load_yaml(path) or {}


def git_show(ref: str, path: str, repo_root: Path) -> str:
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        capture_output=True,
        text=True,
        check=True,
        cwd=repo_root,
    )
    return result.stdout


def git_ls_tree(ref: str, directory: str, repo_root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-tree", "--name-only", ref, f"{directory}/"],
        capture_output=True,
        text=True,
        cwd=repo_root,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip().endswith(".yaml")]


def load_policy_files_from_fs(
    repo_root: Path,
) -> tuple[dict, list[dict], list[dict]]:
    """Load manifest, plans, and discounts from the working tree."""
    manifest = load_yaml(repo_root / "policy-manifest.yaml")

    plans: list[dict] = []
    plans_dir = repo_root / "plans"
    if plans_dir.is_dir():
        for f in sorted(plans_dir.glob("*.yaml")):
            plans.append(load_yaml(f))

    discounts: list[dict] = []
    discounts_dir = repo_root / "discounts"
    if discounts_dir.is_dir():
        for f in sorted(discounts_dir.glob("*.yaml")):
            discounts.append(load_yaml(f))

    return manifest, plans, discounts


def load_policy_files_from_git(
    ref: str,
    repo_root: Path,
) -> tuple[dict, list[dict], list[dict]]:
    """Load manifest, plans, and discounts from a git ref without checkout."""
    manifest = yaml.safe_load(git_show(ref, "policy-manifest.yaml", repo_root))

    plans: list[dict] = []
    for path in git_ls_tree(ref, "plans", repo_root):
        plans.append(yaml.safe_load(git_show(ref, path, repo_root)))

    discounts: list[dict] = []
    for path in git_ls_tree(ref, "discounts", repo_root):
        discounts.append(yaml.safe_load(git_show(ref, path, repo_root)))

    return manifest, plans, discounts
