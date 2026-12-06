from __future__ import annotations

from pathlib import Path


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_cloud_docker_image_contains_postgresql_17_dump_and_restore_tools():
    dockerfile = (_repository_root() / "apps" / "server" / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.12-slim-bookworm" in dockerfile
    assert "bookworm-pgdg" in dockerfile
    assert "postgresql-client-17" in dockerfile
    assert "pg_dump --version" in dockerfile
    assert "pg_restore --version" in dockerfile
    assert "USER vetmed" in dockerfile
    assert "exec uvicorn app.main:app" in dockerfile


def test_render_blueprint_uses_private_temporary_supabase_archive_store():
    blueprint = (_repository_root() / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: docker" in blueprint
    assert "dockerfilePath: ./apps/server/Dockerfile" in blueprint
    assert "dockerContext: ." in blueprint
    assert "autoDeployTrigger: off" in blueprint
    assert "VETMED_BACKUP_STORAGE_BACKEND" in blueprint
    assert "value: supabase" in blueprint
    assert "VETMED_BACKUP_SUPABASE_BUCKET" in blueprint
    assert "value: vetmed-backup-archives" in blueprint
    assert "VETMED_BACKUP_S3_SECRET_ACCESS_KEY" not in blueprint
    assert "SUPABASE_SERVICE_ROLE_KEY" in blueprint
    assert "sync: false" in blueprint



def test_cloud_startup_schema_adoption_accepts_latest_sync_security_revision():
    adoption = (
        _repository_root() / "apps" / "server" / "scripts" / "adopt_supabase_schema.py"
    ).read_text(encoding="utf-8")
    migration = (
        _repository_root() / "apps" / "server" / "migrations" / "versions"
        / "0018_cloud_sync_table_security.py"
    )
    assert migration.is_file()
    assert 'LATEST_REVISION = "0018_cloud_sync_table_security"' in adoption
    assert '"0017_sync_transport_integrity"' in adoption



def test_cloud_readiness_checks_configured_remote_archive_store():
    main_source = (
        _repository_root() / "apps" / "server" / "app" / "main.py"
    ).read_text(encoding="utf-8")
    readiness = main_source.split('@app.get("/health/ready")', 1)[1].split(
        "\n\n", 1
    )[0]
    assert 'BACKUP_STORAGE_BACKEND == "s3"' in readiness
    assert "_get_s3_backup_store().check_read_health()" in readiness



def test_cloud_restore_cli_supports_r2_download_and_remote_recovery_upload():
    backup_tool = (
        _repository_root() / "apps" / "server" / "app" / "backup_tool.py"
    ).read_text(encoding="utf-8")
    cloud_backup = (
        _repository_root() / "apps" / "server" / "app" / "cloud_backup.py"
    ).read_text(encoding="utf-8")
    assert 'restore.add_argument("--from-archive"' in backup_tool
    assert "archive_store.download_file(args.file.name, source_file)" in backup_tool
    assert "recovery_snapshot_callback=" in backup_tool
    assert "recovery_snapshot_callback(recovery)" in cloud_backup



def test_sync_security_migration_revokes_public_api_access():
    migration = (
        _repository_root() / "apps" / "server" / "migrations" / "versions"
        / "0018_cloud_sync_table_security.py"
    ).read_text(encoding="utf-8")
    assert "REVOKE ALL PRIVILEGES ON TABLE" in migration
    assert "FROM PUBLIC" in migration
    assert "SELECT rolname FROM pg_roles" in migration
    assert "if role in existing_api_roles" in migration
    assert "ENABLE ROW LEVEL SECURITY" in migration
    assert 'for role in ("anon", "authenticated")' in migration
    assert "FOR ALL TO {role_sql} USING (false) WITH CHECK (false)" in migration



def test_backup_page_shows_maintenance_restore_commands_for_cloud_and_local():
    page = (
        _repository_root() / "apps" / "desktop" / "src" / "BackupPage.tsx"
    ).read_text(encoding="utf-8")
    assert "--from-archive --confirm-destructive" in page
    assert "python -m app.backup_tool restore" in page
    assert "scripts\\\\restore-backup.ps1" not in page



def test_temporary_supabase_archive_is_chunked_and_has_storage_caps():
    archive_source = (
        _repository_root() / "apps" / "server" / "app" / "backup_storage.py"
    ).read_text(encoding="utf-8")
    assert "_SUPABASE_ARCHIVE_CHUNK_BYTES = 8 * 1024 * 1024" in archive_source
    assert "_SUPABASE_ARCHIVE_MAX_FILE_BYTES = 512 * 1024 * 1024" in archive_source
    assert "_SUPABASE_ARCHIVE_MAX_TOTAL_BYTES = 768 * 1024 * 1024" in archive_source
    assert "_SUPABASE_ARCHIVE_MANIFEST" in archive_source
    assert "manifest_key" in archive_source


def test_supabase_to_r2_migration_round_trip_verifies_before_optional_delete():
    backup_tool = (
        _repository_root() / "apps" / "server" / "app" / "backup_tool.py"
    ).read_text(encoding="utf-8")
    assert 'sub.add_parser("migrate-archive")' in backup_tool
    assert "--delete-source-after-verify" in backup_tool
    assert "source_store.delete(name)" in backup_tool
    assert "sha256(destination_check) != source_digest" in backup_tool



def test_cloud_readiness_checks_temporary_supabase_archive_bucket():
    main_source = (
        _repository_root() / "apps" / "server" / "app" / "main.py"
    ).read_text(encoding="utf-8")
    readiness = main_source.split('@app.get("/health/ready")', 1)[1].split(
        "\n\n", 1
    )[0]
    assert 'BACKUP_STORAGE_BACKEND == "supabase"' in readiness
    assert "_get_supabase_backup_store().check_read_health()" in readiness
