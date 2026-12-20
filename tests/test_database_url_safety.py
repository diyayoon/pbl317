"""Validasi URL database testing secara murni tanpa membuka koneksi DB."""
import pytest

from tests.conftest import _validasi_test_database_url


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "sqlite://",
        "sqlite:///:memory:",
        "sqlite+pysqlite:///:memory:",
    ],
)
def test_menerima_sqlite_memory(url):
    _validasi_test_database_url(url)


def test_postgres_url_yang_sama_ditolak_lokal_dan_diterima_di_job_ci(monkeypatch):
    url = "postgresql+psycopg://tester:unit-only@127.0.0.1:5432/albis_test"
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_JOB", raising=False)

    with pytest.raises(ValueError, match="TEST_DATABASE_URL ditolak"):
        _validasi_test_database_url(url)

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_JOB", "postgres-test")
    _validasi_test_database_url(url)


def test_alias_service_postgres_diterima_di_job_ci(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_JOB", "postgres-test")

    _validasi_test_database_url(
        "postgresql+psycopg://tester:unit-only@postgres:5432/albis_test"
    )


@pytest.mark.parametrize(
    ("github_actions", "github_job"),
    [("true", "lint-test"), ("false", "postgres-test"), (None, "postgres-test")],
)
@pytest.mark.parametrize("host", ["127.0.0.1", "postgres"])
def test_postgres_ditolak_di_luar_job_ci_postgres(
    monkeypatch, github_actions, github_job, host
):
    if github_actions is None:
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    else:
        monkeypatch.setenv("GITHUB_ACTIONS", github_actions)
    monkeypatch.setenv("GITHUB_JOB", github_job)

    with pytest.raises(ValueError, match="TEST_DATABASE_URL ditolak"):
        _validasi_test_database_url(
            f"postgresql+psycopg://tester:unit-only@{host}:5432/albis_test"
        )


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://tester:unit-only@postgres:5432/albis_prod",
        "postgresql+psycopg://tester:unit-only@db.production.example:5432/albis_test",
        "postgresql+psycopg://tester:unit-only@localhost:5432/albis_test",
        "postgresql+psycopg://tester:unit-only@postgres:5433/albis_test",
        "postgresql://tester:unit-only@postgres:5432/albis_test",
        "postgresql+psycopg2://tester:unit-only@postgres:5432/albis_test",
        "postgresql+psycopg://tester:unit-only@postgres:5432/albis_test?sslmode=require",
        "sqlite:///production.db",
        "not-a-database-url",
        "postgresql+psycopg://tester:unit-only@postgres:not-a-port/albis_test",
    ],
)
def test_menolak_url_di_luar_target_testing_yang_disetujui(url):
    with pytest.raises(ValueError, match="TEST_DATABASE_URL"):
        _validasi_test_database_url(url)


def test_pesan_penolakan_tidak_memuat_user_password_atau_url(monkeypatch):
    from tests import conftest

    url = "postgresql+psycopg://private_user:private_password@external.example:5432/albis_test"
    pesan = []
    monkeypatch.setattr(
        conftest.pytest,
        "exit",
        lambda message, returncode: pesan.append((message, returncode)),
    )

    conftest._pastikan_db_uji_aman(url)

    assert len(pesan) == 1
    assert pesan[0][1] == 2
    assert "TEST_DATABASE_URL ditolak" in pesan[0][0]
    assert "private_user" not in pesan[0][0]
    assert "private_password" not in pesan[0][0]
    assert url not in pesan[0][0]
