from __future__ import annotations

from pathlib import Path


def _first_run_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    path = repository_root / "scripts" / "first-run-local-server.ps1"
    return path.read_text(encoding="utf-8")


def test_postgres_installer_credentials_are_written_to_a_protected_option_file():
    script = _first_run_script()
    assert "postgres-install-options.ini" in script
    assert "Set-RestrictedAcl -Path $postgresOptionFile" in script
    assert "superpassword=$pgSuperPassword" in script
    assert "servicepassword=$pgServicePassword" in script
    assert '--superpassword $pgSuperPassword' not in script
    assert '--servicepassword $pgServicePassword' not in script
    assert r"""$installerArguments = '--mode unattended --unattendedmodeui none --debuglevel 4 --optionfile "' +""" in script
    assert 'Start-Process -FilePath $PostgresInstallerPath' in script
    assert 'RedirectStandardOutput $installerStdout' in script
    assert 'RedirectStandardError $installerStderr' in script
    assert '--debugtrace "' in script
    assert '$installerProcess.ExitCode' in script
    assert 'Diagnostics are retained under the protected folder' in script
    assert 'for ($attempt = 1; $attempt -le 40; $attempt++)' in script
    assert "--superpassword $pgSuperPassword" not in script
    assert "--servicepassword $pgServicePassword" not in script
    assert "Remove-Item -LiteralPath $postgresOptionFile" in script


def test_local_setup_requires_postgresql_17_client_and_server():
    script = _first_run_script()
    assert r"$psqlClientVersion -notmatch '\(PostgreSQL\)\s+17\.'" in script
    assert "SHOW server_version_num" in script
    assert "[int]$serverVersionText -lt 170000" in script
    assert "[int]$serverVersionText -ge 180000" in script


def test_first_run_handles_a_missing_database_as_an_empty_psql_result():
    script = _first_run_script()
    assert '$dbExistsOutput = @(& $Psql' in script
    assert '$dbExistsExitCode = $LASTEXITCODE' in script
    assert '$dbExists = ($dbExistsOutput -join [Environment]::NewLine).Trim()' in script
    assert '$dbExists -ne \'1\'' in script
    assert 'empty psql' in script


def test_first_run_never_adopts_postgresql_service_by_name_only():
    script = _first_run_script()
    assert "Get-CimInstance -ClassName Win32_Service -Filter \"Name='$PostgresServiceName'\"" in script
    assert "$expectedPgCtlPath = [IO.Path]::GetFullPath((Join-Path $PostgresBin 'pg_ctl.exe'))" in script
    assert "$expectedDataPath = [IO.Path]::GetFullPath($PostgresDataDirectory)" in script
    assert "$managedServiceDetails.StartName" in script
    assert "The existing '$PostgresServiceName' service does not point to the Vet med isolated PostgreSQL installation/data directory" in script
    assert "SHOW data_directory" in script
    assert "SHOW port" in script

def test_first_run_forces_postgresql_loopback_listener_and_acceptance_checks_it():
    script = _first_run_script()
    assert "SHOW listen_addresses" in script
    assert "ALTER SYSTEM SET listen_addresses = '127.0.0.1'" in script
    assert "Restart-Service -Name $PostgresServiceName" in script
    assert "PostgreSQL is restricted to 127.0.0.1" in script
    repository_root = Path(__file__).resolve().parents[3]
    acceptance = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "$listenAddresses -cne '127.0.0.1'" in acceptance
    assert "Get-NetTCPConnection -State Listen -LocalPort $PostgresPort" in acceptance

def test_local_setup_separates_database_owner_and_restricted_runtime_login():
    script = _first_run_script()
    assert "SELECT pg_get_userbyid(datdba)" in script
    assert "$dbOwner -cne 'vetmed'" in script
    assert "database-app.secret" in script
    assert "database-runtime.secret" in script
    assert "database-migration-url.secret" in script
    assert "CREATE ROLE vetmed_app" in script
    assert "NOINHERIT BYPASSRLS" in script
    assert "vetmed_app WITH LOGIN" in script
    assert "-U vetmed_app -d vetmed" in script
    assert "SELECT current_user" in script
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES" in script
    assert "GRANT USAGE, SELECT ON ALL SEQUENCES" in script
    assert "REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM vetmed_app" in script
    assert "REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM vetmed_app" in script
    assert "GRANT EXECUTE ON ALL FUNCTIONS" not in script
    assert "CREATE TABLE public.vetmed_runtime_ddl_must_fail" in script
    assert "permission denied for schema public" in script
    assert "runtimeDdlOutput" in script
    assert "$runtimeDdlStartInfo = New-Object System.Diagnostics.ProcessStartInfo" in script
    assert "$runtimeDdlStartInfo.RedirectStandardError = $true" in script
    assert "$runtimeDdlStartInfo.RedirectStandardOutput = $true" in script
    assert "$runtimeDdlProcess.WaitForExit()" in script
    assert "$runtimeDdlExit = $runtimeDdlProcess.ExitCode" in script
    assert "$runtimeDdlStderr = $runtimeDdlProcess.StandardError.ReadToEnd()" in script
    assert "range(180)" in script


def test_local_setup_does_not_replace_a_partial_clinic_ca_automatically():
    script = _first_run_script()
    assert "$certificatePresent -notcontains $true" in script
    assert "$certificatePresent -contains $false" in script
    assert "avoid silently replacing the clinic CA" in script


def test_first_run_acl_preserves_exact_setup_identity_for_logs_and_certificate_access():
    script = _first_run_script()
    assert "WindowsIdentity]::GetCurrent()" in script
    assert "$setupSid = $setupIdentity.User.Value" in script
    assert '"*${setupSid}:(OI)(CI)F"' in script
    assert '"*${setupSid}:F"' in script
    assert '"*${certificateSetupSid}:(OI)(CI)F"' in script
    assert '"*${certificateSetupSid}:F"' in script
    assert "$certificateFilePaths = @(" in script
    assert "foreach ($certificateFilePath in $certificateFilePaths)" in script
    assert "icacls.exe $certificateFilePath /inheritance:r /grant:r" in script
    assert "The setup identity '$certificateSetupSid' cannot read the public clinic CA" in script
    assert "Set-RestrictedAcl -Path $SetupLog" in script


def test_first_run_applies_explicit_restricted_acl_to_every_certificate_file():
    script = _first_run_script()
    file_acl_start = script.index("$certificateFilePaths = @(")
    file_acl_end = script.index("# Verify the exact setup identity", file_acl_start)
    file_acl = script[file_acl_start:file_acl_end]

    assert "$serverCertificate" in file_acl
    assert "$serverKey" in file_acl
    assert "$rootCertificate" in file_acl
    assert "$rootKey" in file_acl
    assert "$rootDerCertificate" in file_acl
    assert "'*S-1-5-18:F'" in file_acl
    assert "'*S-1-5-32-544:F'" in file_acl
    assert '"*${certificateSetupSid}:F"' in file_acl
    assert "/inheritance:r /grant:r" in file_acl
    assert "/T /C" not in file_acl

def test_local_setup_imports_and_verifies_clinic_ca_in_local_machine_root_store():
    repository_root = Path(__file__).resolve().parents[3]
    script = _first_run_script()
    assert "X509Certificate2]::new($rootDerCertificate)" in script
    assert "$rootDerCertificate = Join-Path $certDirectory 'vetmed-root-ca.cer'" in script
    assert "Remove-Item -LiteralPath $rootDerCertificate -Force" not in script
    acceptance = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "$clinicCaPath = Join-Path $ServerRoot 'certs\\vetmed-root-ca.cer'" in acceptance
    assert "The generated clinic root certificate is not marked as a CA certificate." in script
    assert "Import-Module (Join-Path $PSScriptRoot 'VetMedCertificateTrust.psm1')" in script
    assert "$null = Install-VetMedRootCertificate -CertificatePath $rootDerCertificate" in script
    assert "LocalMachine\\Root" in script
    assert "CurrentUser\\Root" not in script
    assert "certutil.exe" not in script

    module = (repository_root / "scripts" / "VetMedCertificateTrust.psm1").read_text(encoding="utf-8")
    assert "X509Store]::new(" in module
    assert "StoreLocation]::LocalMachine" in module
    assert "OpenFlags]::ReadWrite" in module
    assert "FindByThumbprint" in module
    assert "ToBase64String($_.RawData)" in module
    assert "ElevatedAdministrator" in module
    assert "HRESULT=0x" in module
    assert "CurrentUser" not in module


