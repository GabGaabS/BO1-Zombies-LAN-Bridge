function Read-KinoRoutes([string]$Path,[string]$Guest,[string]$Desktop) {
    # PktMon PCAPNG, Ethernet, IPv4. Only inspect the first 42 frame bytes.
    $ErrorActionPreference = 'Stop'
    $counts = [ordered]@{
        'Recherche R vers le relais du fixe' = 0
        'Reponse du relais au navigateur' = 0
        'Session vers le relais du fixe' = 0
        'Reponse du fixe au port de session' = 0
        'Vers le port de session du fixe' = 0
        'Vers un autre port du fixe' = 0
        'Vers une autre adresse du LAN' = 0
        'Vers la boucle locale' = 0
        'Vers une autre destination' = 0
        'Trames observees' = 0
        'En-tetes UDP lus' = 0
        'Trames tronquees ou illisibles' = 0
    }
    $file = $null
    $sizes = [Collections.Generic.List[uint32]]::new()
    try {
        $g = [ipaddress]::Parse($Guest).GetAddressBytes()
        $d = [ipaddress]::Parse($Desktop).GetAddressBytes()
        if ($g.Length -ne 4 -or $d.Length -ne 4 -or ![BitConverter]::IsLittleEndian) {throw 'format'}
        $gid = [BitConverter]::ToUInt32($g,0)
        $did = [BitConverter]::ToUInt32($d,0)
        if ($gid -eq $did -or ($gid -band 0xffffff) -ne ($did -band 0xffffff)) {throw 'pair'}
        $file = [IO.File]::OpenRead($Path)
        if ($file.Length -gt 32MB -or $file.Length -lt 28) {throw 'size'}
        $reader = [IO.BinaryReader]::new($file)
        $section = $false
        $links = [Collections.Generic.List[int]]::new()
        while ($file.Position -lt $file.Length) {
            $start = $file.Position
            $kind = $reader.ReadUInt32()
            $size = $reader.ReadUInt32()
            $end = $start + $size
            if ($size -lt 12 -or ($size % 4) -or $end -gt $file.Length) {throw 'block'}
            $file.Position = $end - 4
            if ($reader.ReadUInt32() -ne $size) {throw 'trailer'}
            $file.Position = $start + 8
            try {
                if ($kind -eq 0x0a0d0d0a) {
                    if ($size -lt 28 -or $reader.ReadUInt32() -ne 0x1a2b3c4d) {throw 'section'}
                    $section = $true
                    $links.Clear()
                    continue
                }
                if (!$section) {throw 'header'}
                if ($kind -eq 1) {
                    if ($size -lt 20) {throw 'interface'}
                    $links.Add($reader.ReadUInt16())
                    continue
                }
                if ($kind -ne 6) {continue}
                $counts['Trames observees']++
                if ($size -lt 32) {$counts['Trames tronquees ou illisibles']++; continue}
                $idx = $reader.ReadUInt32()
                $file.Position = $start + 20
                $cap = $reader.ReadUInt32()
                $orig = $reader.ReadUInt32()
                if ($sizes.Count -lt 2) {$sizes.Add($orig)}
                if ($idx -ge $links.Count -or $links[$idx] -ne 1 -or $cap -lt 42 -or $cap -gt $size-32 -or $orig -lt $cap) {
                    $counts['Trames tronquees ou illisibles']++
                    continue
                }
                $b = $reader.ReadBytes(42)
                if ($b[12] -ne 8 -or $b[13] -ne 0) {$counts['Trames tronquees ou illisibles']++; continue}
                if ($b[23] -ne 17) {continue}
                if ($b[14] -ne 69 -or ($b[20] -band 31) -or $b[21]) {
                    $counts['Trames tronquees ou illisibles']++
                    continue
                }
                $src = [BitConverter]::ToUInt32($b,26)
                $dst = [BitConverter]::ToUInt32($b,30)
                $sp = 256 * $b[34] + $b[35]
                $dp = 256 * $b[36] + $b[37]
                $counts['En-tetes UDP lus']++
                if ($src -eq $did -and $dst -eq $gid -and $sp -eq 28965 -and $dp -eq 28964) {
                    $counts['Reponse du relais au navigateur']++
                } elseif ($src -eq $did -and $dst -eq $gid -and $sp -in 28965,3074 -and $dp -eq 3074) {
                    $counts['Reponse du fixe au port de session']++
                } elseif ($src -eq $gid -and $sp -in 3074,28964) {
                    if ($dst -eq $did) {
                        if ($dp -eq 28965 -and $sp -eq 28964) {$counts['Recherche R vers le relais du fixe']++}
                        elseif ($dp -eq 28965) {$counts['Session vers le relais du fixe']++}
                        elseif ($dp -eq 3074) {$counts['Vers le port de session du fixe']++}
                        else {$counts['Vers un autre port du fixe']++}
                    } elseif ($b[30] -eq 127) {$counts['Vers la boucle locale']++}
                    elseif (($dst -band 0xffffff) -eq ($gid -band 0xffffff)) {$counts['Vers une autre adresse du LAN']++}
                    else {$counts['Vers une autre destination']++}
                }
            } finally {$file.Position = $end}
        }
    } catch {
        Write-Output 'Capture absente, trop grande ou format PCAPNG non reconnu. Resultat indisponible.'
        return
    } finally {if ($null -ne $file) {$file.Dispose()}}
    foreach ($item in $counts.GetEnumerator()) {Write-Output ("{0} = {1}" -f $item.Key,$item.Value)}
    if (!$counts['Recherche R vers le relais du fixe'] -or !$counts['Reponse du relais au navigateur']) {
        Write-Output 'Aller-retour de recherche incomplet. Les zeros ne permettent pas de conclure.'
        if ($sizes.Count) {Write-Output ("Premieres tailles en octets = " + ($sizes -join ', '))}
    }
}
