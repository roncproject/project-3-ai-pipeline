<#
.SYNOPSIS
  Project 3 AI pipeline - local control script for Windows 11 (Docker Desktop).

.DESCRIPTION
  Usage:  .\p3.cmd <command>        (p3.cmd bypasses the PowerShell execution policy)
     or:  powershell -ExecutionPolicy Bypass -File .\p3.ps1 <command>

  Commands
    up        Build + start the REAL stack (downloads ~260 MB of models on first run)
              The first run also creates a random local admin token (X_ADMIN_TOKEN) in .env
    mock      Build + start the MOCK stack (no model download, starts in seconds)
    debug     Like 'up' but also publishes the engines on localhost:18080 / 18000
    status    Show containers, health and memory usage vs. limits
    wait      Wait until both engines report ready (max 15 min)
    test      Run the end-to-end smoke test against http://localhost:8088 (API + React UI + security)
              Remote:  .\p3.cmd test -BaseUrl https://ai.example.com [-Key <token>] [-OriginHost <EB host/IP>]
              (key also read from $env:P3_API_KEY; -OriginHost checks that the origin cannot be
              reached directly, bypassing Cloudflare)
    unittest  Run the Python + React unit tests inside throw-away containers
    logs      Follow the logs of all Project 3 containers
    open      Open the React dashboard in your browser (token copied to the clipboard)
    token     Show the local X-API-Key (X_ADMIN_TOKEN) and copy it to the clipboard
    down      Stop and remove the containers (model cache is kept)
    reset     Stop everything AND delete the cached models (volumes)
    bundle    Create dist\multideplo-eb-bundle.zip for Elastic Beanstalk
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("up", "mock", "debug", "status", "wait", "test", "unittest", "logs", "open", "token", "down", "reset", "bundle", "help")]
    [string]$Command = "help",
    # Target of 'test' / 'wait' / 'status' (default: the local stack)
    [string]$BaseUrl = "http://localhost:8088",
    # X-API-Key to use; default: $env:P3_API_KEY, $env:X_ADMIN_TOKEN, then X_ADMIN_TOKEN in .env
    [string]$Key = "",
    # Remote only: EB environment host name or public IP, to prove direct origin access is blocked
    [string]$OriginHost = ""
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$BaseUrl  = $BaseUrl.TrimEnd("/")
$IsRemote = $BaseUrl -notmatch '^https?://(localhost|127\.0\.0\.1)(:\d+)?$'
$Services = @("llama-engine", "laya-engine", "ai-consumer-app")
$Files    = @("-f", "docker-compose.yml", "-f", "docker-compose.local.yml")

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "  [OK]   $msg" -ForegroundColor Green }
function Write-Bad($msg)  { Write-Host "  [FAIL] $msg" -ForegroundColor Red }

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker is not installed. Install Docker Desktop for Windows (WSL 2 backend): https://www.docker.com/products/docker-desktop/"
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running. Start it and wait until it says 'Engine running'." }
    $v = (docker compose version --short) 2>$null
    if (-not $v) { throw "'docker compose' (v2) not found. Update Docker Desktop." }
    $parts = ($v -replace '^v', '').Split('.')
    if ([int]$parts[0] -lt 2 -or ([int]$parts[0] -eq 2 -and [int]$parts[1] -lt 24)) {
        Write-Warning "Docker Compose $v detected; 2.24+ is recommended (needed for mock mode). Update Docker Desktop."
    }
}

function Invoke-Compose([string[]]$extra) {
    $all = $Files + $extra
    & docker compose @all
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($extra -join ' ') failed (exit $LASTEXITCODE)" }
}

# ---- local admin token (X_ADMIN_TOKEN) -----------------------------------------
# Production gets X_ADMIN_TOKEN from the EB Environment properties. Locally we keep it
# in .env (git-ignored, never part of the EB bundle) so the laptop runs with the same
# "API key required" security as production.
function Get-LocalToken {
    if ($Key) { return $Key }
    if ($env:P3_API_KEY) { return $env:P3_API_KEY }
    if ($env:X_ADMIN_TOKEN) { return $env:X_ADMIN_TOKEN }
    if (Test-Path ".env") {
        foreach ($line in Get-Content ".env") {
            if ($line -match '^\s*X_ADMIN_TOKEN\s*=\s*(.+?)\s*$') { return $Matches[1].Trim('"', "'") }
        }
    }
    return ""
}

