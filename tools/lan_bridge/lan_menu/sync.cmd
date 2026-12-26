@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
set "KINO_KIND=party"
set "KINO_SESSION="
set "KINO_GAME="
if /i "%~1"=="--legacy" (
  set "KINO_KIND=portable"
) else if /i "%~1"=="--session" (
  set "KINO_SESSION=%~2"
  set "KINO_GAME=%~3"
  if "%~2"=="" exit /b 2
  if "%~3"=="" exit /b 2
) else if not "%~1"=="" exit /b 2
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$base=Join-Path $env:LOCALAPPDATA 'T5ZR-Kino'; $keys=Join-Path $base 'ssh-upload';" ^
  "$ssh=Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe';" ^
  "$hostPin='kino-debian __HOST_KEY__'; $destination='t5zr@__ADDRESS__';" ^
  "function Assert-KinoLocal($path){" ^
  " if((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'redirect'}" ^
  "};" ^
  "function Send-KinoSnapshot([byte[]]$data,$digest){" ^
  " $cfg=[Diagnostics.ProcessStartInfo]::new();" ^
  " $cfg.FileName=$ssh; $cfg.WorkingDirectory=$keys; $cfg.UseShellExecute=$false; $cfg.CreateNoWindow=$true;" ^
  " $cfg.RedirectStandardInput=$true; $cfg.RedirectStandardOutput=$true; $cfg.RedirectStandardError=$true;" ^
  " $cfg.Arguments='-T -F none -i id_ed25519 -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none '+" ^
  " '-o StrictHostKeyChecking=yes -o UserKnownHostsFile=debian.pin -o GlobalKnownHostsFile=none '+" ^
  " '-o HostKeyAlias=kino-debian -o HostKeyAlgorithms=ssh-ed25519 -o ClearAllForwardings=yes '+" ^
  " '-o ConnectTimeout=5 -o ServerAliveInterval=5 -o ServerAliveCountMax=2 '+" ^
  " ($destination,'kino-v1',$kind,$id,$data.Length,$digest -join ' ');" ^
  " $child=[Diagnostics.Process]::Start($cfg);" ^
  " try{" ^
  "  $ack=$child.StandardOutput.ReadToEndAsync(); $errors=$child.StandardError.ReadToEndAsync();" ^
  "  $stream=$child.StandardInput.BaseStream; $write=$stream.WriteAsync($data,0,$data.Length);" ^
  "  if(!$write.Wait(15000)){return $false}; $stream.Close();" ^
  "  if(!$child.WaitForExit(15000)){return $false};" ^
  "  return ($child.ExitCode -eq 0 -and $ack.Result.Trim() -ceq ('OK '+$digest));" ^
  " }finally{if(!$child.HasExited){$child.Kill()}; $child.Dispose()}" ^
  "};" ^
  "function Read-KinoLog {" ^
  " $path=$base; foreach($part in $session,'mods',$mod,'console.log'){" ^
  "  $path=Join-Path $path $part; Assert-KinoLocal $path;" ^
  " };" ^
  " $s=[IO.File]::Open($path,'Open','Read','ReadWrite');" ^
  " try{" ^
  "  $size=$s.Length; if($size -lt 1 -or $size -gt 16MB){throw 'size'};" ^
  "  $buf=[byte[]]::new($size); $pos=0;" ^
  "  while($pos -lt $size){" ^
  "   $n=$s.Read($buf,$pos,($size-$pos)); if(!$n){throw 'changed'}; $pos+=$n;" ^
  "  };" ^
  "  return ,$buf;" ^
  " }finally{$s.Dispose()}" ^
  "};" ^
  "function Show-KinoBrowser([byte[]]$bytes){" ^
  " if($bytes.Length -lt $script:offset){$script:offset=0};" ^
  " $end=[Array]::LastIndexOf($bytes,[byte]10)+1;" ^
  " if($end -le $script:offset){return};" ^
  " $part=[Text.Encoding]::ASCII.GetString($bytes,$script:offset,($end-$script:offset));" ^
  " $script:offset=$end;" ^
  " foreach($raw in $part.Split([char]10)){" ^
  "  $line=($raw -replace '\x5e[0-9]','').Trim();" ^
  "  if($line -eq 'execing zrscan.cfg from disk'){Write-Host 'LAN    Recherche en cours'}" ^
  "  elseif($line -match '^([0-9]{1,5}) servers listed in browser with ([0-9]{1,6}) players\.$'){" ^
  "   Write-Host ('LAN    Serveurs = '+$Matches[1]+'    Joueurs = '+$Matches[2]) -ForegroundColor Cyan;" ^
  "   if([int]$Matches[1] -ne 1){Write-Host 'Ne rejoins aucun salon.'}" ^
  "  }elseif($line -match '^([0-9]{1,5}) servers not listed \(filtered out by game browser settings\)\.?$'){" ^
  "   Write-Host ('LAN    Serveurs filtres = '+$Matches[1])" ^
  "  }elseif($line -eq 'CL_ConnectParty() was called, calling Party_StopParty'){Write-Host 'LAN    Tentative de connexion au salon'}" ^
  "  elseif($line -match '^dwCheckConnections\(\) Secure socket timed out\b'){Write-Host 'LAN    Delai de connexion depasse'}" ^
  " }" ^
  "};" ^
  "try{" ^
  " foreach($path in $base,$keys,(Join-Path $keys 'id_ed25519'),$ssh){Assert-KinoLocal $path};" ^
  " $pin=Join-Path $keys 'debian.pin';" ^
  " if(!(Test-Path -LiteralPath $pin)){" ^
  "  $f=[IO.File]::Open($pin,'CreateNew','Write','None');" ^
  "  try{$bytes=[Text.Encoding]::ASCII.GetBytes($hostPin+[char]10); $f.Write($bytes,0,$bytes.Length)}finally{$f.Dispose()};" ^
  " };" ^
  " Assert-KinoLocal $pin; if([IO.File]::ReadAllText($pin).Trim() -cne $hostPin){throw 'pin'};" ^
  " $kind=$env:KINO_KIND; $mod='t5zr_party'; if($kind -eq 'portable'){$mod='t5zr_link'};" ^
  " $pattern='^'+$kind+'_([a-f0-9]{32})$'; $session=$env:KINO_SESSION; $game=$null;" ^
  " if($session){" ^
  "  if($env:KINO_GAME -notmatch '^[1-9][0-9]{0,9}$'){throw 'pid'};" ^
  "  $game=Get-Process -Id ([int]$env:KINO_GAME) -ErrorAction SilentlyContinue;" ^
  " }else{" ^
  "  $entry=Get-ChildItem -LiteralPath $base -Directory -Force | Where-Object { $_.Name -cmatch $pattern } | Sort-Object CreationTimeUtc -Descending | Select-Object -First 1;" ^
  "  $session=$entry.Name;" ^
  " };" ^
  " if(!$session -or $session -cnotmatch $pattern){throw 'profile'}; $id=$Matches[1];" ^
  "}catch{Write-Host 'Envoi indisponible. Verifie le profil, OpenSSH et Kino-Associer.cmd. Journal conserve sur ce PC.';exit 1};" ^
  "Write-Host 'Journal BO1 du test vers Debian. Laisse cette fenetre ouverte.';" ^
  "$offset=0; $last=''; $failure=$false; $hash=[Security.Cryptography.SHA256]::Create();" ^
  "try{" ^
  " do{" ^
  "  $final=!$game -or $game.HasExited;" ^
  "  try{" ^
  "   $data=Read-KinoLog; $digest=[BitConverter]::ToString($hash.ComputeHash($data)).Replace('-','').ToLowerInvariant();" ^
  "   $failedNow=$false;" ^
  "   if($digest -cne $last){" ^
  "    if($env:KINO_SESSION){try{Show-KinoBrowser $data}catch{Write-Host 'Compteurs LAN indisponibles.'}};" ^
  "    if(Send-KinoSnapshot $data $digest){" ^
  "     $last=$digest; Write-Host ('Debian a confirme '+$data.Length+' octets.');" ^
  "    }else{$failedNow=$true};" ^
  "   };" ^
  "  }catch{$failedNow=$true};" ^
  "  if($failedNow -and !$failure -and !$final){Write-Host 'Attente du journal ou du Debian. Nouvel essai automatique.'};" ^
  "  $failure=$failedNow;" ^
  "  if(!$final){[void]$game.WaitForExit(10000)};" ^
  " }until($final)" ^
  "}finally{$hash.Dispose()};" ^
  "if($failure){Write-Host 'Envoi non confirme. Verifie le dernier journal et relance Kino-Envoyer.cmd.';exit 1};" ^
  "Write-Host 'Journal du test synchronise.';exit 0"
exit /b %errorlevel%
