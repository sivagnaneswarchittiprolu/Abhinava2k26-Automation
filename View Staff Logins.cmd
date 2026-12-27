@echo off
title ABHINAVA - Private initial logins
setlocal
set "CREDENTIAL_FILE=%LOCALAPPDATA%\Abhinava26\staff.dpapi"
if not exist "%CREDENTIAL_FILE%" (
  echo No legacy encrypted staff password file was found.
  echo This version does not save or display existing staff passwords.
  echo A fresh install prints its first admin password in the Start Event terminal.
  echo If an admin password was lost, stop the server and run this from the portal folder:
  echo   python portal.py --reset-admin your-admin-email
  echo The reset password will be printed in that terminal. Save it privately.
  pause
  exit /b 1
)
echo Private legacy staff password. Do not share your screen.
echo Close this window when finished.
set "PSModulePath="
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $s=Get-Content -LiteralPath $env:CREDENTIAL_FILE | ConvertTo-SecureString; [System.Net.NetworkCredential]::new('', $s).Password"
pause