function Initialize-LocalToken {
    if (Get-LocalToken) { return }
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = "local-" + (($bytes | ForEach-Object { $_.ToString("x2") }) -join "")
    $prefix = ""
    if ((Test-Path ".env") -and ((Get-Content ".env" -Raw) -notmatch "(\r?\n)$")) { $prefix = "`r`n" }
    # ASCII (no BOM): docker compose cannot parse a .env that starts with a UTF-8 BOM
    Add-Content -Path ".env" -Value "$prefix# Local admin token for the Project 3 dashboard (git-ignored)`r`nX_ADMIN_TOKEN=$token" -Encoding ASCII
    Write-Ok "Created a local admin token in .env  ->  show it any time with: .\p3.cmd token"
}

# Headers for every request: the X-API-Key plus, when set, Cloudflare Access service-token
# headers ($env:CF_ACCESS_CLIENT_ID / $env:CF_ACCESS_CLIENT_SECRET) for a protected hostname.
function Get-RequestHeaders([switch]$NoKey) {
    $h = @{}
    $token = Get-LocalToken
    if ($token -and -not $NoKey) { $h["X-API-Key"] = $token }
    if ($env:CF_ACCESS_CLIENT_ID -and $env:CF_ACCESS_CLIENT_SECRET) {
        $h["CF-Access-Client-Id"] = $env:CF_ACCESS_CLIENT_ID
        $h["CF-Access-Client-Secret"] = $env:CF_ACCESS_CLIENT_SECRET
    }
    return $h
}

function Show-Token {
    $t = Get-LocalToken
    if (-not $t) { Write-Bad "No token yet. Run .\p3.cmd up (or mock) first."; return }
    Write-Host "X-API-Key (X_ADMIN_TOKEN): $t"
    try { Set-Clipboard -Value $t; Write-Ok "Copied to the clipboard - paste it into 'CACHED IDENTITY KEY' on the dashboard." } catch { }
}

function Invoke-Api([string]$Method, [string]$Path, $Body = $null, [int]$TimeoutSec = 300, [switch]$NoKey) {
    $params = @{ Method = $Method; Uri = "$BaseUrl$Path"; TimeoutSec = $TimeoutSec; UseBasicParsing = $true }
    $params.Headers = Get-RequestHeaders -NoKey:$NoKey
    if ($null -ne $Body) {
        $params.ContentType = "application/json; charset=utf-8"
        $params.Body = [System.Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 5))
    }
    Invoke-RestMethod @params
}

function Wait-Ready([int]$TimeoutMin = 15) {
    Write-Step "Waiting for engines (first run downloads the models, this can take several minutes)..."
    $deadline = (Get-Date).AddMinutes($TimeoutMin)
    while ((Get-Date) -lt $deadline) {
        try {
            $s = Invoke-Api GET "/api/status" -TimeoutSec 10
            $line = ($s.engines.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value.status)" }) -join "  "
            Write-Host ("  {0:HH:mm:ss}  {1}" -f (Get-Date), $line)
            if ($s.ready) { Write-Ok "All engines ready."; return $true }
        } catch {
            $m = $_.Exception.Message
            if ($m -match "401") { Write-Bad "The app rejected the local token (401). Run: .\p3.cmd up  (recreates the container with the token from .env)"; return $false }
            if ($m -match "503") { Write-Bad "The app has no API key configured (503). Check X_ADMIN_TOKEN in .env, then: .\p3.cmd up"; return $false }
            Write-Host ("  {0:HH:mm:ss}  consumer app not reachable yet..." -f (Get-Date))
        }
        Start-Sleep -Seconds 10
    }
    Write-Bad "Engines not ready after $TimeoutMin minutes. Check: .\p3.cmd logs"
    return $false
}

