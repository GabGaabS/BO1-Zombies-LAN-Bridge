@echo off
setlocal DisableDelayedExpansion
set "KINO_PACK=%~f0"
set "KINO_VERIF=0"
cd /d "%SystemRoot%\System32" || exit /b 1
set "KINO_LEGACY=0"
set "KINO_EXPORT=0"
if /i "%~2"=="--legacy" set "KINO_LEGACY=1"
if /i "%~1"=="--report" goto report
if /i "%~1"=="--export" (
  set "KINO_EXPORT=1"
  goto report
)
if /i "%~1"=="--check" set "KINO_VERIF=1"
if not "%~1"=="" if "%KINO_VERIF%"=="0" exit /b 2
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -Command ^
  "$ErrorActionPreference='Stop';" ^
  "$check=$env:KINO_VERIF -eq '1';" ^
  "$src=[IO.Path]::GetDirectoryName($env:KINO_PACK);" ^
  "$root=Join-Path $env:LOCALAPPDATA 'Plutonium';" ^
  "$exe=Join-Path $root 'bin\plutonium-bootstrapper-win32.exe';" ^
  "if(!(Test-Path -LiteralPath $exe -PathType Leaf)){throw 'Plutonium T5 introuvable. Ouvre son lanceur une fois.'};" ^
  "if(!$check -and (Get-Process -Name 'plutonium-bootstrapper*','BlackOps','t5sp' -ErrorAction SilentlyContinue)){throw 'Ferme BO1 avant de lancer ce test.'};" ^
  "$game=Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Steam\steamapps\common\Call of Duty Black Ops';" ^
  "if(!$check -and !(Test-Path -LiteralPath (Join-Path $game 'BlackOps.exe') -PathType Leaf)){" ^
  " Add-Type -AssemblyName System.Windows.Forms;" ^
  " $dlg=New-Object Windows.Forms.OpenFileDialog;" ^
  " $dlg.Title='Choisis BlackOps.exe dans le dossier BO1 de Steam';" ^
  " $dlg.Filter='Black Ops|BlackOps.exe';" ^
  " if($dlg.ShowDialog() -ne 'OK'){exit 1};" ^
  " if([IO.Path]::GetFileName($dlg.FileName) -ne 'BlackOps.exe'){throw 'Choisis BlackOps.exe'};" ^
  " $game=[IO.Path]::GetDirectoryName($dlg.FileName);" ^
  "};" ^
  "if(($game+$root) -match '[+;]'){throw 'Chemin non pris en charge par T5'};" ^
  "function Assert-KinoPath($path){" ^
  " if((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Chemin redirige. Installation annulee.'};" ^
  "};" ^
  "$base=Join-Path $env:LOCALAPPDATA 'T5ZR-Kino';" ^
  "Assert-KinoPath $base; Assert-KinoPath $root;" ^
  "$dir=$root;" ^
  "foreach($part in 'storage','t5','mods','t5zr_party'){" ^
  " $dir=Join-Path $dir $part; Assert-KinoPath $dir;" ^
  "};" ^
  "$configs=@{};" ^
  "foreach($line in [IO.File]::ReadAllLines($env:KINO_PACK)){" ^
  " if($line -cmatch '^::CFG (zr[a-z0-9_]+\.cfg) ([A-Za-z0-9+/=]*)$'){$configs.Add($Matches[1],[Convert]::FromBase64String($Matches[2]))};" ^
  "};" ^
  "if($configs.Count -ne __COUNT__ -or !$configs.ContainsKey('zrinit.cfg')){throw 'Configuration manquante.'};" ^
  "$files=@{'mod.ff'='__ZONE__';'description.txt'='__DESC__'};" ^
  "function Get-KinoDigest($filePath){" ^
  " $h=[Security.Cryptography.SHA256]::Create();" ^
  " try{[BitConverter]::ToString($h.ComputeHash([IO.File]::ReadAllBytes($filePath))).Replace('-','')}finally{$h.Dispose()};" ^
  "};" ^
  "$exists=Test-Path -LiteralPath $dir;" ^
  "$prior='15c8d27a9ee3e9cad0b7ac05f6dceaa0637214a9306fad9ffc104bf4f4e1b2be'; $upgrade=$false;" ^
  "if($exists -and @(Get-ChildItem -LiteralPath $dir -Force).Count -ne 2){throw 'Dossier t5zr_party different. Aucun remplacement.'};" ^
  "foreach($file in $files.Keys){" ^
  " $source=Join-Path $src $file; Assert-KinoPath $source;" ^
  " if((Get-KinoDigest $source) -ne $files[$file]){throw 'Fichier incorrect. Extrais le ZIP en entier.'};" ^
  " if($exists){" ^
  "  $target=Join-Path $dir $file; Assert-KinoPath $target;" ^
  "  $digest=Get-KinoDigest $target;" ^
  "  if($digest -ne $files[$file]){" ^
  "   if($file -ne 'mod.ff' -or $digest -ne $prior -or $check){throw 'Menu local different. Aucun remplacement.'};" ^
  "   $upgrade=$true;" ^
  "  };" ^
  " };" ^
  "};" ^
  "if(!$exists){" ^
  " [IO.Directory]::CreateDirectory($dir) | Out-Null;" ^
  " foreach($file in $files.Keys){[IO.File]::Copy((Join-Path $src $file),(Join-Path $dir $file),$false)};" ^
  "}elseif($upgrade){" ^
  " $name='t5zr_party-backup-'+[guid]::NewGuid().ToString('N');" ^
  " $backup=Join-Path $root ('storage\t5\'+$name);" ^
  " [IO.Directory]::CreateDirectory($backup) | Out-Null; Assert-KinoPath $backup;" ^
  " $tmp=Join-Path $backup 'update.tmp'; $old=Join-Path $backup 'mod.ff'; $ff=Join-Path $dir 'mod.ff';" ^
  " [IO.File]::Copy((Join-Path $src 'mod.ff'),$tmp,$false);" ^
  " if((Get-KinoDigest $tmp) -ne $files['mod.ff'] -or (Get-KinoDigest $ff) -ne $prior -or (Test-Path -LiteralPath $old)){throw 'Mise a jour annulee.'};" ^
  " [IO.File]::Replace($tmp,$ff,$old);" ^
  " if((Get-KinoDigest $old) -ne $prior -or (Get-KinoDigest $ff) -ne $files['mod.ff']){throw 'Controle apres mise a jour en echec.'};" ^
  " Write-Host ('Sauvegarde dans storage/t5/'+$name+'/mod.ff');" ^
  "};" ^
  "$homeTest=Join-Path $base ('party_'+[Guid]::NewGuid().ToString('N'));" ^
  "foreach($sub in 'main','mods\t5zr_party'){" ^
  " $d=Join-Path $homeTest $sub;" ^
  " [IO.Directory]::CreateDirectory($d) | Out-Null;" ^
  " foreach($file in $configs.Keys){[IO.File]::WriteAllBytes((Join-Path $d $file),$configs[$file])};" ^
  "};" ^
  "[IO.File]::Copy((Join-Path $dir 'description.txt'),(Join-Path $d 'description.txt'),$false);" ^
  "if($check){Write-Host 'Profil local verifie sans lancement.';exit 0};" ^
  "$q=[char]34;" ^
  "$argsT5='t5sp '+$q+$game+$q+' -lan -name T5ZR-Portable +set fs_homepath '+$q+$homeTest+$q+' +set fs_game mods/t5zr_party +set net_port 28964 +set r_fullscreen 0 +set r_mode 1280x720 +set com_maxfps 45 +set cl_allowDownload 0 +set logfile 2 +exec zrinit.cfg';" ^
  "Write-Host 'Essai LAN. Attends le signal au menu principal avant de rejoindre le salon.';" ^
  "Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList $argsT5 -WindowStyle Normal;"
