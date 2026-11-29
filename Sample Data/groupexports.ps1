<#
.SYNOPSIS
    Reads AD groups from a specified LDAP starting point and exports two CSV files:
    one for group metadata and one for group members (users and nested groups).
.DESCRIPTION
    Requires the ActiveDirectory PowerShell module. Queries groups at or below
    the specified -GroupsBaseDN search base.
#>

[CmdletBinding()]
param (
    # Starting point in LDAP/AD to search for groups (e.g., "OU=Groups,DC=corp,DC=example,DC=com")
    [Parameter(Mandatory = $true)]
    [string]$GroupsBaseDN,

    # Optional: LDAP starting point for reference/filtering if desired
    [Parameter(Mandatory = $false)]
    [string]$LdapBaseDN = (Get-ADDomain).DistinguishedName,

    # Output path for the groups CSV file
    [Parameter(Mandatory = $false)]
    [string]$GroupsCsvPath = ".\groups.csv",

    # Output path for the group members CSV file
    [Parameter(Mandatory = $false)]
    [string]$MembersCsvPath = ".\group-members.csv"
)

Import-Module ActiveDirectory -ErrorAction Stop

# Verify the starting OU/container exists
if (-not (Get-ADObject -Identity $GroupsBaseDN -ErrorAction SilentlyContinue)) {
    throw "Groups starting point not found: '$GroupsBaseDN'"
}

# Retrieve all groups under the specified starting point
$Groups = Get-ADGroup -SearchBase $GroupsBaseDN -SearchScope Subtree -Filter * -Properties Description, GroupCategory, GroupScope, Member |
    Sort-Object Name

$GroupRows = [System.Collections.Generic.List[object]]::new()
$MemberRows = [System.Collections.Generic.List[object]]::new()

foreach ($grp in $Groups) {
    $directMembers = @(Get-ADGroupMember -Identity $grp -ErrorAction SilentlyContinue)

    $GroupRows.Add([PSCustomObject]@{
        GroupName             = $grp.Name
        SamAccountName        = $grp.SamAccountName
        GroupScope            = $grp.GroupScope
        GroupCategory         = $grp.GroupCategory
        Description           = $grp.Description
        DirectMemberCount     = $directMembers.Count
        DistinguishedName     = $grp.DistinguishedName
        SearchBase            = $GroupsBaseDN
    })

    if ($directMembers.Count -gt 0) {
        foreach ($m in ($directMembers | Sort-Object Name)) {
            $MemberRows.Add([PSCustomObject]@{
                GroupName             = $grp.Name
                GroupSamAccountName    = $grp.SamAccountName
                MemberName            = $m.Name
                MemberSamAccountName  = $m.SamAccountName
                MemberObjectClass     = $m.objectClass
                MemberDistinguishedName = $m.DistinguishedName
            })
        }
    }
    else {
        # Optional: record a row even when a group has no direct members
        $MemberRows.Add([PSCustomObject]@{
            GroupName             = $grp.Name
            GroupSamAccountName    = $grp.SamAccountName
            MemberName            = ""
            MemberSamAccountName  = ""
            MemberObjectClass     = ""
            MemberDistinguishedName = ""
        })
    }
}

# Ensure output directories exist
foreach ($path in @($GroupsCsvPath, $MembersCsvPath)) {
    $parentDir = Split-Path -Path $path -Parent
    if ($parentDir -and -not (Test-Path -Path $parentDir)) {
        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
    }
}

$GroupRows  | Export-Csv -Path $GroupsCsvPath  -NoTypeInformation -Encoding UTF8
$MemberRows | Export-Csv -Path $MembersCsvPath -NoTypeInformation -Encoding UTF8

Write-Host "Exported $($GroupRows.Count) groups to '$GroupsCsvPath'" -ForegroundColor Green
Write-Host "Exported $($MemberRows.Count) membership rows to '$MembersCsvPath'" -ForegroundColor Green