function Show-Status {
    Write-Step "Containers"
    docker ps -a --filter "name=llama-engine" --filter "name=laya-engine" --filter "name=ai-consumer-app" `
        --format "table {{.Names}}`t{{.Status}}`t{{.Ports}}"
    Write-Step "Memory / CPU (limits: llama 400M, laya 550M, consumer 150M)"
    docker stats --no-stream --format "table {{.Name}}`t{{.MemUsage}}`t{{.MemPerc}}`t{{.CPUPerc}}" @Services 2>$null
    Write-Step "Pipeline status ($BaseUrl/api/status)"
    try { Invoke-Api GET "/api/status" -TimeoutSec 10 | ConvertTo-Json -Depth 6 } catch { Write-Bad $_.Exception.Message }
}

function Invoke-SmokeTest {
    $script:failed = 0
    function Check($name, [scriptblock]$block) {
        try { $msg = & $block; Write-Ok "$name $msg" }
        catch { Write-Bad "$name -> $($_.Exception.Message)"; $script:failed++ }
    }
    Write-Step ("End-to-end smoke test against $BaseUrl" + $(if ($IsRemote) { "  (remote mode)" } else { "" }))
    if (-not (Get-LocalToken)) { Write-Bad "No API key. Pass -Key <token> or set `$env:P3_API_KEY."; exit 1 }
    if ($IsRemote) {
        Check "via Cloudflare   " {
            $r = Invoke-WebRequest -Uri "$BaseUrl/health" -UseBasicParsing -TimeoutSec 30 -Headers (Get-RequestHeaders)
            $ray = "$($r.Headers['CF-RAY'])"
            if (-not $ray) { throw "no CF-RAY header: the request did not pass through Cloudflare (DNS record not proxied?)" }
            "-> CF-RAY $ray"
        }
    }
    Check "liveness /health" { $r = Invoke-Api GET "/health"; if ($r.status -ne "ok") { throw "unexpected: $r" } }
    Check "engines ready    " {
        $s = Invoke-Api GET "/api/status"
        if (-not $s.ready) { throw "not ready: $($s.engines | ConvertTo-Json -Compress)" }
    }
    Check "auth enforced    " {
        # Locally the app must answer 401. Through Cloudflare a WAF block (403) or a challenge
        # (503, "I'm Under Attack") in front of the app is also a correct rejection.
        $ok = if ($IsRemote) { "401|403|503|Unauthorized|Forbidden|Service Unavailable" } else { "401|Unauthorized" }
        $seen = @()
        try { Invoke-Api GET "/api/status" -NoKey | Out-Null; throw "ACCEPTED without X-API-Key" }
        catch { if ($_.Exception.Message -notmatch $ok) { throw }; $seen += ($_.Exception.Message -replace '.*?(\d{3}).*', '$1') }
        try { $h = Get-RequestHeaders; $h["X-API-Key"] = "wrong-key"
              $params = @{ Uri = "$BaseUrl/api/status"; Headers = $h; UseBasicParsing = $true }
              Invoke-RestMethod @params | Out-Null; throw "ACCEPTED with a wrong key" }
        catch { if ($_.Exception.Message -notmatch $ok) { throw }; $seen += ($_.Exception.Message -replace '.*?(\d{3}).*', '$1') }
        "-> rejected ($($seen -join ', '))"
    }
    Check "react dashboard  " {
        # The key header is harmless for "/" and lets a Cloudflare skip rule let this script through
        $r = Invoke-WebRequest -Uri "$BaseUrl/" -UseBasicParsing -TimeoutSec 30 -Headers (Get-RequestHeaders)
        if ($r.Content -notmatch '<div id="root">') { throw "index.html without React root (UI not built?)" }
        $csp = "$($r.Headers['Content-Security-Policy'])"
        if ($csp -notmatch "frame-ancestors 'none'") { throw "missing Content-Security-Policy header" }
        if ($r.Content -notmatch 'src="(/assets/[^"]+\.js)"') { throw "no JS bundle referenced" }
        $js = Invoke-WebRequest -Uri "$BaseUrl$($Matches[1])" -UseBasicParsing -TimeoutSec 30 -Headers (Get-RequestHeaders)
        "-> bundle $($Matches[1]) ($([math]::Round($js.RawContentLength / 1KB)) KB)"
    }
    Check "classify         " {
        $r = Invoke-Api POST "/api/classify" @{ text = "My invoice is wrong and I was charged twice!"; labels = @("billing", "shipping", "technical issue") }
        if (-not $r.label) { throw "no label" }
        "-> $($r.label) ($([math]::Round($r.confidence * 100, 1))%, $($r.latency_ms) ms)"
    }
    Check "generate         " {
        $r = Invoke-Api POST "/api/generate" @{ prompt = "Say hello in one short sentence."; max_tokens = 40 }
        if (-not $r.text) { throw "empty generation" }
        "-> '$($r.text.Substring(0, [math]::Min(70, $r.text.Length)))'"
    }
    Check "full pipeline    " {
        $r = Invoke-Api POST "/api/process" @{ text = "Where can I see the Night Watch in Amsterdam?"; labels = @("monument", "sight", "art", "complaint"); generate = $true }
        if ($r.status -ne "ok") { throw "status=$($r.status) errors=$($r.errors -join '; ')" }
        if ($null -eq $r.response -or $null -eq $r.confidence) { throw "UI fields (response/confidence) missing" }
        "-> route=$($r.route) ($([math]::Round($r.confidence * 100, 1))%), $($r.timings_ms.total) ms"
    }
    Check "async job        " {
        $j = Invoke-Api POST "/api/jobs" @{ text = "Please add a dark mode to the app." }
        for ($i = 0; $i -lt 90; $i++) {   # 2 s interval keeps us far below the 60/min rate limit
            $s = Invoke-Api GET $j.poll
            if ($s.status -eq "done" -and $s.result.status -ne "ok") { throw "job finished with status=$($s.result.status): $($s.result.errors -join '; ')" }
            if ($s.status -eq "done") { return "-> $($j.id.Substring(0,8)) done, route=$($s.result.route)" }
            if ($s.status -eq "failed") { throw "job failed: $($s.error) $($s.result.errors -join '; ')" }
            Start-Sleep -Seconds 2
        }
        throw "timeout"
    }
    Check "input validation " {
        try { Invoke-Api POST "/api/process" @{ text = "" } | Out-Null; throw "expected HTTP 422" }
        catch { if ($_.Exception.Message -notmatch "422|Unprocessable") { throw } }
    }
    if ($IsRemote) {
        if ($OriginHost) {
            Check "origin locked    " {
                foreach ($port in 80, 443, 8088, 8080, 8000) {
                    $c = New-Object System.Net.Sockets.TcpClient
                    try {
                        $ok = $c.ConnectAsync($OriginHost, $port).Wait(3000)
                        if ($ok -and $c.Connected) { throw "port $port on $OriginHost is reachable directly (bypasses Cloudflare)" }
                    } catch [System.AggregateException] { } finally { $c.Close() }
                }
                "-> $OriginHost refuses direct connections"
            }
        } else { Write-Host "  [SKIP] origin locked      (pass -OriginHost <EB host or IP> to check)" -ForegroundColor DarkGray }
    } else {
    Check "engines private  " {
        foreach ($port in 8080, 8000) {
            $c = New-Object System.Net.Sockets.TcpClient
            try {
                $ok = $c.ConnectAsync("127.0.0.1", $port).Wait(1000)
                if ($ok -and $c.Connected) { throw "port $port is reachable from the host (should be private)" }
            } catch [System.AggregateException] { } finally { $c.Close() }
        }
    }
    }
    if ($script:failed -eq 0) { Write-Host "`nALL CHECKS PASSED" -ForegroundColor Green; exit 0 }
    Write-Host "`n$($script:failed) CHECK(S) FAILED" -ForegroundColor Red; exit 1
}