def test_join_client_imports_the_confirmed_clinic_ca_into_local_machine_root_store():
    script = _join_clinic_script()
    assert "X509Certificate2]::new($CaFile)" in script
    assert "The clinic certificate verification code did not match" in script
    assert "Import-Module (Join-Path $PSScriptRoot 'VetMedCertificateTrust.psm1')" in script
    assert "$null = Install-VetMedRootCertificate -CertificatePath $CaFile" in script
    assert "LocalMachine\\Root" in script
    assert "CurrentUser\\Root" not in script
    assert "certutil.exe" not in script


def test_first_run_windows_acceptance_checks_tls_as_a_temporary_standard_user():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "New-LocalUser" in script
    assert "Start-Process" in script and "-Credential $credential" in script
    assert "WindowsBuiltInRole]::Administrator" in script
    assert "'__API_URL__'" in script
    assert "$probeBody = $probeBody.Replace" in script
    assert "VETMED_TEST_API_URL" not in script
    assert "Invoke-RestMethod" in script
    assert "Remove-LocalUser" in script


def test_standard_user_probe_resolves_diagnostic_path_before_template_substitution():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    create_root = script.index("$probeRoot = Join-Path $env:PUBLIC")
    set_result_path = script.index("$probeResult = Join-Path $probeRoot 'result.log'")
    substitute_result_path = script.index("Replace('__RESULT_PATH__', $probeResult)")
    write_probe_script = script.index("[IO.File]::WriteAllText($probeScript, $probeBody")
    assert create_root < set_result_path < substitute_result_path < write_probe_script
    assert "$runnerSid = $runnerIdentity.User.Value" in script
    assert "$runnerAce = '*' + $runnerSid + ':(OI)(CI)F'" in script
    assert "'*S-1-5-18:(OI)(CI)F'" in script
    assert "'*S-1-5-32-544:(OI)(CI)F'" in script
    assert '"*$($standardSid):(OI)(CI)M"' in script
    assert "Write-Output $successMessage" in script
    assert "Could not read standard-user probe diagnostics from" in script
    assert '[Console]::Error.WriteLine($diagnostic)' in script
    assert "-RedirectStandardOutput $probeStdOut" in script
    assert "-RedirectStandardError $probeStdErr" in script
    assert "without a readable PASS marker in stdout or its result file" in script


def test_standard_user_acceptance_probes_the_generated_server_lan_address():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "Vet med\\VetMed-Clinic-Join.zip" in script
    assert "GetEntry('clinic.json')" in script
    assert "$clinicJoinInfo.server_ip" in script
    assert "$clinicJoinInfo.api_port" in script
    assert "$lanApiUrl = 'https://{0}:{1}/health/ready'" in script
    assert "$lanHealth = Invoke-RestMethod -Uri '__LAN_API_URL__'" in script
    assert "server-LAN-address HTTPS probe" in script
    assert "not represented as a second-device LAN acceptance test" in script


def test_separate_windows_lan_client_acceptance_requires_a_different_device_and_checks_api_and_db_isolation():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "tests" / "windows" / "acceptance" / "lan-client-acceptance.ps1").read_text(encoding="utf-8")
    assert "Get-NetIPAddress -AddressFamily IPv4" in script
    assert "Run this acceptance test on a different Windows client device." in script
    assert "LocalMachine" in script and "StoreName]::Root" in script
    assert "GetHostAddresses" in script
    assert "https://$($clinic.hostname)" in script
    assert "serverIp):$apiPort/health/ready" in script
    assert "/api/public/clinic" in script
    assert "ConcurrentRequests" in script and "Task]::WhenAll" in script
    assert "PostgreSQL port 55432 is reachable from the LAN client" in script
    assert "No patient records or credentials were created or changed." in script


def test_windows_reboot_acceptance_requires_explicit_restart_and_checks_full_os_boot():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "tests" / "windows" / "acceptance" / "reboot-recovery-acceptance.ps1").read_text(encoding="utf-8")
    assert "ArmAndRestart" in script and "AfterReboot" in script
    assert "Restart-Computer -Force" in script
    assert "New-ScheduledTaskTrigger -AtStartup" in script
    assert "New-ScheduledTaskPrincipal -UserId 'SYSTEM'" in script
    assert "LastBootUpTime" in script and "armed_at_utc" in script
    assert "Pre-reboot baseline is not healthy" in script
    assert "is not assigned to this machine" in script
    assert "VetMedPostgreSQL17" in script and "VetMed API" in script
    assert "health/ready" in script
    assert "Write-RebootReport -Status 'PASS'" in script
    assert "Write-RebootReport -Status 'FAIL'" in script


def _join_clinic_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    path = repository_root / "scripts" / "join-clinic.ps1"
    return path.read_text(encoding="utf-8")


def test_join_client_is_marked_ready_only_after_successful_api_probe():
    script = _join_clinic_script()
    assert "$apiReady = $false" in script
    assert "$apiReady = $true" in script
    assert "if ($Health.status -eq 'ready')" in script
    assert "if ($apiReady)" in script
    assert "[CONFIGURED - NOT VERIFIED]" in script
    assert "exit 2" in script
    assert script.index("if ($apiReady)") < script.index("[READY]")


def test_local_setup_removes_sensitive_sql_file_even_when_psql_fails():
    script = _first_run_script()
    assert "try {\n    Invoke-Psql -Arguments" in script
    assert "finally {\n    Remove-Item -LiteralPath $sqlFile -Force -ErrorAction SilentlyContinue\n}" in script


def _api_task_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    path = repository_root / "scripts" / "install-api-task.ps1"
    return path.read_text(encoding="utf-8")


def test_first_run_acceptance_defines_server_root_before_first_use():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    declaration = "$ServerRoot = Join-Path $ProgramDataRoot 'apps\\server'"
    first_use = "$clinicCaPath = Join-Path $ServerRoot 'certs\\vetmed-root-ca.cer'"
    assert declaration in script
    assert script.index(declaration) < script.index(first_use)
    assert script.count(declaration) == 1


def test_first_run_selects_ipv4_from_active_private_clinic_adapter_and_scopes_firewall():
    script = _first_run_script()
    assert "Get-NetConnectionProfile" in script
    assert "$_.NetworkCategory -eq 'Private'" in script
    assert "Get-NetAdapter -InterfaceIndex $profile.InterfaceIndex" in script
    assert "HardwareInterface" in script
    assert "$script:VetMedServerInterfaceAlias = $selected.InterfaceAlias" in script
    assert "-InterfaceAlias $script:VetMedServerInterfaceAlias" in script
    assert "No active Private network profile was found" in script

def test_first_run_stops_api_before_resetting_installation_acl_or_replacing_files():
    script = _first_run_script()
    stop = script.index("Stop-ScheduledTask -TaskName 'VetMed API'")
    acl_reset = script.index("Set-RestrictedAcl -Path $InstallRoot -Directory")
    copy = script.index("Copy-Item -Path (Join-Path $PackageRoot 'apps\\server\\*')")
    assert stop < acl_reset < copy


def test_first_run_removes_existing_hosts_entry_even_when_it_has_a_comment():
    script = _first_run_script()
    assert r"""(?im)^\s*\d{1,3}(?:\.\d{1,3}){3}\s+vetmed\.local(?:\s+.*)?$""" in script


def test_local_api_task_uses_restricted_local_service_not_localsystem():
    script = _api_task_script()
    assert "$ServiceSid = '*S-1-5-19'" in script
    assert "NT AUTHORITY\\LOCAL SERVICE" in script
    assert "-RunLevel Limited" in script
    assert "-UserId 'NT AUTHORITY\\LOCAL SERVICE'" in script
    assert "-UserId 'NT AUTHORITY\\SYSTEM'" not in script


