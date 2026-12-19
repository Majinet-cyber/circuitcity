# Run each Cypress spec in its own process (a crash in one spec cannot hide
# the others) and print one summary line per spec.
#   powershell -File scripts/run_cypress_each.ps1 -Pattern "cypress/e2e/smoke/*.cy.js" -BaseUrl http://127.0.0.1:8765
param(
  [string]$Pattern = "cypress/e2e/**/*.cy.js",
  [string]$BaseUrl = "http://127.0.0.1:8000",
  [string]$Browser = "edge",
  [string]$OutDir = "$env:TEMP\cypress-each"
)
$env:CYPRESS_BASE_URL = $BaseUrl
if (-not $env:ELECTRON_EXTRA_LAUNCH_ARGS) {
  # Software rendering for machines/VMs without a usable GPU
  $env:ELECTRON_EXTRA_LAUNCH_ARGS = "--in-process-gpu --disable-gpu-sandbox --no-sandbox --use-gl=swiftshader"
}
New-Item -ItemType Directory -Force $OutDir | Out-Null
$specs = Get-ChildItem -Path (Split-Path $Pattern) -Filter (Split-Path $Pattern -Leaf) -Recurse | Sort-Object FullName
$failed = 0
foreach ($s in $specs) {
  $log = Join-Path $OutDir ($s.BaseName + ".txt")
  npx cypress run --browser $Browser --headless --config retries=0 --spec $s.FullName *> $log
  $code = $LASTEXITCODE
  $lines = Get-Content $log | Where-Object { $_ -match "Passing:|Failing:" } | ForEach-Object { ($_ -replace '[^A-Za-z0-9:]+', ' ').Trim() }
  "{0,-40} exit={1} {2}" -f $s.Name, $code, ($lines -join ' ')
  if ($code -ne 0) { $failed++ }
}
"specs={0} failed={1}" -f $specs.Count, $failed
exit $failed
