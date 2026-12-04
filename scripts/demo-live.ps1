$ErrorActionPreference = "Stop"

Set-Location (Join-Path $PSScriptRoot "..")

$python = ".\.venv\Scripts\python.exe"
$campaignId = "701gL00002GUqF3QAL"
$runKey = "jury-" + (Get-Date -Format yyyyMMdd-HHmmss)

$sf = "https://orgfarm-d6928571fa-dev-ed.develop.my.salesforce.com"
$campaign = "$sf/lightning/r/Campaign/$campaignId/view"
$dashboard = "$sf/lightning/r/Dashboard/01ZgL00000A0bQ1UAJ/view"
$website = "http://127.0.0.1:8002/campaign/winter-rewards"
$pathpilot = "http://127.0.0.1:8000/#/investigations"
$langfuse = "https://cloud.langfuse.com/project/cmx8vagdr0004ad0k0ryrnaow/traces"

function Phase($title) {
    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host $title -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Cyan
}

function Next-Phase {
    Read-Host "`nAppuyez sur ENTREE pour continuer" | Out-Null
}

function Check-Seed {
    if ($LASTEXITCODE -ne 0) {
        throw "Salesforce seed failed. Demo stopped."
    }
}

# Verification des serveurs
Invoke-RestMethod "http://127.0.0.1:8000/health" | Out-Null
Invoke-RestMethod "http://127.0.0.1:8002/health" | Out-Null

# PHASE 1
Phase "1 - Presentation de la campagne Salesforce"

Start-Process $campaign

Write-Host "Presenter Winter Rewards 2026."
Write-Host "Expliquer le contexte marketing."
Next-Phase

# PHASE 2
Phase "2 - Performances de reference"

& $python -m scripts.seed_salesforce `
    --dataset winter-rewards `
    --campaign-id $campaignId `
    --run-key $runKey `
    --phase baseline `
    --write

Check-Seed

Start-Process $dashboard

Write-Host "Cliquer sur Refresh dans Salesforce."
Write-Host "Presenter le snapshot normal : 24 %."
Next-Phase

# PHASE 3
Phase "3 - Reproduction manuelle du probleme"

Start-Process $website

Write-Host "Ajouter un produit au panier."
Write-Host "Appliquer WINTER20."
Write-Host "Activer les points de fidelite."
Write-Host "Valider et montrer l'erreur."
Next-Phase

# PHASE 4
Phase "4 - Detection automatique de l'anomalie"

& $python -m scripts.seed_salesforce `
    --dataset winter-rewards `
    --campaign-id $campaignId `
    --run-key $runKey `
    --phase anomaly `
    --landing-url $website `
    --write

Check-Seed

Start-Process $dashboard

Write-Host "Cliquer sur Refresh."
Write-Host "Montrer le snapshot anormal : 71 %."
Write-Host "Montrer la nouvelle anomalie Salesforce."
Write-Host "PathPilot demarre automatiquement."
Next-Phase

# PHASE 5
Phase "5 - Investigation multi-agent"

Start-Process $pathpilot

Write-Host "Ouvrir la derniere investigation Winter Rewards."
Write-Host "Presenter les agents et leurs tests."
Write-Host "Montrer les recordings et le rapport."
Next-Phase

# PHASE 6
Phase "6 - Validation humaine et actions"

Write-Host "Ouvrir Approvals."
Write-Host "Approuver Jira, Slack et Email manuellement."
Write-Host "Montrer les resultats dans chaque application."
Next-Phase

# PHASE 7
Phase "7 - Observabilite"

Start-Process $langfuse

Write-Host "Presenter les traces et appels LLM."

Phase "DEMONSTRATION TERMINEE"