# One-line install on Windows (PowerShell), also the update command:
#   irm https://docs.jbogaert.be/media/install.ps1 | iex
#
# Checks RAM and disk space, offers Docker Desktop (winget) when it is missing, puts
# compose.yaml in %USERPROFILE%\media, creates .env with random
# secrets once (an existing .env is never overwritten), then pulls and starts the platform and
# opens it in the browser. Running it again updates the platform; data stays in the Docker volume.
#
# Options (environment variables, set before running):
#   $env:PORT = "8080"            port on this machine (only used when .env is created)
#   $env:PLATFORM_DIR = "C:\..."  where compose.yaml and .env live
#   $env:PLATFORM_RAW = "<url>"   another source for compose.yaml (testing)
#   $env:VIRUSSCAN = "aan"        also run ClamAV for the plugin Virus scan (about 1 GB RAM extra);
#                                 kept in .env, "uit" turns it off again

function Install-Platform {
    $ErrorActionPreference = 'Stop'
    $repo = 'media'
    $org = 'jbogaert-labs'
    $docs = "https://docs.jbogaert.be/media/"
    $raw = if ($env:PLATFORM_RAW) { $env:PLATFORM_RAW } else { "https://raw.githubusercontent.com/$org/$repo/main" }
    $dir = if ($env:PLATFORM_DIR) { $env:PLATFORM_DIR } else { Join-Path $env:USERPROFILE $repo }

    # Minimum and recommended (the same values as in the README and docs/install.md). The platform
    # itself needs about 400 MB RAM and 2.5 GB disk at rest; Windows and Docker Desktop (WSL 2)
    # need the rest of the RAM.
    $minRamGB = 4; $recRamGB = 8
    $minDiskGB = 10; $recDiskGB = 20

    # RAM and disk space
    $ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    $drive = (Split-Path -Qualifier $env:USERPROFILE).TrimEnd(':')
    $diskGB = [math]::Floor((Get-PSDrive -Name $drive).Free / 1GB)
    Write-Host "== Machine: $ramGB GB RAM, $diskGB GB free on ${drive}:"
    if ($ramGB -lt $minRamGB) { Write-Host "Error: at least $minRamGB GB RAM needed (found $ramGB GB)." -ForegroundColor Red; return }
    if ($diskGB -lt $minDiskGB) { Write-Host "Error: at least $minDiskGB GB free disk space needed (found $diskGB GB)." -ForegroundColor Red; return }
    if ($ramGB -lt $recRamGB) { Write-Host "   Note: $recRamGB GB RAM is recommended." }
    if ($diskGB -lt $recDiskGB) { Write-Host "   Note: $recDiskGB GB free disk space plus room for your files is recommended." }

    # Docker Desktop
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host "== Docker Desktop is not installed."
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host "Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this command again." -ForegroundColor Yellow
            return
        }
        $answer = Read-Host "Install Docker Desktop now with winget? [y/N]"
        if ($answer -match '^(y|yes|j|ja)$') {
            winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
            Write-Host "Docker Desktop is installed. Start it (and restart Windows if it asks), then run this command again." -ForegroundColor Yellow
        } else {
            Write-Host "Docker Desktop is needed. Install it and run this command again." -ForegroundColor Yellow
        }
        return
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Error: Docker is installed but not running. Start Docker Desktop, wait until it says 'Engine running', and run this command again." -ForegroundColor Red
        return
    }
    docker compose version *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Error: Docker Compose v2 is missing ('docker compose version' must work). Update Docker Desktop." -ForegroundColor Red
        return
    }

    # compose.yaml and .env
    Write-Host "== Files in $dir"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$raw/deploy/compose.yaml" -OutFile (Join-Path $dir 'compose.yaml')
    } catch {
        Write-Host "Error: could not download compose.yaml from $raw." -ForegroundColor Red
        return
    }
    $envFile = Join-Path $dir '.env'
    if (Test-Path $envFile) {
        Write-Host "   .env exists: kept as it is (update)."
    } else {
        $bytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($bytes)
        $rng.Dispose()
        $secret = -join ($bytes | ForEach-Object { $_.ToString('x2') })
        $port = if ($env:PORT) { $env:PORT } else { '8080' }
        $lines = @(
            "# Created by install.ps1 on $((Get-Date).ToUniversalTime().ToString('yyyy-MM-dd')). Keep this file private; it is never overwritten.",
            "PORT=$port",
            "HTTPS_PORT=8443",
            "JWT_SECRET=$secret",
            "# DEFAULT_LOCALE=en"
        )
        [System.IO.File]::WriteAllLines($envFile, $lines)
        # Only the current user may read it
        icacls $envFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" *> $null
        Write-Host "   .env created with a random secret (readable only by you)."
    }

    # Virus scan: ClamAV is the compose profile virusscan (deploy/compose.yaml). VIRUSSCAN from the
    # environment wins and is kept in .env; VIRUSSCAN=aan in .env becomes COMPOSE_PROFILES=virusscan.
    $envLines = [System.Collections.Generic.List[string]]@(Get-Content $envFile)
    function Set-EnvKey([string]$key, [string]$value) {
        $i = $envLines.FindLastIndex({ param($l) $l -match "^$key=" })
        if ($i -ge 0) { $envLines[$i] = "$key=$value" } else { $envLines.Add("$key=$value") }
    }
    function Get-EnvKey([string]$key) {
        $line = $envLines | Where-Object { $_ -match "^$key=" } | Select-Object -Last 1
        if ($line) { return ($line -replace "^$key=", '') } else { return '' }
    }
    if ($env:VIRUSSCAN) {
        if ($env:VIRUSSCAN -match '^(aan|on|1|yes|ja|true)$') { Set-EnvKey 'VIRUSSCAN' 'aan' }
        elseif ($env:VIRUSSCAN -match '^(uit|off|0|no|nee|false)$') { Set-EnvKey 'VIRUSSCAN' 'uit' }
        else { Write-Host "Error: VIRUSSCAN must be aan or uit (now: $($env:VIRUSSCAN))." -ForegroundColor Red; return }
    }
    $virusscan = (Get-EnvKey 'VIRUSSCAN') -match '^(aan|on|1|yes|ja|true)$'
    $profiles = @((Get-EnvKey 'COMPOSE_PROFILES') -split ',' | Where-Object { $_ -and $_ -ne 'virusscan' })
    if ($virusscan) { $profiles += 'virusscan' }
    if ($profiles.Count -gt 0 -or ($envLines -match '^COMPOSE_PROFILES=')) { Set-EnvKey 'COMPOSE_PROFILES' ($profiles -join ',') }
    [System.IO.File]::WriteAllLines($envFile, $envLines)
    if ($virusscan) {
        Write-Host "   Virus scan: ClamAV is started as well (COMPOSE_PROFILES=virusscan in .env)."
    }

    # Start
    Write-Host "== Starting"
    Push-Location $dir
    try {
        docker compose pull
        if ($LASTEXITCODE -ne 0) { Write-Host "Error: docker compose pull failed." -ForegroundColor Red; return }
        docker compose up -d
        if ($LASTEXITCODE -ne 0) { Write-Host "Error: docker compose up failed." -ForegroundColor Red; return }
        # VIRUSSCAN=uit: stop a ClamAV container from before (naming it enables its profile once)
        if (-not $virusscan) { docker compose rm -s -f clamav *> $null }
    } finally {
        Pop-Location
    }

    $port = ((Get-Content $envFile | Where-Object { $_ -match '^PORT=' } | Select-Object -Last 1) -replace '^PORT=', '')
    $url = if ($port -and $port -ne '80') { "http://localhost:$port" } else { 'http://localhost' }
    # Wait (up to 2 minutes) until the platform answers
    for ($i = 0; $i -lt 60; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -Uri "$url/health" -TimeoutSec 2 | Out-Null; break } catch { Start-Sleep -Seconds 2 }
    }
    # The one-time setup code for the first admin account (none if an admin already exists)
    Push-Location $dir
    try { $code = (docker compose exec -T platform python -m app.cli setup-code 2>$null) } finally { Pop-Location }
    Write-Host ""
    Write-Host "Done. Open $url and create the admin account (keep an authenticator app at hand)." -ForegroundColor Green
    if ($LASTEXITCODE -eq 0 -and $code) { Write-Host "Setup code (needed once, for the admin account): $code" -ForegroundColor Yellow }
    if ($virusscan) { Write-Host "Virus scan: ClamAV first downloads its virus definitions (a few minutes); then turn on the plugin in Admin -> Plugins -> Virus scan." }
    Write-Host "Documentation: $docs"
    Write-Host "Update later with the same command."
    Start-Process $url
}

Install-Platform
