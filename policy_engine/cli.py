"""
policy-engine CLI

Usage
-----
policy validate integrity            Stage 2: file/slug integrity
policy validate schema               Stage 3: JSON schema
policy validate contracts            Stage 3b: contracts schema sync (optional)
policy validate semantic             Stage 4: business rules
policy validate version [--base-ref] Stage 6: version monotonicity
policy validate all                  Stages 2-6 (except compile & GPG)
policy compile [-o FILE]             Stage 5: build canonical artifact
policy gpg-check [--ref HEAD]        Stage 1: GPG commit trust
policy dry-run   --artifact FILE --backend-url URL --token TOKEN
policy publish   --artifact FILE --backend-url URL --token TOKEN
policy verify-status --artifact FILE --backend-url URL --token TOKEN

The command is designed to run from the policy store repository root.
All paths are resolved relative to CWD unless --repo-root is provided.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _resolve_repo_root(args: argparse.Namespace) -> Path:
    """Return the policy repo root: explicit --repo-root, else CWD."""
    explicit = getattr(args, "repo_root", None)
    if explicit:
        return Path(explicit).resolve()
    return Path.cwd()


def _print_result(result) -> None:  # type: ignore[no-untyped-def]
    result.print_report()


def _exit(result) -> int:  # type: ignore[no-untyped-def]
    return 0 if result.passed else 1


# ─── Validate subcommands ─────────────────────────────────────────────────────


def cmd_validate_integrity(args: argparse.Namespace) -> int:
    from .validators.integrity import validate_integrity

    result = validate_integrity(_resolve_repo_root(args))
    _print_result(result)
    return _exit(result)


def cmd_validate_schema(args: argparse.Namespace) -> int:
    from .validators.schema import validate_schema

    result = validate_schema(_resolve_repo_root(args))
    _print_result(result)
    return _exit(result)


def cmd_validate_contracts(args: argparse.Namespace) -> int:
    from .validators.contracts import validate_contracts

    contracts_dir = getattr(args, "contracts_dir", None)
    artifact_path = getattr(args, "artifact", None)
    result = validate_contracts(
        repo_root=_resolve_repo_root(args),
        contracts_dir=Path(contracts_dir) if contracts_dir else None,
        artifact_path=Path(artifact_path) if artifact_path else None,
    )
    _print_result(result)
    return _exit(result)


def cmd_validate_semantic(args: argparse.Namespace) -> int:
    from .validators.semantic import validate_semantic

    result = validate_semantic(_resolve_repo_root(args))
    _print_result(result)
    return _exit(result)


def cmd_validate_version(args: argparse.Namespace) -> int:
    from .validators.version import validate_versions

    result = validate_versions(
        base_ref=getattr(args, "base_ref", None),
        repo_root=_resolve_repo_root(args),
    )
    _print_result(result)
    return _exit(result)


def cmd_validate_all(args: argparse.Namespace) -> int:
    codes = [
        cmd_validate_integrity(args),
        cmd_validate_schema(args),
        cmd_validate_contracts(args),
        cmd_validate_semantic(args),
        cmd_validate_version(args),
    ]
    return max(codes)


# ─── Compile ──────────────────────────────────────────────────────────────────


def cmd_compile(args: argparse.Namespace) -> int:
    from .compiler import compile_artifact

    artifact = compile_artifact(_resolve_repo_root(args))
    payload = json.dumps(artifact, indent=2, default=str)

    output_path: str | None = getattr(args, "output", None)
    if output_path:
        Path(output_path).write_text(payload, encoding="utf-8")
        print(f"Artifact written to {output_path}")
        print(f"policy_hash: {artifact['policy_hash']}")
        print(f"plans:       {len(artifact['plans'])}")
        print(f"discounts:   {len(artifact['discounts'])}")
    else:
        print(payload)

    return 0


# ─── GPG check ────────────────────────────────────────────────────────────────


def cmd_gpg_check(args: argparse.Namespace) -> int:
    from .gpg import check_commit_trust

    ref: str = getattr(args, "ref", "HEAD")
    print(f"=== GPG trust verification ({ref}) ===")
    ok = check_commit_trust(ref=ref, repo_root=_resolve_repo_root(args))
    if not ok:
        return 1
    return 0


# ─── Backend API calls ────────────────────────────────────────────────────────


def _load_artifact(artifact_path: str) -> dict | None:
    path = Path(artifact_path)
    if not path.exists():
        print(f"ERROR: artifact file not found: {path}", file=sys.stderr)
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _api_post(url: str, token: str, body: dict, timeout: int = 30) -> tuple[int, dict]:
    import requests

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    resp = requests.post(url, json=body, headers=headers, timeout=timeout)
    try:
        data = resp.json()
    except ValueError:
        data = {"_raw": resp.text}
    return resp.status_code, data


def _api_get(url: str, token: str, timeout: int = 30) -> tuple[int, dict]:
    import requests

    headers = {"Authorization": f"Bearer {token}"}
    resp = requests.get(url, headers=headers, timeout=timeout)
    try:
        data = resp.json()
    except ValueError:
        data = {"_raw": resp.text}
    return resp.status_code, data


def cmd_dry_run(args: argparse.Namespace) -> int:
    artifact = _load_artifact(args.artifact)
    if artifact is None:
        return 1

    expected_hash = artifact["policy_hash"]
    url = f"{args.backend_url.rstrip('/')}/internal/policy/dry-run"

    print("=== Dry-run publication ===")
    print(f"  Endpoint:      {url}")
    print(f"  Expected hash: {expected_hash}")

    try:
        status, body = _api_post(url, args.token, artifact)
    except Exception as exc:
        print(f"  FAIL  Connection error: {exc}", file=sys.stderr)
        return 1

    if status != 200:
        print(f"  FAIL  HTTP {status}: {body}", file=sys.stderr)
        return 1

    if not body.get("success"):
        print(f"  FAIL  Backend reported failure: {body.get('error', body)}", file=sys.stderr)
        return 1

    returned_hash = body.get("policy_hash", "")
    if returned_hash != expected_hash:
        print(
            f"  FAIL  Hash mismatch:\n"
            f"    Expected: {expected_hash}\n"
            f"    Returned: {returned_hash}",
            file=sys.stderr,
        )
        return 1

    print("  OK    Dry-run accepted — hash verified")
    for w in body.get("warnings", []):
        print(f"  WARN  {w}")

    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    artifact = _load_artifact(args.artifact)
    if artifact is None:
        return 1

    url = f"{args.backend_url.rstrip('/')}/internal/policy/publish"

    print("=== Publishing policy ===")
    print(f"  Endpoint:      {url}")
    print(f"  Hash:          {artifact['policy_hash']}")

    try:
        status, body = _api_post(url, args.token, artifact, timeout=60)
    except Exception as exc:
        print(f"  FAIL  Connection error: {exc}", file=sys.stderr)
        return 1

    if status not in (200, 201):
        print(f"  FAIL  HTTP {status}: {body}", file=sys.stderr)
        return 1

    if not body.get("success"):
        print(f"  FAIL  Backend reported failure: {body.get('error', body)}", file=sys.stderr)
        return 1

    print(f"  OK    Published — release_id={body.get('release_id')}")
    return 0


def cmd_verify_status(args: argparse.Namespace) -> int:
    artifact = _load_artifact(args.artifact)
    if artifact is None:
        return 1

    expected_hash = artifact["policy_hash"]
    expected_plans = len(artifact.get("plans", []))
    expected_discounts = len(artifact.get("discounts", []))

    url = f"{args.backend_url.rstrip('/')}/internal/policy/status"

    print("=== Publication verification ===")

    try:
        status, body = _api_get(url, args.token)
    except Exception as exc:
        print(f"  FAIL  Connection error: {exc}", file=sys.stderr)
        return 1

    if status != 200:
        print(f"  FAIL  HTTP {status}: {body}", file=sys.stderr)
        return 1

    active_hash = body.get("active_policy_hash")
    release_id = body.get("release_id")

    print(f"  Expected hash:      {expected_hash}")
    print(f"  Active hash:        {active_hash}")
    print(f"  Release ID:         {release_id}")
    print(f"  Artifact plans:     {expected_plans}")
    print(f"  Artifact discounts: {expected_discounts}")

    if active_hash != expected_hash:
        print(
            "  FAIL  Hash mismatch after publication",
            file=sys.stderr,
        )
        return 1

    print("  OK    active_policy_hash matches artifact")
    print(f"  OK    release_id={release_id}")
    return 0


# ─── Argument parser ──────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="policy",
        description="policy-engine — validate, compile, and publish store subscription policies.",
    )
    parser.add_argument(
        "--repo-root",
        metavar="DIR",
        default=None,
        help="Policy store repository root (default: current working directory)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ── validate ──────────────────────────────────────────────────────────────
    val = sub.add_parser("validate", help="Run validation checks")
    val_sub = val.add_subparsers(dest="validator", required=True)
    val_sub.add_parser("integrity", help="Stage 2: file/slug integrity")
    val_sub.add_parser("schema", help="Stage 3: JSON schema + entitlements extension")
    contracts_p = val_sub.add_parser(
        "contracts",
        help="Stage 3b: optional contracts schema sync and artifact validation",
    )
    contracts_p.add_argument(
        "--contracts-dir",
        default=None,
        metavar="DIR",
        help="External contracts repo root (default: resolved from store.yaml or submodule)",
    )
    contracts_p.add_argument(
        "--artifact",
        default=None,
        metavar="FILE",
        help="Also validate a compiled artifact against artifact.schema.json",
    )
    val_sub.add_parser("semantic", help="Stage 4: business rules")
    ver_p = val_sub.add_parser("version", help="Stage 6: version monotonicity")
    ver_p.add_argument(
        "--base-ref",
        default=None,
        metavar="REF",
        help="Base git ref to compare against (default: origin/main)",
    )
    val_sub.add_parser("all", help="Run stages 2–6 in sequence")

    # ── compile ───────────────────────────────────────────────────────────────
    compile_p = sub.add_parser("compile", help="Stage 5: build canonical artifact")
    compile_p.add_argument(
        "-o",
        "--output",
        metavar="FILE",
        help="Write artifact JSON to FILE (default: stdout)",
    )

    # ── gpg-check ─────────────────────────────────────────────────────────────
    gpg_p = sub.add_parser(
        "gpg-check",
        help="Stage 1: verify commit signature against the CI operator keyring",
    )
    gpg_p.add_argument("--ref", default="HEAD", help="Git ref to verify (default: HEAD)")

    # ── dry-run / publish / verify-status ─────────────────────────────────────
    def _add_backend_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--artifact", required=True, metavar="FILE")
        p.add_argument("--backend-url", required=True, metavar="URL")
        p.add_argument("--token", required=True, metavar="TOKEN")

    dr_p = sub.add_parser("dry-run", help="Stage 7: backend dry-run")
    _add_backend_args(dr_p)

    pub_p = sub.add_parser("publish", help="Publish policy to backend")
    _add_backend_args(pub_p)

    vs_p = sub.add_parser("verify-status", help="Verify published hash via status endpoint")
    _add_backend_args(vs_p)

    return parser


# ─── Entry point ──────────────────────────────────────────────────────────────


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    dispatch = {
        ("validate", "integrity"): cmd_validate_integrity,
        ("validate", "schema"): cmd_validate_schema,
        ("validate", "contracts"): cmd_validate_contracts,
        ("validate", "semantic"): cmd_validate_semantic,
        ("validate", "version"): cmd_validate_version,
        ("validate", "all"): cmd_validate_all,
        ("compile", None): cmd_compile,
        ("gpg-check", None): cmd_gpg_check,
        ("dry-run", None): cmd_dry_run,
        ("publish", None): cmd_publish,
        ("verify-status", None): cmd_verify_status,
    }

    key = (args.command, getattr(args, "validator", None))
    fn = dispatch.get(key)
    if fn:
        sys.exit(fn(args))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
