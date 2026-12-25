# Bumps every version declaration to the given x.y.z version.
# Files: src/config.py (APP_VERSION), software_updater.spec
# (FileVersion/ProductVersion), pyproject.toml ([project] version),
# uv.lock (root package version), CHANGELOG.md ([Unreleased] rename,
# or a new section inserted after the title).
param(
    [Parameter(Mandatory)][string]$Version
)
$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version '$Version' must look like 2.1.0" }

function Update-File([string]$Path, [scriptblock]$Edit) {
    $before = Get-Content $Path -Raw
    $after = & $Edit $before
    if ($after -ne $before) {
        Set-Content $Path $after -NoNewline
        Write-Host "updated $Path"
    } else {
        Write-Host "unchanged $Path"
    }
}

Update-File src/config.py {
    param($t) $t -replace '(?m)^APP_VERSION = "[^"]+"', "APP_VERSION = `"$Version`""
}
Update-File software_updater.spec {
    param($t)
    $t = $t -replace '(StringStruct\("FileVersion",\s*")[^"]+(")', "`${1}$Version`${2}"
    $t = $t -replace '(StringStruct\("ProductVersion",\s*")[^"]+(")', "`${1}$Version`${2}"
    $t
}
Update-File pyproject.toml {
    param($t) $t -replace '(?m)^version = "[^"]+"', "version = `"$Version`""
}
Update-File uv.lock {
    param($t) $t -replace '(?s)(name = "software-updater"\r?\nversion = ")[^"]+(")', "`${1}$Version`${2}"
}
Update-File CHANGELOG.md {
    param($t)
    if ($t -match '(?m)^## \[Unreleased\]') {
        $t -replace '(?m)^## \[Unreleased\]', "## [$Version]"
    } elseif ($t -notmatch "(?m)^## \[$([regex]::Escape($Version))\]") {
        $t -replace '(?m)^(# Changelog\r?\n)', "`$1`n## [$Version]`n- Maintenance release (see commit history since the previous tag).`n"
    } else {
        $t
    }
}
Write-Host "Version bumped to $Version"