def test_api_service_has_scoped_file_permissions_and_cannot_read_ca_signing_key():
    script = _api_task_script()
    assert '$Server /grant "${ServiceSid}:(OI)(CI)RX"' in script
    assert '$DataDir /grant "${ServiceSid}:(OI)(CI)M"' in script
    assert "vetmed-root-ca.key.pem" in script
    assert '/deny "${ServiceSid}:R"' in script
    assert "VetMed API LocalService identity" in script
    assert '& icacls.exe $EnvPath /grant "${ServiceSid}:R"' in script
    assert 'LocalService read-only access to the Vet med service environment file' in script
    assert script.index('& icacls.exe $Server /grant') < script.index('& icacls.exe $EnvPath /grant')
    assert script.index('& icacls.exe $EnvPath /grant') < script.index('Register-ScheduledTask')
    assert "$TlsCertificateDirectory = Join-Path $Server 'certs'" in script
    assert '& icacls.exe $TlsCertificateDirectory /grant "${ServiceSid}:(RX)"' in script
    assert "$TlsRootCertificate = Join-Path $TlsCertificateDirectory 'vetmed-root-ca.crt.pem'" in script
    assert "$HasTlsRootCertificate = Test-Path -LiteralPath $TlsRootCertificate" in script
    assert "if ($HasTlsCertificate -and !$HasTlsRootCertificate)" in script
    assert 'foreach ($TlsFile in @($TlsCertificate, $TlsPrivateKey, $TlsRootCertificate))' in script
    assert '& icacls.exe $TlsFile /grant "${ServiceSid}:R"' in script
    assert "vetmed-server.crt.pem" in script and "vetmed-server.key.pem" in script
    assert "vetmed-root-ca.crt.pem" in script
    assert "vetmed-root-ca.key.pem" in script
    assert script.index('& icacls.exe $TlsFile /grant') < script.index('/deny "${ServiceSid}:R"')


def _run_api_service_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    return (repository_root / "scripts" / "run-api-service.ps1").read_text(encoding="utf-8")


def _service_preflight_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    return (repository_root / "apps" / "server" / "app" / "service_preflight.py").read_text(encoding="utf-8")


def _restore_backup_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    return (repository_root / "scripts" / "restore-backup.ps1").read_text(encoding="utf-8")


def _main_api_script() -> str:
    repository_root = Path(__file__).resolve().parents[3]
    return (repository_root / "apps" / "server" / "app" / "main.py").read_text(encoding="utf-8")


def test_migrations_use_protected_owner_credential_not_runtime_password():
    task = _api_task_script()
    assert task.startswith("#requires -RunAsAdministrator")
    assert "database-migration-url.secret" in task
    assert "$env:VETMED_MIGRATION_DATABASE_URL = $MigrationUrl" in task
    assert "$Python -m alembic upgrade head" in task
    assert "Refusing to run production database migrations as the runtime API user" in task


def test_background_api_only_checks_schema_heads_and_never_applies_migrations():
    script = _run_api_service_script()
    preflight = _service_preflight_script()
    assert "'app.service_preflight', 'verify-schema'" in script
    assert "assert_database_schema_current(connection, Path.cwd())" in preflight
    assert "app.schema_guard" in preflight
    assert "python -m alembic upgrade head" not in script
    repository_root = Path(__file__).resolve().parents[3]
    schema_guard = (repository_root / "apps" / "server" / "app" / "schema_guard.py").read_text(encoding="utf-8")
    assert "Database schema is not current" in schema_guard


def test_readiness_requires_current_schema_in_production():
    script = _main_api_script()
    assert "assert_database_schema_current(db.connection(), server_root)" in script
    assert "if APP_ENV == \"production\":" in script
    assert "database, schema or file storage unavailable" in script


def test_backup_verification_stages_decrypted_data_under_protected_data_root():
    api = _main_api_script()
    assert "TemporaryDirectory(prefix=\"vetmed-verify-\", dir=DATA_DIR)" in api
    repository_root = Path(__file__).resolve().parents[3]
    backup_tool = (repository_root / "apps" / "server" / "app" / "backup_tool.py").read_text(encoding="utf-8")
    assert "TemporaryDirectory(prefix=\"vetmed-backup-\", dir=data_dir)" in backup_tool
    assert "TemporaryDirectory(prefix=\"vetmed-restore-\", dir=data_dir)" in backup_tool
    assert "NamedTemporaryFile(suffix=\".tar.gz\", dir=folder.parent" in backup_tool

def test_file_mutation_routes_hold_shared_backup_lock_through_post_commit_cleanup():
    repository_root = Path(__file__).resolve().parents[3]
    api = (repository_root / "apps" / "server" / "app" / "main.py").read_text(encoding="utf-8")
    backup = (repository_root / "apps" / "server" / "app" / "backup_tool.py").read_text(encoding="utf-8")
    assert "coordinated_file_mutation_lock" in api
    assert "@_coordinate_file_mutation" in api
    assert 'pg_advisory_lock_shared(812734893)' in backup
    assert 'pg_advisory_unlock_shared(812734893)' in backup
    for function in (
        "async def _store_profile_photo(",
        "async def _store_user_profile_photo(",
        "def delete_user_photo(",
        "def _delete_entity_profile_photo(",
        "async def upload_attachment(",
        "def delete_attachment(",
    ):
        assert "@_coordinate_file_mutation\n" + function in api

def test_python_restore_entrypoint_requires_exclusive_offline_database_lock():
    repository_root = Path(__file__).resolve().parents[3]
    backup_tool = (repository_root / "apps" / "server" / "app" / "backup_tool.py").read_text(encoding="utf-8")
    assert "def coordinated_restore_lock(database_url: str)" in backup_tool
    assert "pg_advisory_lock(812734893)" in backup_tool
    assert "FROM pg_stat_activity" in backup_tool
    assert "backend_type = 'client backend'" in backup_tool
    assert "PostgreSQL restore requires an offline database with no other client sessions" in backup_tool
    assert "with coordinated_restore_lock(database_url):" in backup_tool
    assert "_restore_backup_unlocked(path, database_url, data_dir, passphrase, confirm)" in backup_tool


def test_python_restore_entrypoint_uses_offline_postgresql_guard():
    repository_root = Path(__file__).resolve().parents[3]
    backup_tool = (repository_root / "apps" / "server" / "app" / "backup_tool.py").read_text(encoding="utf-8")
    wrapper_start = backup_tool.index("def restore_backup(")
    wrapper_end = backup_tool.index("def record_backup_audit(", wrapper_start)
    wrapper = backup_tool[wrapper_start:wrapper_end]
    assert "with coordinated_restore_lock(database_url):" in wrapper
    assert "_restore_backup_unlocked(path, database_url, data_dir, passphrase, confirm)" in wrapper
    assert "FROM pg_stat_activity" in backup_tool
    assert "backend_type = 'client backend'" in backup_tool


def test_destructive_restore_requires_admin_and_protected_migration_credential():
    script = _restore_backup_script()
    assert script.startswith("#requires -RunAsAdministrator")
    assert "database-migration-url.secret" in script
    assert "$env:VETMED_DATABASE_URL = $MigrationUrl" in script
    assert "$Python -m app.backup_tool restore" in script
    assert "restricted application account" in script


def test_runtime_role_acceptance_runs_against_postgresql_17_ci_service():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "check-postgres-runtime-role.py").read_text(encoding="utf-8")
    assert "BYPASSRLS" in script
    assert "SELECT, INSERT, UPDATE, DELETE" in script
    assert "CREATE TABLE" in script
    assert "ALTER TABLE" in script
    assert "pg_dump" in script
    assert 'os.getenv("CI", "").lower() != "true"' in script


def test_alembic_online_and_offline_modes_use_migration_database_url():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "apps" / "server" / "migrations" / "env.py").read_text(encoding="utf-8")
    assert "os.getenv(\"VETMED_MIGRATION_DATABASE_URL\")" in script
    assert "os.getenv(\"VETMED_DATABASE_URL\")" in script
    assert "config.get_main_option(\"sqlalchemy.url\")" in script
    assert "migration_url = (" in script
    assert "context.configure(" in script
    assert "url=migration_url" in script
    assert "context.configure(url=MIGRATION_DATABASE_URL" not in script
    assert "context.configure(url=DATABASE_URL" not in script
    assert "config.set_main_option(\"sqlalchemy.url\", migration_url.replace(\"%\", \"%%\"))" in script


def test_local_server_stops_existing_api_and_child_listener_before_replacing_server_files():
    script = _first_run_script()
    stop = script.index("Stop-ScheduledTask -TaskName 'VetMed API'")
    listener_check = script.index("Get-NetTCPConnection -LocalPort 8765 -State Listen")
    acl_reset = script.index("Set-RestrictedAcl -Path $InstallRoot -Directory")
    copy = script.index("Copy-Item -Path (Join-Path $PackageRoot 'apps\\server\\*')")
    assert stop < listener_check < acl_reset < copy
    assert "$ExistingApiTask.State -in @('Running', 'Queued')" in script
    assert "A process still listens on Vet med API port 8765" in script
    assert "The existing VetMed API did not stop within 30 seconds" in script


