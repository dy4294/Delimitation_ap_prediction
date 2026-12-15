# Quick real-data run on Windows (see docs/QUICKRUN.md). Run it IN the window where `conda activate delim` is done
# (a new `powershell -File ...` process may fall back to conda base):
#   Set-ExecutionPolicy -Scope Process Bypass
#   .\scripts\quickrun.ps1 -CensusKit C:\path\census_kit\src -Boundaries "C:\path\STATES\ANDHRA PRADESH"
# Stops at the first failing step. Skip the one-off imports you have already done with -SkipImports.
param(
    [string]$CensusKit = "",          # src folder of AP_Census2011_build_kit.zip (PCA_TV_28*.csv + DDW-2800C-13.xls)
    [string]$Boundaries = "",         # folder with the ANDHRA PRADESH_*.geojson files
    [string]$MandalWorkbook = "",     # T1.3 mandal workbook; default: <CensusKit>\..\raw\Cencus_for_projections_with_new_district.xlsx
    [string]$Results = "",            # poll results workbook Total_Results.xlsx (booth votes + party totals) - preferred
    [string]$Form20 = "",             # or: folder with AP_<year>_Assembly*.xlsx Form-20 workbooks (older format)
    [switch]$SkipImports,             # skip all one-off imports
    [switch]$NoDownload,              # do not download missing LGD / census reference files
    [switch]$Full,                    # full ensemble instead of --quick (hours)
    [int]$Port = 2235
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"                  # makes Invoke-WebRequest much faster
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Set-Location (Split-Path -Parent $PSScriptRoot)          # project folder
$Root = Get-Location
Write-Host "Project folder: $Root"
Write-Host "Python: $((Get-Command python -ErrorAction SilentlyContinue).Source)  (conda env: $env:CONDA_DEFAULT_ENV)"
& python -c "import delimitation.pipeline" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "This Python cannot import the project. In this window run: conda activate delim ; pip install -e . ; then run this script again with .\scripts\quickrun.ps1 (not 'powershell -File')."
}
& python -c "import networkx, pyreadr, openpyxl, xlrd, pyarrow, duckdb, streamlit" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing missing packages (requirements.lock + streamlit/pydeck) ..." -ForegroundColor Yellow
    & python -m pip install -r requirements.lock streamlit pydeck
    if ($LASTEXITCODE -ne 0) { throw "pip install failed - run: pip install -r requirements.lock streamlit pydeck" }
}
function Step($label, [string[]]$cmdArgs) {
    Write-Host "`n=== $label : delim $($cmdArgs -join ' ')" -ForegroundColor Cyan
    & python -m delimitation.pipeline @cmdArgs
    if ($LASTEXITCODE -ne 0) { throw "Step failed: $label (exit $LASTEXITCODE). Fix it and re-run with -SkipImports if the imports already worked." }
}

