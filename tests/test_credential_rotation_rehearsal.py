"""Disposable-cluster proof of the credential rotation mechanics.

This does not rotate a production role. It proves that a role password can be
changed through a client-computed SCRAM verifier and that the old credential is
then rejected while the new one authenticates over TCP.
"""
from __future__ import annotations

import psycopg
import pytest

from sports_edge_tennis.ops.credential_store import (
    rotate_role_password,
    verify_scram_login,
)


def _dsn(postgres_dsn: str, *, role: str, password: str) -> str:
    from psycopg.conninfo import make_conninfo

    return make_conninfo(
        postgres_dsn, user=role, password=password, dbname="postgres")


@pytest.fixture()
def lab_role(postgres_dsn: str):
    role = "rotation_lab"
    admin = psycopg.connect(postgres_dsn, autocommit=True)
    admin.execute(f"DROP ROLE IF EXISTS {role}")
    admin.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'old-lab-password'")
    yield role, admin
    admin.execute(f"DROP ROLE IF EXISTS {role}")
    admin.close()


def test_rotation_accepts_new_and_rejects_old(postgres_dsn, lab_role):
    role, admin = lab_role
    trust_loopback = admin.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_hba_file_rules "
        "WHERE type='host' AND auth_method='trust' "
        "AND address IN ('127.0.0.1','::1'))"
    ).fetchone()[0]
    if trust_loopback:
        pytest.skip("loopback is trust; rejection requires a scram TCP path")

    fingerprint = rotate_role_password(admin, role, "new-lab-password")
    assert len(fingerprint) == 64

    assert verify_scram_login(
        _dsn(postgres_dsn, role=role, password="new-lab-password"), role=role)
    assert not verify_scram_login(
        _dsn(postgres_dsn, role=role, password="old-lab-password"), role=role)


def test_old_verifier_is_not_retained_in_plaintext(postgres_dsn, lab_role):
    role, admin = lab_role
    rotate_role_password(admin, role, "new-lab-password")
    stored = admin.execute(
        "SELECT rolpassword FROM pg_authid WHERE rolname=%s", (role,)
    ).fetchone()[0]
    assert stored.startswith("SCRAM-SHA-256$")
    assert "new-lab-password" not in stored
def test_unknown_role_is_a_rejected_credential_not_a_crash(postgres_dsn):
    """A failed login is a negative result; it must not raise out of the helper."""
    dsn = _dsn(postgres_dsn, role="no_such_role_xyz", password="irrelevant")
    assert verify_scram_login(dsn, role="no_such_role_xyz") is False


def test_unreachable_server_still_raises_rather_than_reporting_a_rejection():
    """Only authentication failures become False; transport failures stay loud."""
    import psycopg
    from psycopg.conninfo import make_conninfo

    dsn = make_conninfo("", user="lab", password="lab", dbname="postgres",
                        host="127.0.0.1", port=1, connect_timeout=3)
    with pytest.raises(psycopg.OperationalError):
        verify_scram_login(dsn, role="lab")