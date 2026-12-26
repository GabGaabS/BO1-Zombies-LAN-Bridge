@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command ^
  "$ErrorActionPreference='Stop';try{" ^
  " $keygen=Join-Path $env:SystemRoot 'System32\OpenSSH\ssh-keygen.exe';" ^
  " if(!(Test-Path -LiteralPath $keygen)){throw 'OpenSSH'};" ^
  " $root=Join-Path $env:LOCALAPPDATA 'T5ZR-Kino'; $dir=Join-Path $root 'ssh-upload';" ^
  " foreach($d in $root,$dir){" ^
  "  $item=[IO.Directory]::CreateDirectory($d);" ^
  "  if($item.Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'redirect'};" ^
  " };" ^
  " $me=[Security.Principal.WindowsIdentity]::GetCurrent().User;" ^
  " $acl=[IO.Directory]::GetAccessControl($dir);" ^
  " if(!$acl.GetOwner([Security.Principal.SecurityIdentifier]).Equals($me)){throw 'owner'};" ^
  " $acl.SetAccessRuleProtection($true,$false);" ^
  " foreach($rule in $acl.Access){$acl.RemoveAccessRuleSpecific($rule)};" ^
  " $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($me,'FullControl','ContainerInherit,ObjectInherit','None','Allow'));" ^
  " [IO.Directory]::SetAccessControl($dir,$acl);" ^
  " $key=Join-Path $dir 'id_ed25519'; $pub=$key+'.pub';" ^
  " if(!(Test-Path -LiteralPath $key) -and !(Test-Path -LiteralPath $pub)){" ^
  "  $q=[char]34; $a='-q -t ed25519 -N '+$q+$q+' -C kino-log-upload -f '+$q+$key+$q;" ^
  "  $proc=Start-Process -FilePath $keygen -ArgumentList $a -WindowStyle Hidden -Wait -PassThru;" ^
  "  if($proc.ExitCode -ne 0){throw 'generation'};" ^
  " };" ^
  " foreach($p in $key,$pub){if((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'redirect'}};" ^
  " $line=[IO.File]::ReadAllText($pub).Trim();" ^
  " if($line -cnotmatch '^ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43} kino-log-upload$'){throw 'format'};" ^
  " Write-Host 'Seule cette ligne publique est a transmettre au fixe. La cle privee reste sur ce PC.';" ^
  " Write-Output $line;" ^
  "}catch{Write-Host 'Association impossible. Verifie le client OpenSSH de Windows et le dossier local.'; exit 1}"
set "result=%errorlevel%"
if /i not "%~1"=="--quiet" pause
exit /b %result%
