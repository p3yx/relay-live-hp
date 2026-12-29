param(
  [string]$Hp = "192.168.0.232",
  [int]$Port = 1935,
  [string]$Key = "streampx",
  [int]$BitrateK = 4000,
  [int]$Fps = 30,
  [int]$W = 1080,
  [int]$H = 1920,
  [string]$Capture = "desktop",
  [string]$WindowTitle = ""
)

# OBS hanya untuk scene/source. Encode dilakukan ffmpeg (bukan encoder OBS).
# Mode capture:
#   -Capture desktop  : tangkap layar (OBS projector/fullscreen di layar itu)
#   -Capture window   : tangkap jendela OBS projector (set -WindowTitle)
#
# Encoder dipilih otomatis: h264_qsv (Intel) -> libx264.
# Untuk Intel iGPU LAWAS (Sandy Bridge/HD 2000) butuh ffmpeg build libmfx (legacy),
# bukan oneVPL. Contoh build lama: ffmpeg 4.4/5.1 dengan --enable-libmfx.

$ffmpeg = "ffmpeg"
$rtmp = "rtmp://$Hp`:$Port/live/$Key"

# Tes apakah QSV tersedia
$qsvOk = $false
try {
  $test = & $ffmpeg -hide_banner -f lavfi -i "testsrc2=size=320x240:rate=30" -t 1 -c:v h264_qsv -f null - 2>&1 | Out-String
  if ($LASTEXITCODE -eq 0) { $qsvOk = $true }
} catch {}

if ($qsvOk) {
  Write-Host "[OK] Intel QSV tersedia, pakai h264_qsv (GPU)" -ForegroundColor Green
  $enc = @("-c:v","h264_qsv","-b:v","${BitrateK}k","-maxrate","${BitrateK}k","-bufsize","$($BitrateK*2)k","-g","$($Fps*2)","-preset","veryfast")
} else {
  Write-Host "[WARN] QSV tidak tersedia, fallback ke libx264 (CPU)" -ForegroundColor Yellow
  $enc = @("-c:v","libx264","-preset","veryfast","-tune","zerolatency","-b:v","${BitrateK}k","-maxrate","${BitrateK}k","-bufsize","$($BitrateK*2)k","-g","$($Fps*2)","-x264-params","nal-hrd=cbr:force-cfr=1")
}

if ($Capture -eq "window" -and $WindowTitle -ne "") {
  $inArgs = @("-f","gdigrab","-framerate","$Fps","-i","title=$WindowTitle")
} else {
  # default: capture desktop utama (bisa dipersempit dengan -offset_x/-offset_y -video_size)
  $inArgs = @("-f","gdigrab","-framerate","$Fps","-video_size","${W}x${H}","-i","desktop")
}

$args = @("-hide_banner","-re") + $inArgs + @("-vf","format=nv12") + $enc + @("-c:a","aac","-b:a","128k","-ar","48000","-f","flv",$rtmp)

Write-Host "FFmpeg -> $rtmp"
Write-Host ($ffmpeg + " " + ($args -join " "))
& $ffmpeg @args
