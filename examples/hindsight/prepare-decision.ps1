# Prepares a separate local image and public model cache. Does not start services.
param(
    [string]$BuildDirectory = (Join-Path $env:TEMP 'nookling-hindsight-decision-b9a7820')
)
$ErrorActionPreference = 'Stop'
$revision = 'b9a782058dbc81ad59d9397bf2a9fed946778cb3'
$expectedBaseId = 'sha256:9123ba3f774c7a5bc446ffca5e07fbdb22972a65a19d94cbeb153248b79ec6ee'
$baseId = docker image inspect --format '{{.Id}}' ai-vllm-runtime:0.1
if ($LASTEXITCODE -ne 0 -or $baseId -ne $expectedBaseId) {
    throw 'The validated local ai-vllm-runtime:0.1 image is unavailable or changed. Inspect compatibility before building; this script does not pull or upgrade vLLM.'
}

$files = @(
    'serving/pyproject.toml',
    'serving/hindsight_decision/__init__.py',
    'serving/hindsight_decision/build.json',
    'serving/hindsight_decision/endpoint.py',
    'serving/hindsight_decision/identity.py',
    'serving/hindsight_decision/prompt.py',
    'serving/hindsight_decision/schema.py',
    'serving/hindsight_decision/serve.py',
    'serving/hindsight_decision/typed.py',
    'serving/hindsight_decision/typed_render.py'
)
New-Item -ItemType Directory -Force -Path $BuildDirectory | Out-Null
foreach ($relative in $files) {
    $destination = Join-Path $BuildDirectory $relative
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
    $url = "https://huggingface.co/hindsight-ai/hs-decide-1-flash/resolve/$revision/$relative"
    Invoke-WebRequest -Uri $url -OutFile $destination
}
# The legacy WSL-compatible runner in vLLM 0.29 can return all token rows.
# Read the same trained slots; reject every unrecognized row layout.
$typedPath = Join-Path $BuildDirectory 'serving/hindsight_decision/typed.py'
$typedSource = [System.IO.File]::ReadAllText($typedPath).Replace("`r`n", "`n")
$oldReadout = "    positions = [i for i, token in enumerate(rendered.ids) if token == slot_id]`n    if rows != len(positions):"
$newReadout = @'
    positions = [i for i, token in enumerate(rendered.ids) if token == slot_id]
    # vLLM 0.29's legacy WSL-compatible runner can return all token rows.
    # Read exactly the same trained question slots, without changing logits.
    if rows == len(rendered.ids):
        if any(question.slot not in positions for question in rendered.questions):
            raise SlotMismatch("a question slot is not the expected slot token")
        return [question.slot for question in rendered.questions]
    if rows != len(positions):
'@
$firstMatch = $typedSource.IndexOf($oldReadout)
if ($firstMatch -lt 0 -or $firstMatch -ne $typedSource.LastIndexOf($oldReadout)) {
    throw 'The pinned official readout source changed; review the compatibility patch before proceeding.'
}
[System.IO.File]::WriteAllText($typedPath, $typedSource.Replace($oldReadout, $newReadout.Replace("`r`n", "`n")), [System.Text.UTF8Encoding]::new($false))
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'decision.Dockerfile') -Destination (Join-Path $BuildDirectory 'Dockerfile')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'decision_readout_check.py') -Destination (Join-Path $BuildDirectory 'decision_readout_check.py')
docker build --network none -t nookling-hindsight-decision:hs-b9a7820-vllm029-compat1 $BuildDirectory
if ($LASTEXITCODE -ne 0) { throw 'Building the independent decision image failed.' }

# Only public weights are downloaded. No household data or model API key is mounted.
foreach ($cacheVolume in @('nookling-hindsight_decision-model-cache', 'nookling-hindsight_decision-runtime-cache')) {
    docker volume create $cacheVolume | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare cache volume $cacheVolume." }
}
$download = @'
from huggingface_hub import snapshot_download
snapshot_download('hindsight-ai/hs-decide-1-flash', revision='b9a782058dbc81ad59d9397bf2a9fed946778cb3', cache_dir='/models/hub', allow_patterns=['*.json', '*.jinja', 'model.safetensors'])
'@
$dockerArgs = @(
    'run', '--rm',
    '--mount', 'type=volume,source=nookling-hindsight_decision-model-cache,target=/models',
    '-e', 'HF_HOME=/models/hf', '-e', 'HF_TOKEN=', '-e', 'HUGGING_FACE_HUB_TOKEN=',
    '-e', 'HF_HUB_DISABLE_XET=1',
    '--entrypoint', '/usr/bin/python3', 'ai-vllm-runtime:0.1', '-c', $download
)
& docker @dockerArgs
if ($LASTEXITCODE -ne 0) { throw 'Downloading the pinned public decision model failed.' }