def test_api_update_stops_task_and_child_listener_before_updating_dependencies_or_migrating():
    script = _api_task_script()
    stop = script.index("Stop-ScheduledTask -TaskName 'VetMed API'")
    first_listener_check = script.index("Get-NetTCPConnection -LocalPort 8765 -State Listen")
    pip = script.index("& $Python -m pip install --upgrade pip")
    migration_listener_check = script.index("Get-NetTCPConnection -LocalPort 8765 -State Listen", first_listener_check + 1)
    migration = script.index("& $Python -m alembic upgrade head")
    assert stop < first_listener_check < pip
    assert migration_listener_check < migration
    assert "$EarlyExistingTask.State -in @('Running', 'Queued')" in script
    assert "A process still listens on Vet med API port 8765" in script
    assert "Python dependencies were not updated" in script


def test_api_startup_waits_for_database_and_scheduler_retries_process_failures():
    preflight = _service_preflight_script()
    task = _api_task_script()
    assert "while True:" in preflight
    assert "time.sleep(interval_seconds)" in preflight
    assert "PostgreSQL is ready." in preflight
    assert "-RestartCount 999" in task


def test_tls_renewal_helper_is_bundled_and_preserves_the_clinic_ca():
    repository_root = Path(__file__).resolve().parents[3]
    renewal = (repository_root / "scripts" / "renew-lan-server-certificate.ps1").read_text(encoding="utf-8")
    bundle = (repository_root / "scripts" / "prepare-server-bundle.ps1").read_text(encoding="utf-8")
    first_run = _first_run_script()
    tls = (repository_root / "apps" / "server" / "app" / "tls.py").read_text(encoding="utf-8")
    assert renewal.startswith("#requires -RunAsAdministrator")
    assert "--renew-server" in renewal
    assert "Stop-ScheduledTask -TaskName $TaskName" in renewal
    assert "Wait-VetMedApiReady" in renewal
    assert "vetmed-server.crt.pem" in renewal and "vetmed-server.key.pem" in renewal
    assert "$RootCertificate = Join-Path $CertDirectory 'vetmed-root-ca.crt.pem'" in renewal
    assert "foreach ($file in @($ServerCertificate, $ServerPrivateKey, $RootCertificate))" in renewal
    assert "& icacls.exe $file /grant '*S-1-5-19:R'" in renewal
    assert "vetmed-root-ca.key.pem" in renewal and "/deny '*S-1-5-19:R'" in renewal
    assert "'renew-lan-server-certificate.ps1'" in bundle
    assert "scripts\\renew-lan-server-certificate.ps1" in first_run
    assert "def renew_server_certificate(" in tls
    assert "vetmed-root-ca.crt.pem" in tls and "vetmed-root-ca.key.pem" in tls
    assert "The existing clinic root CA was preserved" in tls


def test_tls_renewal_script_restores_old_pair_when_new_service_fails():
    repository_root = Path(__file__).resolve().parents[3]
    renewal = (repository_root / "scripts" / "renew-lan-server-certificate.ps1").read_text(encoding="utf-8")
    assert "cert-renewals" in renewal
    assert "vetmed-server.crt.pem" in renewal
    assert "vetmed-server.key.pem" in renewal
    assert "$certificatePairChanged = $true" in renewal
    assert "Copy-Item -LiteralPath (Join-Path $backupRoot 'vetmed-server.crt.pem')" in renewal
    assert "Copy-Item -LiteralPath (Join-Path $backupRoot 'vetmed-server.key.pem')" in renewal
    assert "The previous HTTPS certificate/key pair was restored successfully." in renewal
    assert "The CA private key was not replaced" not in renewal


def test_api_task_uses_absolute_windows_powershell_executable_and_server_working_directory():
    script = _api_task_script()
    assert "$PowerShellExe = Join-Path $env:SystemRoot 'System32\\WindowsPowerShell\\v1.0\\powershell.exe'" in script
    assert "New-ScheduledTaskAction -Execute $PowerShellExe -Argument $Arguments -WorkingDirectory $Server" in script
    assert "New-ScheduledTaskAction -Execute 'powershell.exe'" not in script


def test_destructive_restore_rejects_queued_api_task_as_well_as_running_task():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "restore-backup.ps1").read_text(encoding="utf-8")
    assert "$ApiTask.State -in @('Running', 'Queued')" in script
    assert "Get-NetTCPConnection -LocalPort 8765 -State Listen" in script


def test_backup_configuration_cleanup_does_not_mask_primary_rollback_error():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "set-backup-destination.ps1").read_text(encoding="utf-8")
    assert "Could not inspect the temporary .env rollback file" in script
    assert "} finally {" in script
    assert "Write-Warning" in script


def test_windows_service_invokes_file_based_preflight_without_python_c():
    service = _run_api_service_script()
    assert "'-m', 'app.service_preflight', 'wait-for-db'" in service
    assert "'-m', 'app.service_preflight', 'verify-schema'" in service
    assert "'-m', 'app.service_preflight', 'validate-runtime'" in service
    assert " -c " not in service

def test_local_backup_destination_helper_requires_external_drive_and_sets_service_access():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "set-backup-destination.ps1").read_text(encoding="utf-8")
    assert script.startswith("#requires -RunAsAdministrator")
    assert "AutoDetect" in script
    assert "Win32_LogicalDisk" in script
    assert "$BackupDriveRoot -ieq $SystemDriveRoot" in script
    assert "S-1-5-19:(OI)(CI)M" in script
    assert "VETMED_BACKUP_DIR=$BackupDirectory" in script
    assert "$_.FileSystem -eq 'NTFS'" in script
    assert "$BackupDrive.DriveFormat -ine 'NTFS'" in script
    assert "Stop-ScheduledTask -TaskName 'VetMed API'" in script
    assert "Start-ScheduledTask -TaskName 'VetMed API'" in script


def test_first_run_only_selects_ntfs_volumes_for_automatic_backups():
    script = _first_run_script()
    assert "$_.FileSystem -eq 'NTFS'" in script


def test_api_task_rejects_unc_and_non_ntfs_backup_destinations_and_acl_failure():
    script = _api_task_script()
    assert "Network shares are not supported by the LocalService API identity" in script
    assert "$BackupDrive.DriveFormat -ine 'NTFS'" in script
    assert "The backup destination was not enabled" in script
    assert "Write-Warning 'Could not grant the VetMed API LocalService identity access" not in script


def test_backup_destination_checks_task_and_stops_api_before_changing_environment():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "set-backup-destination.ps1").read_text(encoding="utf-8")
    task_check = script.index("Get-ScheduledTask -TaskName 'VetMed API'")
    stop = script.index("Stop-ScheduledTask -TaskName 'VetMed API'")
    replace = script.index("[IO.File]::Replace($tempEnvironmentFile, $EnvironmentFile, $backupEnvironmentFile)")
    assert task_check < stop < replace
    assert "No environment settings were changed" in script


def test_backup_destination_verifies_old_api_health_after_environment_rollback():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "set-backup-destination.ps1").read_text(encoding="utf-8")
    assert "$rollbackApiReady = $false" in script
    assert "$rollbackHealthDeadline = [DateTime]::UtcNow.AddSeconds(120)" in script
    assert "$rollbackHealth.status -eq 'ready'" in script
    assert "$rollbackHealth.database -eq 'reachable'" in script
    assert "$rollbackHealth.storage -eq 'writable'" in script
    assert "The previous .env was restored and the API did not become healthy" not in script
    assert "The previous .env was restored and the API task was started, but the API did not become healthy" in script


def test_backup_destination_stops_queued_or_running_api_and_confirms_listener_closed():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "set-backup-destination.ps1").read_text(encoding="utf-8")
    assert "$ApiTask.State -in @('Running', 'Queued')" in script
    stop = script.index("Stop-ScheduledTask -TaskName 'VetMed API'")
    listener_check = script.index("Get-NetTCPConnection -LocalPort 8765 -State Listen")
    env_replace = script.index("[IO.File]::Replace($tempEnvironmentFile, $EnvironmentFile, $backupEnvironmentFile)")
    assert stop < listener_check < env_replace


def test_remove_api_task_waits_for_child_listener_before_unregistering():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "remove-api-task.ps1").read_text(encoding="utf-8")
    assert script.startswith("#requires -RunAsAdministrator")
    stop = script.index("Stop-ScheduledTask -TaskName 'VetMed API'")
    listener_check = script.index("Get-NetTCPConnection -LocalPort 8765 -State Listen")
    unregister = script.index("Unregister-ScheduledTask -TaskName 'VetMed API'")
    assert stop < listener_check < unregister
    assert "$task.State -in @('Running', 'Queued')" in script
    assert "task was not unregistered" in script


