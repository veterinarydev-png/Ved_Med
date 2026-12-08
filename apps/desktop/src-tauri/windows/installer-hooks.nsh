!macro NSIS_HOOK_POSTINSTALL
  ReadEnvStr $0 "VETMED_SKIP_SERVER_SETUP"
  StrCmp $0 "1" vetmed_setup_hook_done

  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON1 "Is this the first/main PC for this clinic?$\r$\n$\r$\nYes: automatically install PostgreSQL 17 and the Vet med API service on this PC.$\r$\nNo: this is an employee PC that will connect to an existing clinic host." IDYES vetmed_setup_host IDNO vetmed_setup_client

  vetmed_setup_host:
    DetailPrint "Setting up the Vet med clinic server..."
    ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\resources\server-package\scripts\first-run-local-server.ps1" -PackageRoot "$INSTDIR\resources\server-package" -ShowBootstrapToken' $1
    StrCmp $1 "0" vetmed_setup_host_done
    MessageBox MB_OK|MB_ICONSTOP "The desktop app was installed, but automatic server setup did not complete. Check C:\ProgramData\VetMed\setup.log for the exact error, then rerun the server setup script from the installed resources folder."
    Goto vetmed_setup_hook_done

  vetmed_setup_host_done:
    MessageBox MB_OK|MB_ICONINFORMATION "The Vet med clinic server is ready. If this is the first setup, copy the one-time manager token shown in the PowerShell window and paste it into Vet med. If the token is absent, a manager is already registered; sign in normally."
    IfFileExists "$INSTDIR\Vet med.exe" 0 vetmed_setup_hook_done
    Exec '"$INSTDIR\Vet med.exe"'
    Goto vetmed_setup_hook_done

  vetmed_setup_client:
    DetailPrint "Connecting this employee PC to the clinic host..."
    ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\resources\server-package\scripts\join-clinic.ps1" -Interactive' $1
    StrCmp $1 "10" vetmed_setup_client_ready
    StrCmp $1 "0" vetmed_setup_client_ready
    MessageBox MB_OK|MB_ICONEXCLAMATION "Clinic connection was not completed. You can retry by running the join-clinic script from the installed resources folder, or set the server address from Vet med login settings."

  vetmed_setup_client_ready:
    IfFileExists "$INSTDIR\Vet med.exe" 0 vetmed_setup_hook_done
    Exec '"$INSTDIR\Vet med.exe"'
  vetmed_setup_hook_done:
!macroend
