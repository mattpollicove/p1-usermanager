<#
.SYNOPSIS
    Creates Active Directory Global Security groups parsed from the MemberOf column of a user CSV.
.DESCRIPTION
    Target structure: OU=Groups,OU=Scottsdale,DC=pollicove,DC=net
    Automatically creates missing parent/target OUs and skips groups that already exist.
    Intended for non-production / testing environments.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string]$CsvPath = ".\users.csv",

    [Parameter(Mandatory = $false)]
    [string]$TargetGroupOU = "OU=Groups,OU=Scottsdale,DC=pollicove,DC=net"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Import-Module ActiveDirectory

function Ensure-ADOrganizationalUnit {
    param(
        [Parameter(Mandatory = $true)]
        [string]$DistinguishedName
    )

    if (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$DistinguishedName'" -ErrorAction SilentlyContinue) {
        return
    }

    # Walk from top-most parent down to leaf OU so missing ancestors are created in order
    $parts = $DistinguishedName -split ",(?=(?:[^""]*""[^""]*"")*[^""]*$)"
    $ouParts = @($parts | Where-Object { $_ -like "OU=*" })
    $domainParts = @($parts | Where-Object { $_ -like "DC=*" })
    [array]::Reverse($ouParts)

    $currentPath = ($domainParts -join ",")
    foreach ($ou in $ouParts) {
        $currentPath = "$ou,$currentPath"
        $ouName = ($ou -replace "^OU=", "") -replace "\\,", ","
        $parentPath = ($currentPath -split ",", 2)[1]

        if (-not (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$currentPath'" -ErrorAction SilentlyContinue)) {
            Write-Host "Creating OU: $currentPath" -ForegroundColor Cyan
            New-ADOrganizationalUnit -Name $ouName -Path $parentPath -ProtectedFromAccidentalDeletion $false
        }
    }
}

if (-not (Test-Path -Path $CsvPath)) {
    throw "CSV file not found at path: $CsvPath"
}

Ensure-ADOrganizationalUnit -DistinguishedName $TargetGroupOU

$rows = Import-Csv -Path $CsvPath
$groupNames = New-Object System.Collections.Generic.HashSet[string]([System.StringComparer]::OrdinalIgnoreCase)

foreach ($row in $rows) {
    if ([string]::IsNullOrWhiteSpace($row.MemberOf)) { continue }

    $dnEntries = $row.MemberOf -split ";"
    foreach ($entry in $dnEntries) {
        $trimmed = $entry.Trim()
        if ([string]::IsNullOrWhiteSpace($trimmed)) { continue }

        # Extract CN=<GroupName>
        if ($trimmed -match "(?i)^CN=([^,]+)") {
            $cn = $matches[1].Trim()
            [void]$groupNames.Add($cn)
        }
    }
}

Write-Host "Found $($groupNames.Count) unique group(s) to ensure in '$TargetGroupOU'." -ForegroundColor Yellow

foreach ($groupName in $groupNames) {
    $existing = Get-ADGroup -Filter "Name -eq '$groupName'" -SearchBase $TargetGroupOU -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "Group already exists, skipping: $($existing.DistinguishedName)" -ForegroundColor DarkGray
        continue
    }

    # sAMAccountName max length in AD is 20 characters; truncate if needed for test environments
    $samName = if ($groupName.Length -gt 20) { $groupName.Substring(0, 20) } else { $groupName }

    Write-Host "Creating Global group '$groupName' in '$TargetGroupOU'..." -ForegroundColor Green
    New-ADGroup `
        -Name $groupName `
        -SamAccountName $samName `
        -GroupScope Global `
        -GroupCategory Security `
        -Path $TargetGroupOU `
        -Description "Imported from source MemberOf list for testing"
}