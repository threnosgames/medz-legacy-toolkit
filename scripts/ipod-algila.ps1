# SPDX-License-Identifier: GPL-3.0-or-later
# This file is part of MEDZ Legacy Toolkit.
# Copyright (C) 2026 Threnos Games
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# See the LICENSE file for the full license text.
# iPod mantıksal sürücü algılama — salt okunur. Hiçbir yazma yapmaz.
# Get-Disk / Get-Partition / Get-Volume kullanılır; Win32_DiskPartition association'ı
# çıkarılabilir USB medyada boş dönebiliyordu (kanıt: "mantıksal sürücüye bağlı değil").
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$out = @()
$disks = @(Get-Disk | Where-Object { $_.FriendlyName -match 'iPod|Apple' })
if (-not $disks) {
  $disks = @(Get-CimInstance Win32_DiskDrive | Where-Object { $_.Model -match 'iPod|Apple' })
}
if (-not $disks) { ConvertTo-Json -Compress @{ error = 'Apple/iPod disk bulunamadi' }; exit 0 }

foreach ($d in $disks) {
  $num = if ($null -ne $d.Number) { $d.Number } else { $d.Index }
  $parts = @(Get-Partition -DiskNumber $num -ErrorAction SilentlyContinue)
  foreach ($p in $parts) {
    if (-not $p.DriveLetter) { continue }
    $vol = Get-Volume -DriveLetter $p.DriveLetter -ErrorAction SilentlyContinue
    $ld  = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($p.DriveLetter):'" -ErrorAction SilentlyContinue
    $out += [pscustomobject]@{
      drive = "$($p.DriveLetter)"
      label = $(if ($vol) { $vol.FileSystemLabel } elseif ($ld) { $ld.VolumeName } else { '' })
      fs    = $(if ($vol) { $vol.FileSystem } elseif ($ld) { $ld.FileSystem } else { '' })
      size  = $(if ($vol) { $vol.Size } elseif ($ld) { $ld.Size } else { 0 })
      free  = $(if ($vol) { $vol.SizeRemaining } elseif ($ld) { $ld.FreeSpace } else { 0 })
      model = $(if ($d.FriendlyName) { $d.FriendlyName } else { $d.Model })
    }
  }
}
if (-not $out) { ConvertTo-Json -Compress @{ error = 'iPod diskinde bagli surucu harfi yok' }; exit 0 }
ConvertTo-Json -Compress $out