function Invoke-UnitTests {
    $root = (Get-Location).Path
    Write-Step "consumer-app unit tests"
    docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "${root}\project3-ai-pipeline\consumer-app:/src" -w /src python:3.12-slim `
        sh -c "pip install -q -r requirements.txt pytest && python -m pytest -q -p no:cacheprovider"
    $a = $LASTEXITCODE
    Write-Step "laya-engine unit tests"
    docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "${root}\project3-ai-pipeline\laya-engine:/src" -w /src python:3.12-slim `
        sh -c "pip install -q -r requirements.txt pytest onnx && python -m pytest -q -p no:cacheprovider"
    $b = $LASTEXITCODE
    Write-Step "React dashboard unit tests (copied inside the container, node_modules never touch your disk)"
    docker run --rm -v "${root}\project3-ai-pipeline\consumer-app\frontend:/src:ro" node:22-alpine `
        sh -c "mkdir /w && cd /src && cp -r package.json package-lock.json index.html vite.config.js src /w/ && cd /w && npm ci --no-audit --no-fund --loglevel=error && npm test"
    $c = $LASTEXITCODE
    if ($a -ne 0 -or $b -ne 0 -or $c -ne 0) { throw "unit tests failed" }
    Write-Ok "All unit tests passed."
}

function New-Bundle {
    New-Item -ItemType Directory -Force -Path dist | Out-Null
    $out = "dist\multideplo-eb-bundle.zip"
    if (Test-Path $out) { Remove-Item $out }
    $items = @("docker-compose.yml", "project3-ai-pipeline")
    if (Test-Path "ruhrohgue-deployment") { $items += "ruhrohgue-deployment" }
    if (Test-Path ".ebextensions") { $items += ".ebextensions" }
    if (Test-Path ".platform") { $items += ".platform" }
    # tar.exe ships with Windows 10/11 and writes forward-slash zip paths
    # (Compress-Archive in PS 5.1 writes backslashes, which breaks on Linux/EB).
    tar.exe -a -c -f $out --exclude "tests" --exclude "__pycache__" --exclude "node_modules" --exclude "*/static/ui" --exclude ".env" --exclude "*.gguf" --exclude "*.onnx" --exclude "models" @items
    if ($LASTEXITCODE -ne 0) { throw "tar failed" }
    Write-Ok "Created $out  ->  upload it in the EB console ('Upload and deploy') or with 'eb deploy'."
    Write-Host "  Remember: set X_ADMIN_TOKEN as an EB Environment property (the bundle contains no .env)."
}

switch ($Command) {
    "up"       { Assert-Docker; Initialize-LocalToken; Write-Step "Starting REAL stack"; Invoke-Compose @("up", "-d", "--build") ; [void](Wait-Ready); Write-Host "`nDashboard: $BaseUrl   (key: .\p3.cmd token, then: .\p3.cmd test)" }
    "debug"    { Assert-Docker; Initialize-LocalToken; $Files += @("-f", "docker-compose.debug.yml"); Invoke-Compose @("up", "-d", "--build"); [void](Wait-Ready); Write-Host "Engines: http://localhost:18080 (llama)  http://localhost:18000/docs (laya)" }
    "mock"     { Assert-Docker; Initialize-LocalToken; $Files += @("-f", "docker-compose.mock.yml"); Write-Step "Starting MOCK stack (no models)"; Invoke-Compose @("up", "-d", "--build"); [void](Wait-Ready 3); Write-Host "`nDashboard: $BaseUrl   (key: .\p3.cmd token)" }
    "status"   { Assert-Docker; Show-Status }
    "wait"     { if (-not (Wait-Ready)) { exit 1 } }
    "test"     { Invoke-SmokeTest }
    "unittest" { Assert-Docker; Invoke-UnitTests }
    "logs"     { Assert-Docker; & docker compose @Files logs -f --tail 100 @Services }
    "open"     { Show-Token; Start-Process $BaseUrl }
    "token"    { Show-Token }
    "down"     { Assert-Docker; Invoke-Compose @("down", "--remove-orphans") }
    "reset"    { Assert-Docker; Invoke-Compose @("down", "--remove-orphans", "--volumes"); Write-Ok "Containers and cached models removed." }
    "bundle"   { New-Bundle }
    default    { Get-Help $PSCommandPath -Detailed | Out-String | Write-Host }
}
