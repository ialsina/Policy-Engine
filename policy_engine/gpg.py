"""
GPG commit-trust verification.

Checks that the specified ref is GPG-signed by a key contained in the CI
operator keyring.

This deliberately does not rely on GPG's web-of-trust model.  CI treats
"public key was imported from GPG_OPERATOR_KEYRING" as the trust root.

CI setup
--------
Operator public keys are stored in the protected CI variable GPG_OPERATOR_KEYRING
(base64-encoded ASCII-armoured public key material) and imported into an isolated
keyring before this check runs:

    apt-get install -y gnupg git
    export GNUPGHOME="$(mktemp -d)"
    chmod 700 "$GNUPGHOME"
    : "${GPG_OPERATOR_KEYRING:?GPG_OPERATOR_KEYRING is required}"
    echo "$GPG_OPERATOR_KEYRING" | base64 -d | gpg --batch --import
    policy gpg-check --ref HEAD

Adding a new operator
---------------------
Export the operator's public key and append it to the ASCII-armoured public
keys stored in GPG_OPERATOR_KEYRING.  The CI job imports these keys into an
ephemeral GPG keyring before verification:

    gpg --export --armor <key-id>
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def verify_commit(ref: str = "HEAD", repo_root: Path | None = None) -> bool:
    """Return True iff *ref* has a valid GPG signature made by a key in the CI operator keyring."""
    result = subprocess.run(
        ["git", "verify-commit", ref],
        capture_output=True,
        text=True,
        cwd=repo_root,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        if detail:
            print(detail, file=sys.stderr)
        return False

    return True


def check_commit_trust(ref: str = "HEAD", repo_root: Path | None = None) -> bool:
    """
    Return True iff the commit at *ref* is GPG-signed by a key in the CI
    operator keyring.

    Assumes operator public keys were imported into an isolated GNUPGHOME
    beforehand (see CI setup above).  Prints a human-readable result line and
    errors to stderr.
    """
    if not verify_commit(ref, repo_root):
        print(
            f"  FAIL  Commit {ref!r} has no valid GPG signature from a key in the "
            "CI operator keyring",
            file=sys.stderr,
        )
        return False

    print(f"  OK    Commit {ref!r} signed by a key in the CI operator keyring")
    return True
