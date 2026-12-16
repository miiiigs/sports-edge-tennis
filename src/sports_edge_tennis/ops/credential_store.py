"""Credential persistence and password rotation helpers for PostgreSQL roles.

Two properties this module guarantees:

* secrets are only ever written to a file whose ACL has already been verified
  private for the current user, and the file is re-verified after writing;
* the plaintext password never reaches the server, a statement log or an error
  context: role passwords are applied as a client-computed SCRAM-SHA-256
  verifier (RFC 5802), which is safe to appear in SQL text.

At rest the secret file is DPAPI-protected for the current Windows user. The
plaintext is only materialised in memory while a rotation runs.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

SCRAM_ITERATIONS = 4096
SCRAM_SALT_BYTES = 16


class CredentialStoreError(RuntimeError):
    """Raised when a secret cannot be persisted with verified private access."""


# ---------------------------------------------------------------------------
# SCRAM-SHA-256 verifier (no plaintext ever sent to the database)
# ---------------------------------------------------------------------------


def scram_sha256_verifier(password: str, *, salt: bytes | None = None,
                          iterations: int = SCRAM_ITERATIONS) -> str:
    """Return the exact verifier string PostgreSQL stores in ``rolpassword``."""
    if not password:
        raise CredentialStoreError("empty password cannot be hashed")
    salt = salt or secrets.token_bytes(SCRAM_SALT_BYTES)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    salt_b64 = base64.b64encode(salt).decode("ascii")
    stored_b64 = base64.b64encode(stored_key).decode("ascii")
    server_b64 = base64.b64encode(server_key).decode("ascii")
    return f"SCRAM-SHA-256${iterations}:{salt_b64}${stored_b64}:{server_b64}"


def is_scram_verifier(value: str) -> bool:
    return value.startswith("SCRAM-SHA-256$") and "$" in value and ":" in value


def rotate_role_password(conn, role: str, password: str) -> str:
    """Set a role password without sending or logging the plaintext.

    Returns the verifier fingerprint (SHA-256 of the verifier string), never the
    password or the verifier itself.
    """
    from psycopg import sql

    verifier = scram_sha256_verifier(password)
    conn.execute(
        sql.SQL("ALTER ROLE {} PASSWORD {}").format(
            sql.Identifier(role), sql.Literal(verifier)
        )
    )
    return hashlib.sha256(verifier.encode("ascii")).hexdigest()


def verify_scram_login(dsn_with_password: str, *, role: str) -> bool:
    """Actually authenticate with the supplied credential (real SCRAM handshake).

    Returns ``False`` when the server rejects the credential — a wrong or rotated
    password is the expected negative result, not an exceptional condition. Every
    other connection failure (unreachable host, missing role, protocol error) is
    re-raised so a broken rehearsal cannot be mistaken for a rejected credential.

    PostgreSQL reports a bad password during startup as a FATAL 28P01; psycopg
    surfaces that as ``OperationalError`` with no ``sqlstate`` attached, so the
    diagnostic text is checked as well as the code.
    """
    import psycopg

    try:
        with psycopg.connect(dsn_with_password, connect_timeout=15) as conn:
            current = conn.execute("SELECT current_user").fetchone()[0]
    except psycopg.OperationalError as exc:
        diagnostics = getattr(exc, "diag", None)
        sqlstate = getattr(exc, "sqlstate", None) or getattr(diagnostics, "sqlstate", None)
        message = str(exc).lower()
        if (
            sqlstate == "28P01"
            or "password authentication failed" in message
            or "no password supplied" in message
        ):
            return False
        raise
    return current == role


# ---------------------------------------------------------------------------
# Private file persistence (ACL verified before and after writing)
# ---------------------------------------------------------------------------


def _icacls(path: Path) -> str:
    return subprocess.run(["icacls", str(path)], capture_output=True, text=True).stdout


def _acl_is_private(path: Path) -> tuple[bool, list[str]]:
    """True when only the current user (plus system principals) can read."""
    text = _icacls(path)
    if not text:
        return False, ["icacls returned nothing"]
    problems: list[str] = []
    lowered = text.lower()
    for marker in ("everyone", "builtin\\users", "authenticated users", "codexusers",
                   "users:(", "domain users"):
        if marker in lowered:
            problems.append(f"broad principal present: {marker}")
    # Inherited ACEs mean a parent directory's grants still apply.
    if "inherited" in lowered or "(i)" in lowered:
        problems.append("inherited ACL entry present")
    user = os.environ.get("USERNAME", "")
    if user and user.lower() not in lowered:
        problems.append("current user ACE missing")
    return (not problems), problems


def _restrict_acl(path: Path) -> None:
    if os.name != "nt":
        path.chmod(0o600)
        return
    user = os.environ.get("USERNAME", "")
    subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
        capture_output=True, check=False,
    )


@contextmanager
def private_file(path: Path):
    """Create ``path`` empty, make its ACL private, verify, then yield a handle.

    Content is only written after the ACL check passes, so a secret can never
    land in a world-readable file, not even briefly.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        _restrict_acl(path)
        ok, problems = _acl_is_private(path)
        if not ok:
            raise CredentialStoreError(
                "refusing to persist secret: ACL is not private: " + "; ".join(problems))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            yield handle
    finally:
        if fd >= 0:
            os.close(fd)
    ok, problems = _acl_is_private(path)
    if not ok:  # pragma: no cover - defensive
        path.unlink(missing_ok=True)
        raise CredentialStoreError(
            "secret removed: ACL widened after write: " + "; ".join(problems))


def acl_report(path: Path) -> dict:
    ok, problems = _acl_is_private(Path(path))
    return {"path": str(path), "private": ok, "problems": problems}


# ---------------------------------------------------------------------------
# DPAPI at-rest protection
# ---------------------------------------------------------------------------


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _to_blob(payload: bytes) -> _DataBlob:
    buffer = ctypes.create_string_buffer(payload, len(payload))
    return _DataBlob(len(payload), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def dpapi_protect(data: bytes) -> bytes:
    if sys.platform != "win32":  # pragma: no cover - operator machines are Windows
        raise CredentialStoreError("DPAPI is only available on Windows")
    out = _DataBlob()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(_to_blob(data)), "tennis-credential-store", None, None, None, 0,
        ctypes.byref(out))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def dpapi_unprotect(blob: bytes) -> bytes:
    if sys.platform != "win32":  # pragma: no cover
        raise CredentialStoreError("DPAPI is only available on Windows")
    out = _DataBlob()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(_to_blob(blob)), None, None, None, None, 0, ctypes.byref(out))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def persist_secrets(path: Path, payload: dict[str, str]) -> dict:
    """Persist secrets DPAPI-protected in a private file; return a fingerprint map."""
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    blob = dpapi_protect(raw)
    with private_file(path) as handle:
        handle.write(base64.b64encode(blob).decode("ascii"))
    fingerprints = {name: hashlib.sha256(value.encode()).hexdigest()
                    for name, value in sorted(payload.items())}
    return {"path": str(path), "acl": acl_report(path),
            "fingerprints": fingerprints, "protection": "DPAPI(current user)"}


def load_secrets(path: Path) -> dict[str, str]:
    """Load a secret file; accepts legacy plaintext JSON and DPAPI blobs."""
    text = Path(path).read_text(encoding="utf-8").strip()
    if text.startswith("{"):
        return json.loads(text)
    return json.loads(dpapi_unprotect(base64.b64decode(text)).decode("utf-8"))
