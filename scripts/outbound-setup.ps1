# Gives the Mumbai server what it needs to place calls through Plivo. Run it from the repository
# root, once:
#
#     powershell -ExecutionPolicy Bypass -File scripts\outbound-setup.ps1
#
# It asks for two things only you have:
#   1. The password of the Plivo outbound trunk's credential (username "outbound1", in the Plivo
#      console under Zentrunk, Credentials). It is typed without being shown and travels on the
#      encrypted connection's input, never on a command line.
#   2. A short reference for the clearance your outbound AI calls are placed under, for example
#      "TRAI clearance, email of 2026-11-10". It is stored on the Arohha business and written on
#      every outbound call, because the database refuses an outbound call without one.
# Then the voice worker restarts and "Call my phone" in the Control Room starts working.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$key = Join-Path $root ".secrets\mumbai_ed25519"
$knownHosts = Join-Path $root ".secrets\known_hosts"
$port = 2223
$trunkAddress = "25301179805297480.zt.plivo.com"
$trunkUser = "outbound1"

icacls $key /inheritance:r | Out-Null
icacls $key /grant:r "$($env:USERNAME):(R,W)" | Out-Null

$secure = Read-Host -AsSecureString "Password of the Plivo outbound credential '$trunkUser'"
$password = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
if ($password -notmatch '^[\x21-\x7E]{6,128}$') { throw "That does not look like the password. Nothing was changed." }
$reference = Read-Host "Reference for your outbound clearance (letters, digits, spaces and . , / : - only)"
if ($reference -notmatch '^[A-Za-z0-9 .,/:\-]{5,120}$') { throw "Use 5 to 120 plain characters. Nothing was changed." }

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
    # The server reads two lines: the password, then the reference.
    $remote = "IFS= read -r pw; IFS= read -r ref; pw=`$(printf '%s' `"`$pw`" | tr -d '\r'); ref=`$(printf '%s' `"`$ref`" | tr -d '\r'); " +
        "f=/opt/arohha/.secrets/voice.env; cd /opt/arohha && " +
        "sudo sed -i '/^PLIVO_OUTBOUND_/d' `$f && " +
        "printf 'PLIVO_OUTBOUND_ADDRESS=%s\nPLIVO_OUTBOUND_USERNAME=%s\nPLIVO_OUTBOUND_PASSWORD=%s\n' '$trunkAddress' '$trunkUser' `"`$pw`" | sudo tee -a `$f >/dev/null && " +
        "sudo docker compose --env-file .secrets/stack.env --env-file .secrets/voice.env -f infra/docker/docker-compose.mumbai.yml exec -T postgres " +
        "psql -v ON_ERROR_STOP=1 -U postgres -d arohha -qc `"UPDATE tenants SET a2p_declaration_ref = '`$ref' WHERE slug = 'arohha'`" && " +
        "sudo docker compose --env-file .secrets/stack.env --env-file .secrets/voice.env -f infra/docker/docker-compose.mumbai.yml up -d --force-recreate voice-worker >/dev/null 2>&1 && echo done"
    $result = "$password`n$reference" | & ssh @ssh $remote
    if (($result | Select-Object -Last 1) -ne "done") { throw "The server did not confirm. Check with the assistant before trying again." }
    Write-Host "Outbound calling is set up. Open Live call in the Control Room and press 'Call my phone'."
}
finally {
    Stop-Process -Id $iap.Id -Force -ErrorAction SilentlyContinue
}
