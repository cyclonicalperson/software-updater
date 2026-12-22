# Imports the signing certificate from $env:SU_SIGN_PFX_B64 and outputs its thumbprint
$ErrorActionPreference = 'Stop'

$pfx = Join-Path $env:RUNNER_TEMP 'sign.pfx'
try {
    [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($env:SU_SIGN_PFX_B64))
    $password = ConvertTo-SecureString $env:SU_SIGN_PFX_PASSWORD -AsPlainText -Force
    $cert = Import-PfxCertificate -FilePath $pfx -CertStoreLocation Cert:\CurrentUser\My -Password $password
} finally {
    Remove-Item $pfx -Force -ErrorAction SilentlyContinue
}
"thumbprint=$($cert.Thumbprint)" >> $env:GITHUB_OUTPUT