def test_backup_destination_rolls_back_environment_when_service_health_check_fails():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "set-backup-destination.ps1").read_text(encoding="utf-8")
    assert "[IO.File]::Replace($backupEnvironmentFile, $EnvironmentFile, $failedEnvironmentFile)" in script
    assert "https://vetmed.local:8765/health/ready" in script
    assert "The new backup configuration was rolled back" in script
    assert "The API was previously running" in script

def test_local_server_bundle_contains_backup_destination_and_restore_tools():
    repository_root = Path(__file__).resolve().parents[3]
    bundle_script = (repository_root / "scripts" / "prepare-server-bundle.ps1").read_text(encoding="utf-8")
    first_run = _first_run_script()
    assert "'set-backup-destination.ps1'" in bundle_script
    assert "'restore-backup.ps1'" in bundle_script
    assert "'VetMedCertificateTrust.psm1'" in bundle_script
    assert "scripts\\set-backup-destination.ps1" in first_run
    assert "scripts\\restore-backup.ps1" in first_run


def test_first_run_script_creates_local_only_service_environment_and_disables_peer_transport():
    script = _first_run_script()
    assert "$environmentLines = @(" in script
    assert "VETMED_ENV=production" in script
    assert "VETMED_STORAGE_BACKEND=local" in script
    assert "VETMED_BACKUP_STORAGE_BACKEND=local" in script
    assert "VETMED_DATABASE_URL=postgresql+psycopg://vetmed_app:" in script
    assert "VETMED_SYNC_CREDENTIAL_KEY" not in script
    assert "VETMED_SYNC_TRANSPORT_ENABLED" not in script


def test_local_first_run_acceptance_compares_database_to_bundled_alembic_head():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "ScriptDirectory.from_config" in script
    assert "get_current_head()" in script
    assert "$migrationHead -cne $expectedMigrationHead" in script
    assert "0020_sync_transport" not in script


def test_first_run_script_is_single_complete_local_only_powershell_program():
    script = _first_run_script()
    # The setup transcript is intentionally stopped before the one-time
    # manager token is displayed; the remainder of the script closes its
    # guarded PowerShell control flow after that handoff.
    assert "Stop-Transcript | Out-Null" in script
    assert script.rstrip().endswith("}")
    assert script.count("function New-Secret") == 1
    assert script.count("[READY] Vet med local server is installed and running.") == 1
    assert "VETMED_SYNC_" not in script
    assert "syncCredentialKey" not in script
    assert "VETMED_BACKUP_STORAGE_BACKEND=local" in script
    assert "$servicePathName -notmatch [regex]::Escape($expectedPgCtlPath)" in script
    assert "$servicePathName -notmatch [regex]::Escape($expectedDataPath)" in script
    assert "if ([string]$managedServiceDetails.StartName -notmatch" in script




def test_windows_first_run_acceptance_matches_the_api_readiness_payload():
    repository_root = Path(__file__).resolve().parents[3]
    acceptance = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    api = _main_api_script()
    assert '"storage": "writable"' in api
    assert "$response.storage -eq 'writable'" in acceptance
    assert "$health.storage -ne 'writable'" in acceptance
    assert "storage_backend" not in acceptance
    assert "'__CA_THUMBPRINT__'" in acceptance
    assert "'__CA_RAWDATA__'" in acceptance
    assert "'__API_URL__'" in acceptance
    assert "'__RESULT_PATH__'" in acceptance
    assert "$probeBody = $probeBody.Replace" in acceptance
    assert "VETMED_TEST_" not in acceptance
    assert "$probeRoot = Join-Path $env:PUBLIC" in acceptance
    assert "icacls.exe $probeRoot" in acceptance
    assert "$env:TEMP" not in acceptance[acceptance.index("$standardUserName"):acceptance.index("Write-Host '[PASS] Ordinary non-admin Windows account") ]


def test_windows2022_acceptance_preserves_image_postgres14_and_installs_pg17_isolated():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "$ImagePostgresServiceName = 'postgresql-x64-14'" in script
    assert "PostgreSQL\\14" in script
    assert "$imageService.Status -ne 'Stopped'" in script
    assert "$imageServiceDetails.StartMode -ne 'Disabled'" in script
    assert "VetMedPostgreSQL17-CI" in script
    assert "Original image PostgreSQL 14 service, path and files remained untouched" in script
    assert "winget uninstall" not in script


def test_windows_release_separates_clean_install_from_existing_postgres17_protection():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (repository_root / ".github" / "workflows" / "vetmed-v1-acceptance.yml").read_text(encoding="utf-8")
    assert "windows-postgres-protection:" in workflow
    assert "runs-on: windows-2025" in workflow
    assert "test-postgres17-install-protection.ps1" in workflow
    assert "windows-installer-first-run:" in workflow
    assert "runs-on: windows-2022" in workflow
    assert "assert-isolated-windows2022-runner.ps1" in workflow
    assert "assert-isolated-windows2025-runner.ps1" in workflow
    assert "download-postgres17-installer.ps1" in workflow
    assert "run: ./scripts/download-postgres17-installer.ps1 -SetGitHubEnvironment" in workflow
    assert "-PostgresInstallerPath $env:VETMED_POSTGRES_INSTALLER_PATH" in workflow
    assert "prepare-clean-windows-runner.ps1" not in workflow
    assert "assert-clean-windows2022-runner.ps1" not in workflow
    assert "v1-release-gate:" in workflow


def test_windows2025_baseline_guard_is_read_only_and_requires_image_postgres17_disabled():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "assert-isolated-windows2025-runner.ps1").read_text(encoding="utf-8")
    assert "Windows Server 2025" in script
    assert "postgresql-x64-17" in script
    assert "StartMode -ne 'Disabled'" in script
    assert "Status -ne 'Stopped'" in script
    assert "VetMedPostgreSQL17-CI" in script
    assert "winget uninstall" not in script
    assert "Stop-Service" not in script
    assert "Remove-Item" not in script


def test_postgres17_install_safety_guard_is_bundled_and_blocks_existing_unmanaged_instances():
    repository_root = Path(__file__).resolve().parents[3]
    helper = (repository_root / "scripts" / "assert-postgres17-install-safe.ps1").read_text(encoding="utf-8")
    first_run = _first_run_script()
    bundle = (repository_root / "scripts" / "prepare-server-bundle.ps1").read_text(encoding="utf-8")
    test = (repository_root / "scripts" / "test-postgres17-install-protection.ps1").read_text(encoding="utf-8")
    assert "'assert-postgres17-install-safe.ps1'" in bundle
    assert "'download-postgres17-installer.ps1'" in bundle
    assert "'download-postgres17-installer.ps1'" in bundle
    assert "scripts\\assert-postgres17-install-safe.ps1" in first_run
    assert "download-postgres17-installer.ps1" in first_run
    assert "download-postgres17-installer.ps1" in bundle
    assert "download-postgres17-installer.ps1" in first_run
    assert "& $postgresSafetyCheck -ManagedServiceName $PostgresServiceName -PostgresInstallRoot $PostgresPrefix" in first_run
    assert "Win32_Service" in helper
    assert "HKLM:\\SOFTWARE\\PostgreSQL\\Installations" in helper
    assert "HKLM:\\SOFTWARE\\WOW6432Node\\PostgreSQL\\Installations" in helper
    assert "PostgreSQL\\17" in helper
    assert "unmanaged PostgreSQL 17 installation" in helper
    assert "installer because it may interpret this as an upgrade" in helper
    assert "postgresql-x64-17" in test
    assert "Get-RegistrySnapshot" in test
    assert "winget" not in helper.lower()
    assert "Stop-Service" not in helper
    assert "Remove-Item" not in helper


def test_windows2022_baseline_guard_is_read_only_and_preserves_image_postgres14():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "assert-isolated-windows2022-runner.ps1").read_text(encoding="utf-8")
    assert "Windows Server 2022" in script
    assert "postgresql-x64-14" in script
    assert "PostgreSQL\\14" in script
    assert "PostgreSQL\\17" in script
    assert "StartMode -ne 'Disabled'" in script
    assert "Status -ne 'Stopped'" in script
    assert "assert-postgres17-install-safe.ps1" in script
    assert "winget" not in script.lower()
    assert "winget uninstall" not in script
    assert "Stop-Service" not in script
    assert "Remove-Item" not in script


