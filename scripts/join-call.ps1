# Opens the Control Room on the Mumbai server. Run it from the repository root:
#
#     powershell -ExecutionPolicy Bypass -File scripts\join-call.ps1
#
# It opens a tunnel to the server through Google's Identity-Aware Proxy (so it works from any
# network), forwards the ports the Control Room and a test call need to this laptop, and opens
# the page. To see the sign-in password, or to choose your own, run from this laptop:
#     powershell -ExecutionPolicy Bypass -File scripts\console-password.ps1
#     powershell -ExecutionPolicy Bypass -File scripts\console-password.ps1 -Set
# Leave the window open while you work. Press Ctrl+C in it to close the tunnel afterwards.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$key = Join-Path $root ".secrets\mumbai_ed25519"
$knownHosts = Join-Path $root ".secrets\known_hosts"

# Windows SSH refuses a private key that other accounts can read, so the file is limited to you.
icacls $key /inheritance:r | Out-Null
icacls $key /grant:r "$($env:USERNAME):(R,W)" | Out-Null

$iap = Start-Process -PassThru -WindowStyle Hidden -FilePath "gcloud.cmd" -ArgumentList @(
    "compute", "start-iap-tunnel", "instance-20261110-210257", "22",
    "--local-host-port=localhost:2222", "--zone", "asia-south1-c", "--project", "arohha2")
try {
    Write-Host "Opening the tunnel to the Mumbai server..."
    $open = $false
    foreach ($attempt in 1..30) {
        if ((Test-NetConnection -ComputerName localhost -Port 2222 -WarningAction SilentlyContinue).TcpTestSucceeded) {
            $open = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $open) { throw "The tunnel did not open. Run 'gcloud auth login' and try again." }

    Start-Job -ScriptBlock { Start-Sleep -Seconds 4; Start-Process "http://localhost:3001" } | Out-Null
    Write-Host "Control Room:    http://localhost:3001"
    Write-Host "Customer Portal: http://localhost:3000"
    Write-Host "Keep this window open while you work. Press Ctrl+C here when you are done."
    # 3001 is the Control Room, 3000 is the Customer Portal, 7880 is LiveKit's signalling, 7881 carries the audio.
    ssh -N -p 2222 -i $key -o "UserKnownHostsFile=$knownHosts" -o "HostKeyAlias=8.234.78.146" `
        -o "ExitOnForwardFailure=yes" -o "ServerAliveInterval=30" `
        -L 3000:127.0.0.1:3000 -L 3001:127.0.0.1:3001 -L 7880:127.0.0.1:7880 -L 7881:127.0.0.1:7881 `
        srikarvaka1_gmail_com@localhost
}
finally {
    Stop-Process -Id $iap.Id -Force -ErrorAction SilentlyContinue
}
