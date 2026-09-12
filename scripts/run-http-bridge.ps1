# Runs the MCP server over streamable-http and exposes it via a Cloudflare
# quick tunnel, for MCP clients that need a remote URL instead of local stdio
# (e.g. ChatGPT connectors). Prints the public /mcp URL to paste into ChatGPT.
#
# ponytail: quick tunnel = no Cloudflare account, no fixed URL, no auth on
# the endpoint. Fine for personal testing; anyone who gets the URL can hit
# your MFP account while this is running. Re-run this script whenever the
# URL needs refreshing (it changes every run) or add real auth for anything
# longer-lived.

$root = Split-Path -Parent $PSScriptRoot
$port = 55123

# The tunnel puts diary writes on the public internet, so the endpoint requires
# a bearer token. Set MFP_MCP_AUTH_TOKEN yourself to keep a stable one across
# restarts; otherwise a fresh token is generated per run.
if (-not $env:MFP_MCP_AUTH_TOKEN) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    $env:MFP_MCP_AUTH_TOKEN = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
    Write-Host "Generated a new auth token for this run."
}

$env:MFP_MCP_TRANSPORT = "streamable-http"
$env:MFP_MCP_PORT = "$port"

Write-Host "Starting MCP server on port $port..."
$server = Start-Process -PassThru -NoNewWindow `
    -FilePath "$root\venv\Scripts\python.exe" `
    -ArgumentList "-m", "mfp_mcp.server"

Start-Sleep -Seconds 2

Write-Host "Starting Cloudflare quick tunnel..."
$tunnelLog = Join-Path $env:TEMP "mfp-cloudflared.log"
$tunnel = Start-Process -PassThru -NoNewWindow `
    -FilePath "cloudflared" `
    -ArgumentList "tunnel", "--url", "http://localhost:$port" `
    -RedirectStandardError $tunnelLog

Write-Host "Waiting for tunnel URL..."
$url = $null
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $tunnelLog) {
        $match = Select-String -Path $tunnelLog -Pattern "https://.*trycloudflare\.com" | Select-Object -First 1
        if ($match) {
            $url = $match.Matches[0].Value
            break
        }
    }
}

if ($url) {
    Write-Host ""
    Write-Host "ChatGPT connector URL : $url/mcp"
    Write-Host "Auth (API key / Bearer): $($env:MFP_MCP_AUTH_TOKEN)"
    Write-Host ""
    Write-Host "Server PID: $($server.Id)  Tunnel PID: $($tunnel.Id)"
    Write-Host "Stop both with: Stop-Process -Id $($server.Id),$($tunnel.Id)"
} else {
    Write-Host "Tunnel URL not found in $tunnelLog - check the log."
}
