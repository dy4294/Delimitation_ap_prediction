# Quick real-data run on Windows (see docs/QUICKRUN.md). Run it IN the window where `conda activate delim` is done
# (a new `powershell -File ...` process may fall back to conda base):
#   Set-ExecutionPolicy -Scope Process Bypass
#   .\scripts\quickrun.ps1 -CensusKit C:\path\census_kit\src -Boundaries C:\path\AP_boundaries
# Stops at the first failing step. Skip the one-off imports you have already done with -SkipImports.
param(
    [string]$CensusKit = "",          # folder with PCA_TV_28*.csv + DDW-2800C-13.xls (src folder of AP_Census2011_build_kit.zip)
    [string]$Boundaries = "",         # AP_boundaries folder of AP_boundaries_kit.zip
    [switch]$SkipImports,             # skip reference / census / boundaries / Form-20 imports
    [switch]$Full,                    # full ensemble instead of --quick (hours)
    [int]$Port = 2235
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)          # project folder
Write-Host "Project folder: $(Get-Location)"
Write-Host "Python: $((Get-Command python -ErrorAction SilentlyContinue).Source)  (conda env: $env:CONDA_DEFAULT_ENV)"
& python -c "import delimitation.pipeline" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "This Python cannot import the project. In this window run: conda activate delim ; pip install -e . ; then run this script again with .\scripts\quickrun.ps1 (not 'powershell -File')."
}
function Step($label, [string[]]$cmdArgs) {
    Write-Host "`n=== $label : delim $($cmdArgs -join ' ')" -ForegroundColor Cyan
    & python -m delimitation.pipeline @cmdArgs
    if ($LASTEXITCODE -ne 0) { throw "Step failed: $label (exit $LASTEXITCODE). Fix it and re-run with -SkipImports if the imports already worked." }
}
if (-not $SkipImports) {
    if (-not (Test-Path $CensusKit)) { throw "Census kit folder not found: '$CensusKit' (use -CensusKit)" }
    if (-not (Test-Path $Boundaries)) { throw "Boundaries folder not found: '$Boundaries' (use -Boundaries)" }
    Step "LGD + census reference"   @("--ingest-reference")
    Step "Census villages"          @("--ingest-census-village", $CensusKit)
    Step "Boundaries + graph"       @("--ingest-boundaries", $Boundaries)
    Step "Form-20 booth results"    @("--ingest-form20")
    Step "Booths -> places"         @("--booth-places")
    Step "Votes -> 2011 mandals"    @("--mandal-votes")
}
Step "Seats per district" @("--stage", "allocation", "--scenario", "base")
Step "Seed maps"          @("--stage", "seed_maps", "--scenario", "base")
if ($Full) { Step "Ensemble (full)" @("--stage", "ensemble", "--scenario", "base") }
else       { Step "Ensemble (quick)" @("--stage", "ensemble", "--scenario", "base", "--quick") }
Step "Lok Sabha seats"    @("--stage", "pc_grouping", "--scenario", "base")
Step "Reservation"        @("--stage", "reservation", "--scenario", "base")
Step "Mandals + predicted seats" @("--stage", "mandals", "--scenario", "base")
Write-Host "`nAll steps done. Opening the dashboard on http://localhost:$Port" -ForegroundColor Green
& python -m streamlit run app/Home.py --server.port $Port