def test_pg17_downloader_uses_official_edb_checksum_and_authenticode_without_winget():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "download-postgres17-installer.ps1").read_text(encoding="utf-8")
    assert "$installerVersion = '17.12-3'" in script
    assert '$installerUrl = "https://get.enterprisedb.com/postgresql/$installerName"' in script
    assert '$installerName = "postgresql-$installerVersion-windows-x64.exe"' in script
    assert '$checksumUrl = "$installerUrl.sha256"' in script
    assert "e738477a0391b4c1c65a15ab1fc192b500262dd12a8e8dbeb49676c5ff73544e" in script
    assert "Get-FileHash" in script
    assert "Get-AuthenticodeSignature" in script
    assert "$signature.Status -ne 'Valid'" in script
    assert "CN=EnterpriseDB Corporation" in script
    assert "SetGitHubEnvironment" in script
    assert "VETMED_POSTGRES_INSTALLER_PATH=" in script
    assert "winget" not in script.lower()
    assert "$DownloadDirectory = Join-Path $env:ProgramData 'VetMed\\downloads'" in script


def test_first_run_sets_explicit_acl_on_clinic_join_zip_before_hashing():
    script = _first_run_script()
    directory_acl = script.index("& icacls.exe $joinDirectory")
    file_acl = script.index("& icacls.exe $joinPackage")
    package_hash = script.index("$joinPackageHash = (Get-FileHash")
    assert directory_acl < file_acl < package_hash
    assert "Could not set explicit clinic join ZIP permissions" in script
    assert "'*S-1-5-32-545:R'" in script


def test_first_run_grants_explicit_current_identity_access_to_clinic_join_package():
    script = _first_run_script()
    current_identity = script.index("$setupIdentity = [System.Security.Principal.WindowsIdentity]::GetCurrent()")
    directory_acl = script.index("& icacls.exe $joinDirectory")
    file_acl = script.index("& icacls.exe $joinPackage")
    read_probe = script.index("[IO.File]::Open(", file_acl)
    package_hash = script.index("$joinPackageHash = (Get-FileHash", read_probe)
    assert current_identity < directory_acl < file_acl < read_probe < package_hash
    assert "currentUserDirectoryAce" in script
    assert "currentUserFileAce" in script
    assert "WindowsIdentity" in script
    assert "Get-Acl -LiteralPath $joinPackage" in script
    assert "cannot read the completed clinic join ZIP" in script


def test_first_run_uses_a_dedicated_postgres17_install_root_and_refuses_unmanaged_pg17_upgrade():
    script = _first_run_script()
    assert "PostgresInstallRoot = (Join-Path $env:ProgramFiles 'VetMedPostgreSQL17')" in script
    assert "PostgresInstallerPath = ''" in script
    assert "datadir=$PostgresDataDirectory" in script
    assert "Start-Process -FilePath $PostgresInstallerPath" in script
    assert "if ([string]::IsNullOrWhiteSpace($PostgresInstallerPath))" in script
    assert "download-postgres17-installer.ps1" in script
    assert "CN=EnterpriseDB Corporation" in script
    assert "winget.exe install --id PostgreSQL.PostgreSQL.17" not in script
    assert "assert-postgres17-install-safe.ps1" in script
    assert "$postgresSafetyCheck -ManagedServiceName $PostgresServiceName -PostgresInstallRoot $PostgresPrefix" in script
    assert "PostgreSQL\\17" in script


def test_windows_first_run_failure_emits_task_event_acl_and_api_log_diagnostics():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "function Write-ApiTaskDiagnostics" in script
    assert "Get-ScheduledTaskInfo -TaskName $taskName" in script
    assert "LastTaskResult=" in script
    assert "Microsoft-Windows-TaskScheduler/Operational" in script
    assert "Get-NetTCPConnection -State Listen -LocalPort 8765" in script
    assert "Filter 'api-*'" in script
    assert "run-api-service.ps1" in script
    assert "icacls.exe $path" in script
    assert "Protect-VetMedDiagnosticText" in script
    assert "Write-ApiTaskDiagnostics -Reason" in script


def test_service_preflight_imports_asgi_app_and_validates_tls_pair():
    preflight = _service_preflight_script()
    assert "validate-runtime" in preflight
    assert 'import_from_string("app.main:app")' in preflight
    assert "async with application.router.lifespan_context(application)" in preflight
    assert "asyncio.run(exercise_startup_lifespan())" in preflight
    assert "ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)" in preflight
    assert "context.load_cert_chain" in preflight


def test_api_service_retains_all_stage_logs_and_removes_old_stage_files():
    service = _run_api_service_script()
    assert "Get-ChildItem $LogDir -Filter 'api-*'" in service
    assert "(Get-Date).AddDays(-30)" in service
    repository_root = Path(__file__).resolve().parents[3]
    acceptance = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "Get-ChildItem -LiteralPath $apiLogDirectory -Filter 'api-*'" in acceptance


def test_windows_api_service_captures_native_process_streams_and_exit_codes():
    script = _run_api_service_script()
    assert "Start-Process -FilePath $Python" in script
    assert "-RedirectStandardOutput $stdoutLog" in script
    assert "-RedirectStandardError $stderrLog" in script
    assert "-WindowStyle Hidden" in script
    assert "-NoNewWindow" not in script
    assert "-WorkingDirectory $Server" in script
    assert "Stage '$Stage' exited with code $exitCode" in script
    assert "Uvicorn stopped with exit code" in script
    assert "*>> $LogFile" not in script
    assert "'preflight-runtime'" in script
    assert "'--ssl-certfile', $Cert" in script
    assert "'--ssl-keyfile', $Key" in script



def test_first_run_installs_python_from_verified_python_org_installer_without_winget():
    repository_root = Path(__file__).resolve().parents[3]
    first_run = _first_run_script()
    bundle = (repository_root / "scripts" / "prepare-server-bundle.ps1").read_text(encoding="utf-8")
    assert "winget" not in first_run.lower()
    assert "Require-Winget" not in first_run
    assert "download-python314-installer.ps1" in first_run
    assert "scripts\\download-python314-installer.ps1" in first_run
    assert "'download-python314-installer.ps1'" in bundle
    assert "InstallAllUsers=1" in first_run
    assert "Include_launcher=1" in first_run
    assert "$pythonProcess.ExitCode -ne 3010" in first_run
    assert "Remove-Item -LiteralPath $pythonInstallerTemp -Recurse -Force" in first_run


def test_python_downloader_pins_official_python_org_sha256_and_authenticode_publisher_without_winget():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "download-python314-installer.ps1").read_text(encoding="utf-8")
    assert "$pythonVersion = '3.14.11'" in script
    assert 'https://www.python.org/ftp/python/$pythonVersion/$installerName' in script
    assert "$expectedSha256 = '6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae'" in script
    assert "Get-FileHash" in script
    assert "Get-AuthenticodeSignature" in script
    assert "$signature.Status -ne 'Valid'" in script
    assert "CN\\s*=\\s*Python Software Foundation" in script
    assert "Tls12" in script
    assert "winget" not in script.lower()


def test_windows2025_preflight_does_not_require_winget():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "assert-isolated-windows2025-runner.ps1").read_text(encoding="utf-8")
    assert "winget" not in script.lower()


def test_installed_backup_ui_uses_programdata_scripts_and_not_project_directory_guidance():
    repository_root = Path(__file__).resolve().parents[3]
    backup_ui = (repository_root / "apps" / "desktop" / "src" / "BackupPage.tsx").read_text(encoding="utf-8")
    assert r"C:\ProgramData\VetMed\scripts\set-backup-destination.ps1" in backup_ui
    assert r"C:\ProgramData\VetMed\scripts\restore-backup.ps1" in backup_ui
    assert "apps/server/.env" not in backup_ui
    assert "مجلد المشروع" not in backup_ui
    assert "-AutoDetect" in backup_ui
    assert "-ConfirmDestructive" in backup_ui



def test_first_run_displays_one_time_manager_token_only_after_stopping_setup_transcript():
    repository_root = Path(__file__).resolve().parents[3]
    first_run = (repository_root / "scripts" / "first-run-local-server.ps1").read_text(encoding="utf-8")
    token_helper = (repository_root / "scripts" / "show-bootstrap-token.ps1").read_text(encoding="utf-8")
    bundle = (repository_root / "scripts" / "prepare-server-bundle.ps1").read_text(encoding="utf-8")
    nsis = (repository_root / "apps" / "desktop" / "src-tauri" / "windows" / "installer-hooks.nsh").read_text(encoding="utf-8")
    login_ui = (repository_root / "apps" / "desktop" / "src" / "App.tsx").read_text(encoding="utf-8")

    assert "[switch]$ShowBootstrapToken" in first_run
    assert "show-bootstrap-token.ps1" in first_run
    assert "'show-bootstrap-token.ps1'" in bundle
    assert "-ShowBootstrapToken" in nsis
    assert "-WaitForCopy" in first_run
    assert "[switch]$WaitForCopy" in token_helper
    assert "Read-Host" in token_helper
    assert "Stop-Transcript | Out-Null" in first_run
    assert first_run.index("Stop-Transcript | Out-Null", first_run.index("[READY]")) < first_run.index("& $bootstrapTokenScript -WaitForCopy")
    assert "C:\\ProgramData\\VetMed\\scripts\\show-bootstrap-token.ps1" in login_ui
    assert "The one-time manager token has already been consumed" in first_run