if errorlevel 1 (
  if "%KINO_VERIF%"=="0" pause
  exit /b 1
)
exit /b 0

:report
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command ^
  "$ErrorActionPreference='Stop';try{" ^
  " $base=Join-Path $env:LOCALAPPDATA 'T5ZR-Kino'; $p=$base;" ^
  " $profile='party'; $mod='t5zr_party';" ^
  " if($env:KINO_LEGACY -eq '1'){$profile='portable'; $mod='t5zr_link'};" ^
  " foreach($part in '',$profile,'mods',$mod,'console.log'){" ^
  "  if($part -eq $profile){" ^
  "   $entry=Get-ChildItem -LiteralPath $p -Directory -Force | Where-Object { $_.Name -cmatch ('^'+$profile+'_[a-f0-9]{32}$') } | Sort-Object CreationTimeUtc -Descending | Select-Object -First 1;" ^
  "   if(!$entry){throw 'absent'}; $p=$entry.FullName;" ^
  "  }elseif($part){$p=Join-Path $p $part};" ^
  "  if((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'redirect'};" ^
  " };" ^
  " $s=[IO.File]::Open($p,'Open','Read','ReadWrite');" ^
  " try{" ^
  "  $size=$s.Length;" ^
  "  if($env:KINO_EXPORT -eq '1'){" ^
  "   $name='kino-'+$profile+'-'+[guid]::NewGuid().ToString('N')+'.log';" ^
  "   $out=[IO.File]::Open((Join-Path $base $name),'CreateNew','Write','None');" ^
  "   try{" ^
  "    $buf=New-Object byte[] 65536;" ^
  "    while($size -gt 0){" ^
  "     $n=$s.Read($buf,0,[int][Math]::Min(65536L,$size)); if(!$n){throw 'log changed'};" ^
  "     $out.Write($buf,0,$n); $size-=$n;" ^
  "    };" ^
  "   }finally{$out.Dispose()};" ^
  "   $name; exit 0;" ^
  "  };" ^
  "  $buf=New-Object byte[] 65536; $prefix=''; $found=$false;" ^
  "  while($size -gt 0){" ^
  "   $n=$s.Read($buf,0,[int][Math]::Min(65536L,$size)); if(!$n){throw 'log changed'}; $size-=$n;" ^
  "   $lines=($prefix+[Text.Encoding]::ASCII.GetString($buf,0,$n)).Split([char]10);" ^
  "   $prefix=$lines[-1];" ^
  "   for($i=0;$i -lt $lines.Length-1;$i++){" ^
  "    $event=switch -Regex ($lines[$i] -replace '\^[0-9]',''){__REPORT__};" ^
  "    if($event){$found=$true; $event};" ^
  "   };" ^
  "  };" ^
  "  if(!$found){'no_markers'};" ^
  " }finally{$s.Dispose()};" ^
  "}catch{'report_unavailable';exit 1}"
exit /b %errorlevel%
