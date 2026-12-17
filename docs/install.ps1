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
#   $env:INSTALL_LANG = "nl"      Dutch output (default: Dutch when Windows is Dutch, else
#                                 English); also "en". Only ASCII in this file: iex reads it
#                                 without knowing the encoding.

function Install-Platform {
    $ErrorActionPreference = 'Stop'
    $repo = 'media'
    $org = 'jbogaert-labs'
    $docs = "https://docs.jbogaert.be/media/"
    $raw = if ($env:PLATFORM_RAW) { $env:PLATFORM_RAW } else { "https://raw.githubusercontent.com/$org/$repo/main" }
    $dir = if ($env:PLATFORM_DIR) { $env:PLATFORM_DIR } else { Join-Path $env:USERPROFILE $repo }
    # Language of the messages: INSTALL_LANG, else the language of Windows
    $lang = if ($env:INSTALL_LANG) { $env:INSTALL_LANG } else { (Get-Culture).TwoLetterISOLanguageName }
    $nl = $lang -match '^nl'
    # T "English" "Nederlands": the text in the chosen language
    function T([string]$en, [string]$nlText) { if ($nl) { $nlText } else { $en } }

    # Minimum and recommended (the same values as in the README and docs/install.md). The platform
    # itself needs about 400 MB RAM and 2.5 GB disk at rest; Windows and Docker Desktop (WSL 2)
    # need the rest of the RAM.
    $minRamGB = 4; $recRamGB = 8
    $minDiskGB = 10; $recDiskGB = 20

    # RAM and disk space
    $ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
    $drive = (Split-Path -Qualifier $env:USERPROFILE).TrimEnd(':')
    $diskGB = [math]::Floor((Get-PSDrive -Name $drive).Free / 1GB)
    Write-Host (T "== Machine: $ramGB GB RAM, $diskGB GB free on ${drive}:" "== Machine: $ramGB GB RAM, $diskGB GB vrij op ${drive}:")
    if ($ramGB -lt $minRamGB) { Write-Host (T "Error: at least $minRamGB GB RAM needed (found $ramGB GB)." "Fout: minstens $minRamGB GB RAM nodig (gevonden: $ramGB GB).") -ForegroundColor Red; return }
    if ($diskGB -lt $minDiskGB) { Write-Host (T "Error: at least $minDiskGB GB free disk space needed (found $diskGB GB)." "Fout: minstens $minDiskGB GB vrije schijfruimte nodig (gevonden: $diskGB GB).") -ForegroundColor Red; return }
    if ($ramGB -lt $recRamGB) { Write-Host (T "   Note: $recRamGB GB RAM is recommended." "   Let op: $recRamGB GB RAM aangeraden.") }
    if ($diskGB -lt $recDiskGB) { Write-Host (T "   Note: $recDiskGB GB free disk space plus room for your files is recommended." "   Let op: $recDiskGB GB vrije schijfruimte plus plaats voor je bestanden aangeraden.") }

    # Docker Desktop
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host (T "== Docker Desktop is not installed." "== Docker Desktop staat niet op deze computer.")
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host (T "Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this command again." "Installeer Docker Desktop van https://www.docker.com/products/docker-desktop/ en voer dit commando opnieuw uit.") -ForegroundColor Yellow
            return
        }
        $answer = Read-Host (T "Install Docker Desktop now with winget? [y/N]" "Docker Desktop nu installeren met winget? [j/N]")
        if ($answer -match '^(y|yes|j|ja)$') {
            winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
            Write-Host (T "Docker Desktop is installed. Start it (and restart Windows if it asks), then run this command again." "Docker Desktop is klaar. Start het (en herstart Windows als het dat vraagt) en voer dit commando daarna opnieuw uit.") -ForegroundColor Yellow
        } else {
            Write-Host (T "Docker Desktop is needed. Install it and run this command again." "Docker Desktop is nodig. Installeer het en voer dit commando opnieuw uit.") -ForegroundColor Yellow
        }
        return
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host (T "Error: Docker is installed but not running. Start Docker Desktop, wait until it says 'Engine running', and run this command again." "Fout: Docker draait niet. Start Docker Desktop, wacht tot er 'Engine running' staat en voer dit commando opnieuw uit.") -ForegroundColor Red
        return
    }
    docker compose version *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host (T "Error: Docker Compose v2 is missing ('docker compose version' must work). Update Docker Desktop." "Fout: Docker Compose v2 ontbreekt ('docker compose version' moet werken). Werk Docker Desktop bij.") -ForegroundColor Red
        return
    }

    # compose.yaml and .env
    Write-Host (T "== Files in $dir" "== Bestanden in $dir")
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$raw/deploy/compose.yaml" -OutFile (Join-Path $dir 'compose.yaml')
    } catch {
        Write-Host (T "Error: could not download compose.yaml from $raw." "Fout: kon compose.yaml niet downloaden van $raw.") -ForegroundColor Red
        return
    }
    $envFile = Join-Path $dir '.env'
    if (Test-Path $envFile) {
        Write-Host (T "   .env exists: kept as it is (update)." "   .env bestaat al: blijft zoals hij is (bijwerken).")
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
            # The language of the installer becomes the default of the app (users can still choose)
            $(if ($nl) { "DEFAULT_LOCALE=nl" } else { "# DEFAULT_LOCALE=en" })
        )
        [System.IO.File]::WriteAllLines($envFile, $lines)
        # Only the current user may read it
        icacls $envFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" *> $null
        Write-Host (T "   .env created with a random secret (readable only by you)." "   .env gemaakt met een willekeurig geheim (alleen jij kunt hem lezen).")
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
        else { Write-Host (T "Error: VIRUSSCAN must be aan or uit (now: $($env:VIRUSSCAN))." "Fout: VIRUSSCAN moet aan of uit zijn (nu: $($env:VIRUSSCAN)).") -ForegroundColor Red; return }
    }
    $virusscan = (Get-EnvKey 'VIRUSSCAN') -match '^(aan|on|1|yes|ja|true)$'
    $profiles = @((Get-EnvKey 'COMPOSE_PROFILES') -split ',' | Where-Object { $_ -and $_ -ne 'virusscan' })
    if ($virusscan) { $profiles += 'virusscan' }
    if ($profiles.Count -gt 0 -or ($envLines -match '^COMPOSE_PROFILES=')) { Set-EnvKey 'COMPOSE_PROFILES' ($profiles -join ',') }
    [System.IO.File]::WriteAllLines($envFile, $envLines)
    if ($virusscan) {
        Write-Host (T "   Virus scan: ClamAV is started as well (COMPOSE_PROFILES=virusscan in .env)." "   Virusscan: ClamAV start ook (COMPOSE_PROFILES=virusscan in .env).")
    }

    # Start
    Write-Host (T "== Starting" "== Starten")
    Push-Location $dir
    try {
        docker compose pull
        if ($LASTEXITCODE -ne 0) { Write-Host (T "Error: docker compose pull failed." "Fout: docker compose pull mislukte.") -ForegroundColor Red; return }
        docker compose up -d
        if ($LASTEXITCODE -ne 0) { Write-Host (T "Error: docker compose up failed." "Fout: docker compose up mislukte.") -ForegroundColor Red; return }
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
    try { $code = (docker compose exec -T platform python -m app.cli setup-code 2>$null); $codeOk = $LASTEXITCODE -eq 0 } finally { Pop-Location }
    Write-Host ""
    Write-Host (T "Done. Open $url and create the admin account (keep an authenticator app at hand)." "Klaar. Open $url en maak het beheerdersaccount (houd een authenticator-app bij de hand).") -ForegroundColor Green
    if ($codeOk -and $code) { Write-Host (T "Setup code (needed once, for the admin account): $code" "Setupcode (eenmalig nodig, voor het beheerdersaccount): $code") -ForegroundColor Yellow }
    if ($virusscan) { Write-Host (T "Virus scan: ClamAV first downloads its virus definitions (a few minutes); then turn on the plugin in Admin -> Plugins -> Virus scan." "Virusscan: ClamAV haalt eerst zijn virusdefinities op (enkele minuten); zet daarna de plugin aan in Beheer -> Plugins -> Virusscan.") }
    Write-Host (T "Documentation: $docs" "Documentatie: $docs")
    Write-Host (T "Update later with the same command." "Later bijwerken doe je met hetzelfde commando.")
    Start-Process $url
}

Install-Platform
