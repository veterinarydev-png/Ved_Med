from app.config import normalize_database_url


def test_normalize_database_url_selects_psycopg3_for_postgres_schemes():
    assert normalize_database_url("postgres://user:pass@host:5432/db") == (
        "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert normalize_database_url("postgresql://user:pass@host:5432/db") == (
        "postgresql+psycopg://user:pass@host:5432/db"
    )


def test_normalize_database_url_requires_tls_for_supabase_endpoints():
    pooled = normalize_database_url(
        "postgresql://postgres.ref:pass@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
    )
    assert pooled.endswith("/postgres?sslmode=require")
    direct = normalize_database_url("postgres://postgres:pass@db.ref.supabase.co:5432/postgres?sslmode=disable")
    assert direct.endswith("/postgres?sslmode=require")


def test_normalize_database_url_preserves_stronger_tls_and_non_supabase_urls():
    assert normalize_database_url(
        "postgresql://user:pass@db.ref.supabase.co/postgres?sslmode=verify-full&sslrootcert=/cert.pem"
    ).endswith("?sslmode=verify-full&sslrootcert=%2Fcert.pem")
    assert normalize_database_url("postgresql://user:pass@localhost:5432/db").endswith(
        "@localhost:5432/db"
    )
    assert normalize_database_url("sqlite:///vetmed.db") == "sqlite:///vetmed.db"



def test_migration_url_prefers_protected_migration_credential(monkeypatch):
    from app.config import get_migration_database_url

    monkeypatch.setenv("VETMED_DATABASE_URL", "postgresql://runtime:runtime-pass@localhost:55432/vetmed")
    monkeypatch.setenv("VETMED_MIGRATION_DATABASE_URL", "postgresql://migrator:migration-pass@localhost:55432/vetmed")
    assert get_migration_database_url() == "postgresql+psycopg://migrator:migration-pass@localhost:55432/vetmed"


def test_migration_url_falls_back_to_runtime_url_for_development_and_ci(monkeypatch):
    from app.config import get_migration_database_url

    monkeypatch.setenv("VETMED_DATABASE_URL", "postgresql://runtime:runtime-pass@localhost:55432/vetmed")
    monkeypatch.delenv("VETMED_MIGRATION_DATABASE_URL", raising=False)
    assert get_migration_database_url() == "postgresql+psycopg://runtime:runtime-pass@localhost:55432/vetmed"
