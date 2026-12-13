param()

$RepoRoot = (Resolve-Path "$PSScriptRoot\..").Path
$DistDir = Join-Path $RepoRoot "dist"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$StageFull = Join-Path $DistDir "stage_full"
$StageOpen = Join-Path $DistDir "stage_open"
Remove-Item -Recurse -Force $StageFull, $StageOpen -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $StageFull, $StageOpen | Out-Null

$CoreItems = @(
    "engine",
    "adapters",
    "protocol",
    "tools",
    "requirements.txt",
    "README.md",
    "启动猫猫桌宠.bat",
    "启动Live2D桌宠.bat"
)

foreach ($item in $CoreItems) {
    $src = Join-Path $RepoRoot $item
    if (Test-Path $src) {
        Copy-Item -Recurse -Force $src (Join-Path $StageFull $item)
        Copy-Item -Recurse -Force $src (Join-Path $StageOpen $item)
    }
}

# 1. 纯净开源版只保留 default 占位皮肤（零版权素材）
$OpenSlotsPet = Join-Path $StageOpen "slots\pet"
New-Item -ItemType Directory -Force -Path $OpenSlotsPet | Out-Null
$DefSkin = Join-Path $RepoRoot "slots\pet\default"
if (Test-Path $DefSkin) {
    Copy-Item -Recurse -Force $DefSkin (Join-Path $OpenSlotsPet "default")
}

# 2. 完整体验版包含所有皮肤（default + zipzippipe-gemini + live2d-mao）
$FullSlots = Join-Path $RepoRoot "slots"
if (Test-Path $FullSlots) {
    Copy-Item -Recurse -Force $FullSlots (Join-Path $StageFull "slots")
}
$CatRef = Join-Path $RepoRoot "猫猫基准图.png"
if (Test-Path $CatRef) {
    Copy-Item -Force $CatRef (Join-Path $StageFull "猫猫基准图.png")
}

# 清理个人偏好与缓存文件
foreach ($st in @($StageFull, $StageOpen)) {
    Get-ChildItem -Path $st -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
    Get-ChildItem -Path $st -Recurse -File -Filter ".companion_prefs.json" -ErrorAction SilentlyContinue | Remove-Item -Force
}

$ZipFull = Join-Path $DistDir "ai-ide-companion-full.zip"
$ZipOpen = Join-Path $DistDir "ai-ide-companion-opensource.zip"
Remove-Item -Force $ZipFull, $ZipOpen -ErrorAction SilentlyContinue

Compress-Archive -Path "$StageFull\*" -DestinationPath $ZipFull -CompressionLevel Optimal
Compress-Archive -Path "$StageOpen\*" -DestinationPath $ZipOpen -CompressionLevel Optimal
Remove-Item -Recurse -Force $StageFull, $StageOpen -ErrorAction SilentlyContinue

Write-Host "PACKAGE_DONE:"
Get-Item $ZipFull, $ZipOpen | Select-Object Name, @{N="SizeMB";E={[math]::Round($_.Length/1MB, 2)}} | Format-Table -AutoSize
