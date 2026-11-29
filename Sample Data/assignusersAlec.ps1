<#
.SYNOPSIS
    Assigns existing Active Directory users to groups based on the MemberOf column in a CSV file.
.DESCRIPTION
    Reads users from CSV, verifies both the user and target groups exist, and adds missing group memberships.
    Default User SearchBase: OU=PilotUsers,DC=pollicove,DC=net
    Default Group SearchBase: OU=Groups,OU=Scottsdale,DC=pollicove,DC=net
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [string]$CsvPath = ".\users.csv",

    [Parameter(Mandatory = $false)]
    [string]$TargetUserOU = "OU=PilotUsers,DC=pollicove,DC=net",

    [Parameter(Mandatory = $false)]
    [string]$TargetGroupOU = "OU=Groups,OU=Scottsdale,DC=pollicove,DC=net"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Import-Module ActiveDirectory

# Pre-flight validation checks
if (-not (Test-Path -Path $CsvPath)) {
    throw "CSV file not found at path: $CsvPath"
}

if (-not (Get-ADObject -Filter "DistinguishedName -eq '$TargetUserOU'" -ErrorAction SilentlyContinue)) {
    throw "Target user OU '$TargetUserOU' does not exist in Active Directory."
}

if (-not (Get-ADObject -Filter "DistinguishedName -eq '$TargetGroupOU'" -ErrorAction SilentlyContinue)) {
    throw "Target group OU '$TargetGroupOU' does not exist in Active Directory."
}

$rows = Import-Csv -Path $CsvPath

foreach ($row in $rows) {
    $samAccountName = $row.UserSAMAccountName.Trim()
    if ([string]::IsNullOrWhiteSpace($samAccountName)) {
        Write-Warning "Skipping row with empty UserSAMAccountName."
        continue
    }

    if ([string]::IsNullOrWhiteSpace($row.MemberOf)) {
        Write-Host "No groups listed for '$samAccountName', skipping." -ForegroundColor DarkGray
        continue
    }

    # Locate the existing user in the PilotUsers OU
    $adUser = Get-ADUser -Filter "SamAccountName -eq '$samAccountName'" -SearchBase $TargetUserOU -ErrorAction SilentlyContinue
    if (-not $adUser) {
        Write-Warning "User '$samAccountName' not found in '$TargetUserOU'. Skipping group assignments."
        continue
    }

    # Parse semicolon-separated group DNs (e.g., "CN=GroupA,OU=...;CN=GroupB,OU=...")
    $dnEntries = $row.MemberOf -split ";"
    foreach ($entry in $dnEntries) {
        $trimmed = $entry.Trim()
        if ([string]::IsNullOrWhiteSpace($trimmed)) { continue }

        if ($trimmed -match "(?i)^CN=([^,]+)") {
            $groupName = $matches[1].Trim()
            $targetGroup = Get-ADGroup -Filter "Name -eq '$groupName'" -SearchBase $TargetGroupOU -ErrorAction SilentlyContinue

            if (-not $targetGroup) {
                Write-Warning "Group '$groupName' not found under '$TargetGroupOU'."
                continue
            }

            # Check existing membership before adding to avoid errors and noisy logs
            $isMember = Get-ADGroupMember -Identity $targetGroup -ErrorAction SilentlyContinue |
                Where-Object { $_.DistinguishedName -eq $adUser.DistinguishedName }

            if (-not $isMember) {
                Write-Host "Adding '$samAccountName' to group '$groupName'..." -ForegroundColor Cyan
                Add-ADGroupMember -Identity $targetGroup -Members $adUser
            }
            else {
                Write-Host "'$samAccountName' is already a member of '$groupName'." -ForegroundColor DarkGray
            }
        }
        else {
            Write-Warning "Could not parse CN from MemberOf entry '$trimmed' for user '$samAccountName'."
        }
    }
}