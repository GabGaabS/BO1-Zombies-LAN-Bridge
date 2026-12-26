@echo off
setlocal DisableDelayedExpansion
cd /d "%SystemRoot%\System32" || exit /b 1
echo Kino    Derniere recherche du dernier profil LAN du portable
echo.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command ^
  "$ErrorActionPreference='Stop';" ^
  "try{" ^
  " $p=Join-Path $env:LOCALAPPDATA 'T5ZR-Kino';" ^
  " foreach($part in '', '*', 'mods', 't5zr_party', 'console.log'){" ^
  "  if($part -eq '*'){" ^
  "   $entry=Get-ChildItem -LiteralPath $p -Directory -Force | Where-Object { $_.Name -cmatch '^party_[a-f0-9]{32}$' } | Sort-Object CreationTimeUtc -Descending | Select-Object -First 1;" ^
  "   if(!$entry){throw 'absent'}; $p=$entry.FullName" ^
  "  }elseif($part){$p=Join-Path $p $part};" ^
  "  if((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'redirect'}" ^
  " };" ^
  " $s=[IO.File]::Open($p,'Open','Read','ReadWrite');" ^
  " try{" ^
  "  if($s.Length -gt 16MB){throw 'size'};" ^
  "  $text=[IO.StreamReader]::new($s,[Text.Encoding]::ASCII).ReadToEnd()" ^
  " }finally{$s.Dispose()};" ^
  " $result='Aucune recherche terminee.'; $active=$false; $filtered=''; $history=$false;" ^
  " $lines=$text.Split([char]10);" ^
  " for($i=0;$i -lt $lines.Count-1;$i++){" ^
  "  $line=($lines[$i] -replace '\x5e[0-9]','').Trim();" ^
  "  if($line -match '^(logfile opened|----- FS_Startup|execing zrscan\.cfg)'){" ^
  "   $active=$line -eq 'execing zrscan.cfg from disk'; $result='Aucune recherche terminee.'; $filtered=''; $history=$false" ^
  "  }elseif($line -eq 'execing zrlist.cfg from disk'){" ^
  "   $active=$false; $history=$result.StartsWith('Serveurs = ')" ^
  "  }elseif($active -and $line -match '^([0-9]{1,5}) servers listed in browser with ([0-9]{1,6}) players\.$'){" ^
  "   $result='Serveurs = '+$Matches[1]+'    Joueurs = '+$Matches[2]; $filtered=''" ^
  "  }elseif($active -and $line -match '^([0-9]{1,5}) servers not listed \(filtered out by game browser settings\)\.?$'){" ^
  "   $filtered='    Filtres = '+$Matches[1]" ^
  "  }" ^
  " };" ^
  " if($history){Write-Host 'Derniere recherche avant le retour au menu. Actualise avec R avant de choisir.' -ForegroundColor Yellow};" ^
  " Write-Host ($result+$filtered) -ForegroundColor Cyan" ^
  "}catch{Write-Host 'Journal LAN indisponible.';exit 1}"
echo.
echo Ce compteur ne confirme pas une entree au salon.
pause
