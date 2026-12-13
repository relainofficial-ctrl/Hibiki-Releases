# PowerShell 7 on Windows. No plaintext private key file or console output.
param([Parameter(Mandatory)][string]$Vault,[string]$Bundle,[string]$SigningPython,[switch]$Initialize)
$ErrorActionPreference='Stop'
if (!$IsWindows) {throw 'Windows required'}
$exe='C:\Program Files\Git\ucrt64\bin\openssl.exe'
$vaultPath=[IO.Path]::GetFullPath($Vault,$PWD.Path)
$repo=[IO.Path]::GetFullPath((Split-Path $PSScriptRoot -Parent))
if ($vaultPath.StartsWith($repo,[StringComparison]::OrdinalIgnoreCase)) {throw 'Use a separate vault outside the project'}
$keyPath=Join-Path $vaultPath 'ed25519.dpapi'
$pubPath=Join-Path $vaultPath 'release.pub'
function Invoke-ReleaseCrypto([string[]]$Arguments,[byte[]]$KeyBytes,[string]$Program=$exe) {
    $start=[Diagnostics.ProcessStartInfo]::new($Program)
    $start.UseShellExecute=$false
    $start.CreateNoWindow=$true
    $start.RedirectStandardOutput=$true
    $start.RedirectStandardInput=$true
    $start.RedirectStandardError=$true
    foreach($arg in $Arguments){$start.ArgumentList.Add($arg)}
    $process=[Diagnostics.Process]::Start($start)
    $stream=[IO.MemoryStream]::new()
    try {
        if ($KeyBytes) {$process.StandardInput.BaseStream.Write($KeyBytes,0,$KeyBytes.Length)}
        $process.StandardInput.Close()
        $process.StandardOutput.BaseStream.CopyTo($stream)
        $process.WaitForExit()
        if ($process.ExitCode) {throw 'Signing or verification failed'}
        return ,$stream.ToArray()
    } finally {
        [Array]::Clear($stream.GetBuffer(),0,[int]$stream.Length)
        $stream.Dispose()
        $process.Dispose()
    }
}
$scope=[Security.Cryptography.DataProtectionScope]::CurrentUser
try {
    if ($Initialize) {
        if (Test-Path -LiteralPath $vaultPath) {throw 'Vault already exists'}
        $null=New-Item -ItemType Directory -Path $vaultPath
        $acl=Get-Acl -LiteralPath $vaultPath
        $acl.SetAccessRuleProtection($true,$false)
        $acl.SetAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.WindowsIdentity]::GetCurrent().User,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
        Set-Acl -LiteralPath $vaultPath -AclObject $acl
        $secret=Invoke-ReleaseCrypto -Arguments @('genpkey','-algorithm','ED25519')
        [IO.File]::WriteAllBytes($keyPath,[Security.Cryptography.ProtectedData]::Protect($secret,$null,$scope))
        [IO.File]::WriteAllBytes($pubPath,(Invoke-ReleaseCrypto -Arguments @('pkey','-pubout') -KeyBytes $secret))
    } else {
        if (!$Bundle) {throw 'Bundle required'}
        $dir=(Resolve-Path -LiteralPath $Bundle).Path
        $manifest=Join-Path $dir 'manifest.json'
        $meta=Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
        if ($meta.archive -ne 'discord-bot.zip' -or $meta.sha256 -ne (Get-FileHash -LiteralPath (Join-Path $dir 'discord-bot.zip')).Hash) {throw 'Archive mismatch'}
        $secret=[Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($keyPath),$null,$scope)
        if (!$SigningPython) {throw 'Supply a trusted Python with cryptography'}
        $script='import sys,pathlib;from cryptography.hazmat.primitives.serialization import load_pem_private_key;sys.stdout.buffer.write(load_pem_private_key(sys.stdin.buffer.read(),None).sign(pathlib.Path(sys.argv[1]).read_bytes()))'
        $sig=Invoke-ReleaseCrypto -Program (Resolve-Path -LiteralPath $SigningPython).Path -Arguments @('-I','-c',$script,$manifest) -KeyBytes $secret
        if ($sig.Length -ne 64) {throw 'Signature size'}
        $signature=Join-Path $dir 'manifest.sig'
        [IO.File]::WriteAllBytes($signature,$sig)
        $null=Invoke-ReleaseCrypto -Arguments @('pkeyutl','-verify','-pubin','-rawin','-inkey',$pubPath,'-in',$manifest,'-sigfile',$signature)
        Copy-Item -LiteralPath $pubPath -Destination (Join-Path $dir 'release.pub')
    }
    (Get-FileHash -LiteralPath $pubPath).Hash
} finally {
    if ($secret) {[Array]::Clear($secret,0,$secret.Length)}
}