def test_local_installer_packages_bootstrap_token_display_helper():
    repository_root = Path(__file__).resolve().parents[3]
    bundle = (repository_root / "scripts" / "prepare-server-bundle.ps1").read_text(encoding="utf-8")
    required_sources = (repository_root / "scripts" / "first-run-local-server.ps1").read_text(encoding="utf-8")
    helper = (repository_root / "scripts" / "show-bootstrap-token.ps1").read_text(encoding="utf-8")
    assert "'show-bootstrap-token.ps1'" in bundle
    assert "scripts\\show-bootstrap-token.ps1" in required_sources
    assert "VETMED_DATA_DIR" in helper
    assert "$WaitForCopy" in helper
    assert "Read-Host" in helper



def test_clean_windows_first_run_requires_token_file_and_installed_display_helper():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    assert "data\\bootstrap.token" in script
    assert "scripts\\show-bootstrap-token.ps1" in script
    assert "Fresh Local V1 first-run did not create the one-time administrator bootstrap token." in script
    assert "Fresh Local V1 first-run did not install the administrator bootstrap-token display helper." in script



def test_first_run_rebuilds_only_older_python_venv_before_installing_runtime_dependencies():
    repository_root = Path(__file__).resolve().parents[3]
    first_run = (repository_root / "scripts" / "first-run-local-server.ps1").read_text(encoding="utf-8")
    assert "$existingPythonVersion" in first_run
    assert "[version]$existingPythonVersion -lt [version]'3.14.11'" in first_run
    assert "Remove-Item -LiteralPath $VenvDirectory -Recurse -Force" in first_run
    assert "The API task was stopped before setup began." in first_run
    assert "Clinic records, PostgreSQL data and uploaded files are stored elsewhere." in first_run
    assert "The Vet med API environment must run Python 3.14.11 or newer 3.14" in first_run
    assert first_run.index("Remove-Item -LiteralPath $VenvDirectory -Recurse -Force") < first_run.index("& $VenvPython -m pip install --disable-pip-version-check --upgrade pip")


def test_manual_api_task_installer_uses_python_314_and_rebuilds_old_venv_only():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "install-api-task.ps1").read_text(encoding="utf-8")
    assert "py.exe -ErrorAction" in script
    assert "-3.14" in script
    assert "py -3 -m venv" not in script
    assert "Remove-Item -LiteralPath $VenvDirectory -Recurse -Force" in script
    assert "(3,14,11) <= sys.version_info[:3] < (3,15)" in script


def test_python_runtime_rejects_pre_latest_security_314_patch():
    repository_root = Path(__file__).resolve().parents[3]
    first_run = (repository_root / "scripts" / "first-run-local-server.ps1").read_text(encoding="utf-8")
    manual = (repository_root / "scripts" / "install-api-task.ps1").read_text(encoding="utf-8")
    downloader = (repository_root / "scripts" / "download-python314-installer.ps1").read_text(encoding="utf-8")
    assert "(3,14,11) <= sys.version_info[:3] < (3,15)" in first_run
    assert "(3,14,11) <= sys.version_info[:3] < (3,15)" in manual
    assert "$pythonVersion = '3.14.11'" in downloader


def test_python_314_venv_runtime_checks_capture_last_exit_code_not_stdout():
    repository_root = Path(__file__).resolve().parents[3]
    first_run = (repository_root / "scripts" / "first-run-local-server.ps1").read_text(encoding="utf-8")
    manual = (repository_root / "scripts" / "install-api-task.ps1").read_text(encoding="utf-8")
    first_check = first_run.index("& $VenvPython -c 'import sys; raise SystemExit(0 if (3,14,11) <= sys.version_info[:3] < (3,15) else 1)' *> $null")
    first_capture = first_run.index("$venvVersionExitCode = $LASTEXITCODE", first_check)
    manual_check = manual.index("& $Python -c 'import sys; raise SystemExit(0 if (3,14,11) <= sys.version_info[:3] < (3,15) else 1)' *> $null")
    manual_capture = manual.index("$venvVersionExitCode = $LASTEXITCODE", manual_check)
    assert first_capture > first_check
    assert manual_capture > manual_check
    assert "if ($venvVersionExitCode -ne 0)" in first_run
    assert "if ($venvVersionExitCode -ne 0)" in manual

    # Python f-strings with escaped double-quotes are corrupted by Windows
    # native argument parsing when passed through PowerShell to python.exe.
    safe_python_version = "print(chr(46).join(map(str, sys.version_info"
    assert first_run.count(safe_python_version) >= 2
    assert manual.count(safe_python_version) >= 2
    assert r'print(f\"' not in first_run
    assert r'print(f\"' not in manual
    first_version_capture = first_run.index("$venvVersionExitCode = $LASTEXITCODE", first_run.index("$venvVersionOutput = @("))
    first_version_parse = first_run.index("$venvVersion = ($venvVersionOutput -join '').Trim()")
    manual_version_capture = manual.index("$venvVersionExitCode = $LASTEXITCODE", manual.index("$venvVersionOutput = @("))
    manual_version_parse = manual.index("$venvVersion = ($venvVersionOutput -join '').Trim()")
    assert first_version_capture < first_version_parse
    assert manual_version_capture < manual_version_parse



def test_windows_first_run_acceptance_sets_private_profile_only_on_disposable_github_hosted_2022_runner():
    repository_root = Path(__file__).resolve().parents[3]
    acceptance = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    provisioning = _first_run_script()

    hosted_guard = acceptance.index("if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted')")
    os_guard = acceptance.index("if ([string]$runnerOs.Caption -notmatch 'Windows Server 2022')", hosted_guard)
    profile_scan = acceptance.index("foreach ($profile in @(Get-NetConnectionProfile -ErrorAction Stop))", os_guard)
    eligible_check = acceptance.index("if ($eligibleProfiles.Count -eq 0)", profile_scan)
    profile_change = acceptance.index(
        "Set-NetConnectionProfile -InterfaceIndex $profile.InterfaceIndex -NetworkCategory Private -ErrorAction Stop",
        eligible_check,
    )
    profile_verify = acceptance.index(
        "if ($verifiedProfile.NetworkCategory -ne 'Private')",
        profile_change,
    )
    actual_setup = acceptance.index(
        "Write-Host '[INFO] Running the actual clean-machine PostgreSQL/API first-run provisioning flow.'",
        profile_verify,
    )

    assert hosted_guard < os_guard < profile_scan < eligible_check < profile_change < profile_verify < actual_setup
    assert "Get-NetIPConfiguration -InterfaceIndex $profile.InterfaceIndex" in acceptance
    assert "$configuration.IPv4DefaultGateway" in acceptance
    assert "Get-NetRoute -InterfaceIndex $profile.InterfaceIndex" in acceptance

    # The test fixture may change only a disposable GitHub-hosted Windows
    # Server 2022 runner. Production provisioning must remain fail-closed.
    assert "Where-Object { $_.NetworkCategory -eq 'Private' }" in provisioning
    assert "No active Private network profile was found" in provisioning
    assert provisioning.index("$serverIp = Get-ServerIPv4") < provisioning.index(
        "Stop-ScheduledTask -TaskName 'VetMed API'"
    )


def test_windows_first_run_acceptance_log_read_failure_cannot_mask_original_error():
    repository_root = Path(__file__).resolve().parents[3]
    acceptance = (repository_root / "scripts" / "test-first-run-windows.ps1").read_text(encoding="utf-8")
    failure_start = acceptance.index("if ($setup.ExitCode -ne 0)")
    failure_end = acceptance.index("$bootstrapTokenFile =", failure_start)
    failure_block = acceptance[failure_start:failure_end]

    assert "Get-Content -LiteralPath $log -Tail 120 -ErrorAction Stop" in failure_block
    assert "catch {" in failure_block
    assert "The protected setup log exists but the test process could not read it" in failure_block
    assert "The original first-run failure is preserved below" in failure_block
    assert "icacls.exe $log 2>&1" in failure_block
    assert "Write-ApiTaskDiagnostics -Reason" in failure_block
    assert "First-run provisioning failed with exit code" in failure_block

