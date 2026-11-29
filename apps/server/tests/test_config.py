from app.config import normalize_database_url


def test_normalize_database_url_selects_psycopg3_for_postgres_schemes():
    assert normalize_database_url("postgres://user:pass@host:5432/db") == (
        "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert normalize_database_url("postgresql://user:pass@host:5432/db") == (
        "postgresql+psycopg://user:pass@host:5432/db"
    )


def test_normalize_database_url_preserves_explicit_driver_and_sqlite():
    assert normalize_database_url("postgresql+psycopg://user:pass@host/db") == (
        "postgresql+psycopg://user:pass@host/db"
    )
    assert normalize_database_url("sqlite:///vetmed.db") == "sqlite:///vetmed.db"
