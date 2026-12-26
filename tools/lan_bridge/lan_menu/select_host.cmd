@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
echo Kino der Toten    Zombies    LAN
echo.
echo 1. Verifier et choisir __LABEL__ sur __HOST__:28964
echo 2. Annuler
choice /c 12 /n
if not "%errorlevel%"=="1" exit /b 0
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command ^
  "$ErrorActionPreference='Stop';" ^
  "try{" ^
  " if([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -gt __UNTIL__){throw 'Selection expiree. Redemande le fichier au fixe.'};" ^
  " $src=[ipaddress]'__GUEST__'; $dest=[ipaddress]'__HOST__';" ^
  " $net=@(Get-NetIPAddress -IPAddress $src.IPAddressToString -AddressFamily IPv4 -ErrorAction SilentlyContinue);" ^
  " if($net.Count -ne 1 -or $net[0].PrefixLength -ne 24 -or $net[0].AddressState -ne 'Preferred'){throw 'Adresse du portable ou masque different.'};" ^
  " $exe=Join-Path $env:LOCALAPPDATA 'Plutonium\bin\plutonium-bootstrapper-win32.exe';" ^
  " $titles=@('Plutonium T5 Co-Op (r5369) (LAN)','Plutonium T5 Co-Op (r5417) (LAN)');" ^
  " $game=@(Get-Process -Name 'plutonium-bootstrapper-win32' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe -and $_.MainWindowTitle -cin $titles });" ^
  " if($game.Count -ne 1){throw 'Garde une seule fenetre T5 Co-Op LAN ouverte (r5369 ou r5417).'};" ^
  " $ports=@(Get-NetUDPEndpoint -OwningProcess $game[0].Id | Select-Object -ExpandProperty LocalPort);" ^
  " if($ports -notcontains 28964){throw 'Ouvre le profil Kino-Portable du pack Debian.'};" ^
  " function Read-KinoReply([string]$verb){" ^
  "  $udp=[Net.Sockets.UdpClient]::new([Net.IPEndPoint]::new($src,0));" ^
  "  try{" ^
  "   $udp.Client.ReceiveTimeout=2000; $udp.Connect($dest,28964);" ^
  "   $bytes=[byte[]](255,255,255,255)+[Text.Encoding]::ASCII.GetBytes($verb);" ^
  "   [void]$udp.Send($bytes,$bytes.Length); $peer=[Net.IPEndPoint]::new([ipaddress]::Any,0);" ^
  "   $reply=$udp.Receive([ref]$peer);" ^
  "   if($peer.Address.Equals($dest) -and $peer.Port -eq 28964 -and $reply.Length -ge 5 -and $reply.Length -le 1024 -and [BitConverter]::ToUInt32($reply,0) -eq [uint32]::MaxValue){" ^
  "    return [Text.Encoding]::ASCII.GetString($reply,4,$reply.Length-4)" ^
  "   }" ^
  "  }catch [Net.Sockets.SocketException]{return ''}finally{$udp.Dispose()}" ^
  " };" ^
  " $settings=Read-KinoReply 'connectReq';" ^
  " $q=[char]34; $expected='connectRes '+$q+'mods/t5zr_party'+$q+' '+$q+'__LABEL__'+$q+' '+$q+'frontend'+$q+' '+$q+'zom'+$q;" ^
  " if(!$settings){throw 'Le fixe ne repond pas.'};" ^
  " if($settings -cnotmatch ('^'+[regex]::Escape($expected)+'(?:[ \n\x00]|$)')){throw 'La reponse ne correspond pas au profil du fixe.'};" ^
  " Write-Host 'Profil du fixe confirme    __LABEL__    Menu Zombies' -ForegroundColor Green;" ^
  " $listing=Read-KinoReply 'getinfo xxx';" ^
  " if($listing -cmatch '^infoResponse(?:\n| )'){Write-Host 'Reponse a getinfo recue.'}else{Write-Host 'Pas de reponse a getinfo. Le groupe LAN utilise aussi 2getinfo.'};" ^
  " Write-Host 'Attends le selecteur du fixe, puis appuie sur R dans Recherche locale.';" ^
  " Write-Host 'Ce controle ne dit pas quel salon BO1 a selectionne. Verifie la reponse du fixe et le compteur.';" ^
  " Write-Host 'Si le portable heberge aussi un salon ou si la cible est ambigue, annule avec Echap.';" ^
  "}catch{Write-Host ('Arret. '+$_.Exception.Message); exit 1}"
set "result=%errorlevel%"
pause
exit /b %result%