def test_windows_first_run_does_not_install_uvloop_via_uvicorn_standard_extra():
    repository_root = Path(__file__).resolve().parents[3]
    requirements = (repository_root / "apps" / "server" / "requirements.txt").read_text(encoding="utf-8")

    # uvloop is unsupported on Windows. Keep Uvicorn's standard extras on
    # POSIX, but install the portable Uvicorn base package on Windows.
    assert 'uvicorn[standard]>=0.30,<1; sys_platform != "win32"' in requirements
    assert 'uvicorn>=0.30,<1; sys_platform == "win32"' in requirements


def test_file_mutation_coordinator_avoids_deprecated_asyncio_coroutine_inspection():
    repository_root = Path(__file__).resolve().parents[3]
    source = (repository_root / "apps" / "server" / "app" / "main.py").read_text(encoding="utf-8")
    assert "from inspect import iscoroutinefunction" in source
    assert "if iscoroutinefunction(function):" in source
    assert "asyncio.iscoroutinefunction" not in source


def test_runtime_dependencies_pin_vulnerability_fixed_crypto_and_image_versions():
    repository_root = Path(__file__).resolve().parents[3]
    requirements = (repository_root / "apps" / "server" / "requirements.txt").read_text(encoding="utf-8")
    assert "cryptography>=50.0.0,<51" in requirements
    assert "Pillow>=13,<14" in requirements

def test_manual_production_startup_requires_separate_postgres_migration_and_runtime_roles():
    repository_root = Path(__file__).resolve().parents[3]
    start_server = (repository_root / "scripts" / "start-server.ps1").read_text(encoding="utf-8")
    role_provisioner = (repository_root / "scripts" / "provision-postgres-runtime-role.py").read_text(encoding="utf-8")
    environment = (repository_root / ".env.example").read_text(encoding="utf-8")
    compose = (repository_root / "docker-compose.yml").read_text(encoding="utf-8")
    readme = (repository_root / "README.md").read_text(encoding="utf-8")
    install_task = (repository_root / "scripts" / "install-api-task.ps1").read_text(encoding="utf-8")
    run_service = (repository_root / "scripts" / "run-api-service.ps1").read_text(encoding="utf-8")

    assert "VETMED_MIGRATION_DATABASE_URL" in start_server
    assert "VETMED_ENV.Trim().ToLowerInvariant() -ne 'production'" in start_server
    assert "scripts/start-server.ps1 is the production server launcher" in start_server
    assert "provision-postgres-runtime-role.py" in start_server
    assert "VETMED_ENV.Trim().ToLowerInvariant() -ne 'production'" in install_task
    assert "VETMED_ENV.Trim().ToLowerInvariant() -ne 'production'" in run_service
    assert "PostgreSQL least-privilege runtime-role provisioning/verification failed" in start_server
    assert "POSTGRES_USER=vetmed_migrator" in environment
    assert "VETMED_MIGRATION_DATABASE_URL=postgresql+psycopg://vetmed_migrator:" in environment
    assert "VETMED_DATABASE_URL=postgresql+psycopg://vetmed_app:" in environment
    assert "POSTGRES_USER:-vetmed_migrator" in compose
    assert "two different random secrets" in readme
    assert "Existing PostgreSQL Docker volumes" in readme
    assert "runtime role must be different" in role_provisioner
    assert "The migration role must be a PostgreSQL superuser to provision the runtime BYPASSRLS login." in role_provisioner
    assert "is_superuser or can_create_roles" not in role_provisioner
    assert "NOSUPERUSER NOCREATEDB NOCREATEROLE" in role_provisioner
    assert "ALTER DEFAULT PRIVILEGES" in role_provisioner
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in role_provisioner


def test_production_api_startup_fails_closed_for_elevated_postgres_roles():
    repository_root = Path(__file__).resolve().parents[3]
    main_source = (repository_root / "apps" / "server" / "app" / "main.py").read_text(encoding="utf-8")
    guard = (repository_root / "apps" / "server" / "app" / "schema_guard.py").read_text(encoding="utf-8")
    acceptance = (repository_root / "scripts" / "check-postgres-runtime-role.py").read_text(encoding="utf-8")

    assert "assert_runtime_role_is_restricted(connection)" in main_source
    assert 'if APP_ENV == "production":' in main_source
    assert "rolsuper" in guard
    assert "rolcreatedb" in guard
    assert "rolcreaterole" in guard
    assert "has_schema_privilege" in guard
    assert "user relation ownership" in guard
    assert "assert_runtime_role_is_restricted(runtime_connection)" in acceptance

def test_desktop_session_expiry_clears_authenticated_patient_and_attachment_state():
    repository_root = Path(__file__).resolve().parents[3]
    api = (repository_root / "apps" / "desktop" / "src" / "api.ts").read_text(encoding="utf-8")
    app = (repository_root / "apps" / "desktop" / "src" / "App.tsx").read_text(encoding="utf-8")

    assert "SESSION_EXPIRED_EVENT = 'vetmed:session-expired'" in api
    assert "function expireSessionIfCurrent(token: string | null)" in api
    assert "getToken() !== token" in api
    assert "window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))" in api
    assert "response.status === 401" in api
    assert "expireSessionIfCurrent(token)" in api
    assert "window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired)" in app
    assert "setActiveUser(null)" in app
    assert "setAttachmentPreview(null)" in app
    assert "setMedicalReport(null)" in app
    assert "setOwnerPhotoUrl(null)" in app
    assert "setSelectedPetPhotoAvailable(false)" in app
    assert "setShowVisitForm(false)" in app
    assert "setSection('overview')" in app

def test_webview2_bootstrapper_is_signature_verified_before_execution_and_removed_afterward():
    repository_root = Path(__file__).resolve().parents[3]
    build_script = (repository_root / "BUILD_VET_MED_ONE_CLICK.ps1").read_text(encoding="utf-8")
    start = build_script.index("function Install-WebView2IfMissing")
    end = build_script.index("function Import-VsDevEnvironment", start)
    block = build_script[start:end]

    assert "Get-AuthenticodeSignature -FilePath $Bootstrapper" in block
    assert "$Signature.Status -ne 'Valid'" in block
    assert "CN\\s*=\\s*Microsoft Corporation" in block
    assert block.index("Get-AuthenticodeSignature") < block.index("Start-Process -FilePath $Bootstrapper")
    assert "Remove-Item -LiteralPath $Bootstrapper -Force" in block
    assert "finally {" in block


def test_shared_clinic_acceptance_refuses_non_test_nonlocal_or_nonempty_databases():
    repository_root = Path(__file__).resolve().parents[3]
    script = (repository_root / "scripts" / "run-shared-clinic-lan.py").read_text(encoding="utf-8")

    assert "VETMED_SHARED_DB_CONFIRM" in script
    assert "DISPOSABLE_TEST_DATABASE" in script
    assert 'parsed_url.host not in {"127.0.0.1", "localhost", "::1"}' in script
    assert '("test", "accept", "ci")' in script
    assert "existing_tables" in script
    assert "if existing_tables:" in script
    assert "before" in script

def test_postgres_concurrency_acceptance_runs_api_lifespan_with_the_restricted_runtime_role():
    repository_root = Path(__file__).resolve().parents[3]
    workflow = (repository_root / ".github" / "workflows" / "vetmed-v1-acceptance.yml").read_text(encoding="utf-8")
    concurrency = (repository_root / "scripts" / "check-postgres-fefo-concurrency.py").read_text(encoding="utf-8")

    assert "Provision least-privilege production API role" in workflow
    assert "scripts/provision-postgres-runtime-role.py" in workflow
    assert "vetmed_app:vetmed_runtime_ci_only@" in workflow
    assert "async with app.router.lifespan_context(app):" in concurrency
    main_source = (repository_root / "apps" / "server" / "app" / "main.py").read_text(encoding="utf-8")
    guard = (repository_root / "apps" / "server" / "app" / "schema_guard.py").read_text(encoding="utf-8")
    assert "assert_runtime_role_is_restricted(connection)" in main_source
    assert "def assert_runtime_role_is_restricted(" in guard

def test_application_environment_mode_is_normalized_and_rejects_unknown_values():
    repository_root = Path(__file__).resolve().parents[3]
    config = (repository_root / "apps" / "server" / "app" / "config.py").read_text(encoding="utf-8")

    assert 'APP_ENV = os.getenv("VETMED_ENV", "development").strip().lower() or "development"' in config
    assert '{"development", "production", "test"}' in config
    assert "VETMED_ENV must be one of: development, production, test" in config

