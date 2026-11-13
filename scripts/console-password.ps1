# Shows or changes the Control Room's sign-in password. Run it from the repository root:
#
#     powershell -ExecutionPolicy Bypass -File scripts\console-password.ps1          (show it)
#     powershell -ExecutionPolicy Bypass -File scripts\console-password.ps1 -Set     (choose a new one)
#
# The password lives only on the Mumbai server, in /opt/arohha/.secrets/console.env. This script
# reaches the server through Google's Identity-Aware Proxy on its own port, so it works whether
# or not scripts\join-call.ps1 is running. A new password is typed here without being shown and
# is sent over the encrypted connection, never on a command line.
param([switch]$Set)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$key = Join-Path $root ".secrets\mumbai_ed25519"
$knownHosts = Join-Path $root ".secrets\known_hosts"
$port = 2223
$envFile = "/opt/arohha/.secrets/console.env"

icacls $key /inheritance:r | Out-Null
icacls $key /grant:r "$($env:USERNAME):(R,W)" | Out-Null

$newPassword = $null
if ($Set) {
    $first = Read-Host -AsSecureString "New password (12 or more characters: letters, digits and - _ . @ !)"
    $second = Read-Host -AsSecureString "Type it again"
    $plain = { param($secure) [Runtime.InteropServices.Marshal]::PtrToStringAuto(
            [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)) }
    $newPassword = & $plain $first
    if ($newPassword -cne (& $plain $second)) { throw "The two passwords are not the same. Nothing was changed." }
    if ($newPassword -notmatch '^[A-Za-z0-9_.@!-]{12,64}$') {
        throw "Use 12 to 64 characters from letters, digits and - _ . @ ! only. Nothing was changed."
    }
}

$iap = Start-Process -PassThru -WindowStyle Hidden -FilePath "gcloud.cmd" -ArgumentList @(
    "compute", "start-iap-tunnel", "instance-20261110-210257", "22",
    "--local-host-port=localhost:$port", "--zone", "asia-south1-c", "--project", "arohha2")
try {
    Write-Host "Connecting to the Mumbai server..."
    $open = $false
    foreach ($attempt in 1..30) {
        if ((Test-NetConnection -ComputerName localhost -Port $port -WarningAction SilentlyContinue).TcpTestSucceeded) {
            $open = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $open) { throw "The tunnel did not open. Run 'gcloud auth login' and try again." }

    $ssh = @("-p", "$port", "-i", $key, "-o", "UserKnownHostsFile=$knownHosts",
        "-o", "HostKeyAlias=8.234.78.146", "-o", "BatchMode=yes", "srikarvaka1_gmail_com@localhost")

    if ($Set) {
        # The server reads the password from the connection's input, replaces the line and
        # restarts only the console.
        $remote = "IFS= read -r pw; pw=`$(printf '%s' `"`$pw`" | tr -d '\r'); " +
            "sudo sed -i '/^CONSOLE_PASSWORD=/d' $envFile && " +
            "printf 'CONSOLE_PASSWORD=%s\n' `"`$pw`" | sudo tee -a $envFile >/dev/null && " +
            "cd /opt/arohha && sudo docker compose --env-file .secrets/stack.env --env-file .secrets/voice.env " +
            "-f infra/docker/docker-compose.mumbai.yml up -d --force-recreate console >/dev/null 2>&1 && echo changed"
        $result = $newPassword | & ssh @ssh $remote
        if ($result -ne "changed") { throw "The server did not confirm the change. The old password may still be in use." }
        Write-Host "The password is changed. The Control Room restarts in a few seconds; sign in with the new one."
    }
    else {
        $current = & ssh @ssh "sudo grep '^CONSOLE_PASSWORD=' $envFile | cut -d= -f2-"
        if (-not $current) { throw "No password is set on the server. Run this script with -Set." }
        Write-Host "The Control Room password is:"
        Write-Output $current
    }
}
finally {
    Stop-Process -Id $iap.Id -Force -ErrorAction SilentlyContinue
}
