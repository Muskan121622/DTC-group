param(
    [string]$CameraSource = "0",
    [string]$Model = "yolov8n.pt",
    [string]$Device = "auto"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:DTC_DEFAULT_CAMERA_SOURCE = $CameraSource
$env:DTC_YOLO_MODEL = $Model
$env:DTC_DEVICE = $Device

Write-Host "Starting DTC Site Intelligence..." -ForegroundColor Cyan
Write-Host "Dashboard: http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Camera source: $CameraSource" -ForegroundColor DarkGray
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
