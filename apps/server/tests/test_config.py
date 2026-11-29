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