# ---------------------------------------------------------------- reference files (LGD + census), downloaded once
function Get-Reference {
    $lgd = Join-Path $Root "data\bronze\lgd"
    $c11 = Join-Path $Root "data\bronze\census2011"
    New-Item -ItemType Directory -Force -Path $lgd, $c11 | Out-Null
    $tables = "districts", "subdistricts", "villages", "assembly_constituencies",
              "constituencies_mapping_pri", "constituencies_mapping_urban"
    $missing = $tables | Where-Object { -not (Get-ChildItem $lgd -Filter "$_.*.parquet" -ErrorAction SilentlyContinue) }
    if ($missing) {
        if ($NoDownload) { throw "LGD files missing in $lgd : $($missing -join ', ')" }
        Write-Host "`n=== Downloading LGD tables (github.com/ramSeraph/opendata, release lgd-parquet-latest): $($missing -join ', ')" -ForegroundColor Cyan
        $rel = Invoke-RestMethod "https://api.github.com/repos/ramSeraph/opendata/releases/tags/lgd-parquet-latest" -Headers @{ "User-Agent" = "delim" }
        $assets = @(); $page = 1
        do {
            $batch = Invoke-RestMethod "https://api.github.com/repos/ramSeraph/opendata/releases/$($rel.id)/assets?per_page=100&page=$page" -Headers @{ "User-Agent" = "delim" }
            $assets += $batch; $page++
        } while ($batch.Count -eq 100)
        $source = @()
        foreach ($t in $missing) {
            $a = $assets | Where-Object { $_.name -match "^$t\.\d{4}-\d{2}-\d{2}\.[0-9a-f]+\.parquet$" } | Sort-Object name | Select-Object -Last 1
            if (-not $a) { throw "No '$t' parquet in the LGD release - download it by hand from https://github.com/ramSeraph/opendata/releases/tag/lgd-parquet-latest into $lgd" }
            $out = Join-Path $lgd $a.name
            Write-Host "    $($a.name)  ($([math]::Round($a.size / 1MB, 1)) MB)"
            Invoke-WebRequest $a.browser_download_url -OutFile $out -Headers @{ "User-Agent" = "delim" }
            $source += [pscustomobject]@{ file = $a.name; url = $a.browser_download_url; sha256 = (Get-FileHash $out -Algorithm SHA256).Hash.ToLower(); downloaded = (Get-Date).ToString("s") }
        }
        $source | ConvertTo-Json | Set-Content (Join-Path $lgd "_source_quickrun.json") -Encoding UTF8
    }
    foreach ($f in "census_subdistricts_2011.rda", "census_2011_pca.rda") {
        $out = Join-Path $c11 $f
        if (-not (Test-Path $out)) {
            if ($NoDownload) { throw "$out missing" }
            Write-Host "`n=== Downloading $f (github.com/saketlab/censusindia, CC BY 4.0)" -ForegroundColor Cyan
            Invoke-WebRequest "https://raw.githubusercontent.com/saketlab/censusindia/main/data/$f" -OutFile $out -Headers @{ "User-Agent" = "delim" }
        }
    }
}

if (-not $SkipImports) {
    if (-not (Test-Path $CensusKit)) { throw "Census kit folder not found: '$CensusKit' (use -CensusKit)" }
    if (-not (Test-Path $Boundaries)) { throw "Boundaries folder not found: '$Boundaries' (use -Boundaries)" }
    if (-not $MandalWorkbook) { $MandalWorkbook = Join-Path (Split-Path -Parent $CensusKit) "raw\Cencus_for_projections_with_new_district.xlsx" }
    if (-not (Test-Path $MandalWorkbook)) { throw "Mandal workbook not found: '$MandalWorkbook' (use -MandalWorkbook)" }
    Get-Reference
    Step "LGD + census reference"   @("--ingest-reference")
    Step "Mandal workbook (T1.3)"   @("--ingest-census-mandal", $MandalWorkbook)
    Step "Census villages"          @("--ingest-census-village", $CensusKit)
    Step "Boundaries + graph"       @("--ingest-boundaries", $Boundaries)
    $f20 = Join-Path $Root "data\bronze\form20"
    $haveF20 = (Test-Path $f20) -and (Get-ChildItem $f20 -Filter "*.xlsx" -ErrorAction SilentlyContinue)
    if ($Results) { $haveF20 = $false }
    elseif ($Form20) {
        $files = Get-ChildItem $Form20 -Filter "*.xlsx" | ForEach-Object { $_.FullName }
        if (-not $files) { throw "No .xlsx files in -Form20 folder '$Form20'" }
        Step "Form-20 booth results" (@("--ingest-form20") + $files)
        $haveF20 = $true
    } elseif ($haveF20) {
        Step "Form-20 booth results" @("--ingest-form20")
    }
    if ($haveF20) {
        Step "Booths -> places"      @("--booth-places")
        Step "Votes -> 2011 mandals" @("--mandal-votes")
    } elseif (-not $Results) {
        Write-Host "`n!!! No poll results (use -Results <Total_Results.xlsx>): maps and seats will be built, but no vote colours." -ForegroundColor Yellow
    }
}
if ((-not $SkipImports) -or -not (Test-Path (Join-Path $Root "data\silver\map_villages.parquet"))) {
    Step "Map shapes" @("--map-shapes")
}
if ($Results) {                                           # runs with -SkipImports too (needs census + boundaries)
    if (-not (Test-Path $Results)) { throw "Results workbook not found: '$Results'" }
    Step "Poll results -> 2011 mandals" @("--ingest-results", $Results)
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
