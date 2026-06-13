# policy-engine

**Manage subscription plan policies as code.**

Define plans, discounts, and entitlements in YAML. Validate them through a 10-stage pipeline — structural, semantic, versioning, and backend dry-run checks. Compile a deterministic, GPG-auditable artifact and publish it to your store backend with a single `policy publish` command.

Works with any online store domain. Entitlement vocabulary is fully store-defined via a JSON Schema extension file.

`policy-engine` is the framework layer used by each store's `store-policy` repository. It provides the `policy` CLI and a set of validators, a deterministic artifact compiler, and GPG commit-trust verification. Store-specific business rules (plan entitlements, prices, discounts) live entirely in the store repository — not here.

---

## Architecture

```
policy-engine          ← this package (PyPI)
policy-ci-templates    ← GitLab CI job templates (include: compatible)
store-policy-template  ← GitLab template repository for new stores
{store}/store-policy   ← per-store data repository (plans, discounts, manifest)
```

Each store repository installs `policy-engine`, adds a `store.yaml` identity file, and optionally extends the plan schema with a `schema/entitlements-extension.json`.

---

## Installation

```bash
pip install policy-engine
```

Or in editable mode from a store repository that depends on it:

```bash
pip install -e path/to/policy-engine
```

---

## CLI reference

```
policy [--repo-root DIR] <command>

Commands:
  validate integrity     Stage 2: file/slug cross-reference integrity
  validate schema        Stage 3: JSON Schema + entitlements extension
  validate contracts     Stage 4: optional contracts schema sync
  validate semantic      Stage 5: domain-agnostic business rules
  validate version       Stage 7: monotonic version numbers vs origin/main
  validate all           Stages 2–7 in sequence

  compile [-o FILE]      Build canonical policy artifact + policy_hash
  gpg-check [--ref REF]  Verify HEAD commit GPG signature

  dry-run   --artifact FILE --backend-url URL --token TOKEN
  publish   --artifact FILE --backend-url URL --token TOKEN
  verify-status --artifact FILE --backend-url URL --token TOKEN
```

`--repo-root` defaults to the current working directory. Run all commands from the store repository root.

---

## Store repository layout

A conforming store repository must contain:

```
store.yaml                          # store identity and config
policy-manifest.yaml                # global policy settings + active slugs
VERSION                             # policy schema semver (e.g. 0.1.0)
plans/<slug>.yaml                   # one file per plan
discounts/<slug>.yaml               # one file per discount
env-overrides/<environment>.yaml    # payment processor IDs (not in artifact)
schema/entitlements-extension.json  # store-specific entitlement fields (optional)
```

See [`store-policy-template`](../store-policy-template) for a ready-to-use starting point.

---

## Entitlements extension

The base `plan.schema.json` accepts any key-value pairs in the `entitlements` block (`additionalProperties: { type: [number, integer, boolean, string, null] }`). Stores add field-level constraints via `schema/entitlements-extension.json`:

```json
{
  "required": ["api_calls_per_month", "seats"],
  "properties": {
    "api_calls_per_month": { "type": ["integer", "null"], "minimum": 0 },
    "seats": { "type": "integer", "minimum": 1 }
  }
}
```

The engine merges this with the base schema using `allOf` at validation time.

---

## Backend API contract

The store's backend must implement three endpoints:

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/internal/policy/dry-run` | Simulate import, return `{ success, policy_hash, warnings }` |
| `POST` | `/internal/policy/publish` | Persist policy, return `{ success, release_id }` |
| `GET`  | `/internal/policy/status`  | Return `{ active_policy_hash, release_id }` |

All endpoints require a `Authorization: Bearer <token>` header.

---

## store.yaml reference

```yaml
name: My Store                      # store display name
backend_url: https://api.mystore.com  # overridable by POLICY_BACKEND_URL CI var
gpg_keyring_env: GPG_OPERATOR_KEYRING # CI variable holding base64 GPG keys
contracts_dir: ../protocol-contracts  # optional: external contracts repo path
```

---

## Audit trail

Policy changes are audited via:

1. **Git history** — structured commit messages (`policy(<scope>): <desc> [effective YYYY-MM-DD]`)
2. **GPG signed commits** — verified in CI Stage 1
3. **`policy_hash`** — SHA-256 of the canonical artifact body; stored in `PolicyRelease`
4. **Backend `PolicyRelease` rows** — `policy_hash`, `git_commit`, `published_at`
