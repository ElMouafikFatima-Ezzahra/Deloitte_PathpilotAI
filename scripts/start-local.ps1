$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Create the Python virtual environment using the README setup commands.'
}
if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend/dist/index.html'))) {
    throw 'Build the frontend using npm --prefix frontend run build.'
}

$localBrowsers = Join-Path $root '.runtime/playwright'
if (-not $env:PLAYWRIGHT_BROWSERS_PATH -and (Test-Path -LiteralPath $localBrowsers)) {
    $env:PLAYWRIGHT_BROWSERS_PATH = $localBrowsers
}
$logs = Join-Path $root 'artifacts/service-logs'
$services = @(
    @{ App = 'mock_salesforce.main:app'; Port = 8001; Name = 'mock-salesforce' },
    @{ App = 'demo_website.main:app'; Port = 8002; Name = 'demo-website' },
    @{ App = 'app.main:app'; Port = 8000; Name = 'pathpilot' }
)
foreach ($service in $services) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $service.Port)
    $listener.ExclusiveAddressUse = $true
    try {
        $listener.Start()
    } catch [Net.Sockets.SocketException] {
        throw "Port $($service.Port) is unavailable. Stop the process using it before starting PathPilot again."
    } finally {
        $listener.Stop()
    }
}
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$processes = @{}
try {
    foreach ($service in $services) {
        $process = Start-Process -FilePath $python -WorkingDirectory $root -WindowStyle Hidden -PassThru `
            -ArgumentList @('-m', 'uvicorn', $service.App, '--host', '127.0.0.1', '--port', $service.Port) `
            -RedirectStandardOutput (Join-Path $logs "$($service.Name).out.log") `
            -RedirectStandardError (Join-Path $logs "$($service.Name).err.log")
        $processes[$service.Name] = $process
    }
    foreach ($service in $services) {
        $ready = $false
        $process = $processes[$service.Name]
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            if ($process.HasExited) { break }
            try {
                Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$($service.Port)/health" -TimeoutSec 1 | Out-Null
                $ready = -not $process.HasExited
                break
            } catch {
                Start-Sleep -Milliseconds 500
            }
        }
        if (-not $ready) { throw "$($service.Name) failed its readiness check. See $logs." }
    }
    Write-Host 'PathPilot AI is available at http://127.0.0.1:8000. Press Ctrl+C to stop.'
    while ($true) { Start-Sleep -Seconds 1 }
} finally {
    foreach ($process in $processes.Values) {
        if (-not $process.HasExited) {
            # The Windows virtual-environment launcher can own a separate Python child.
            taskkill.exe /PID $process.Id /T /F | Out-Null
        }
    }
}
