#!/usr/bin/env bash
# Relay live PC -> HP (Termux) -> platform
# Semua encode dilakukan di HP (hardware jika tersedia).
# Gunakan dari PC: bash relay.sh rtmp://...

BITRATE="${BITRATE:-4000}"    # bitrate kbps — 4000 cukup untuk live
KEYINT="60"                   # interval keyframe (seconds)
AUDIO_BITRATE="128"           # audio bitrate kbps

# Cek apakah FFmpeg punya hardware video encoder (h264_mediacodec)
has_hw_encode() {
    ffmpeg -encoders -hide_banner -loglevel error 2>/dev/null \
        | grep -q "h264_mediacodec"
}

if has_hw_encode; then
    VCODEC="h264_mediacodec"
    HWFLAG="-c:v h264_mediacodec -b:v ${BITRATE}k -g ${KEYINT} -c:a copy"
    INFO="[HP] Pakai hardware encoder (mediacodec)"
else
    VCODEC="libx264"
    HWFLAG="-c:v libx264 -b:v ${BITRATE}k -g ${KEYINT} -c:a copy"
    INFO="[HP] Tidak ada hardware encoder, pakai software libx264"
fi

if [ $# -eq 0 ]; then
    echo "Pakai: bash relay.sh rtmp://IP_Platform:1935/live/stream_key"
    exit 1
fi

command -v ffmpeg >/dev/null || {
    echo "ffmpeg belum ada: pkg install -y ffmpeg"
    exit 1
}

opsi="f=flv"
[ $# -gt 1 ] && opsi="f=flv:onfail=ignore"
tujuan=""
for url in "$@"; do
    tujuan="${tujuan:+|}[${opsi}]${url}"
done

command -v termux-wake-lock >/dev/null && termux-wake-lock
trap 'echo; echo "Relay dihentikan."; command -v termux-wake-unlock >/dev/null && termux-wake-unlock; exit 0' INT TERM

while true; do
    echo "Menunggu PC di rtmp://0.0.0.0:1935/live/tes ..."
    echo "$INFO"

    ffmpeg -hide_banner -loglevel warning -stats \
        -f flv -listen 1 -i rtmp://0.0.0.0:1935/live/tes \
        -map 0:v -map 0:a $HWFLAG -f tee "$tujuan"
    echo "Koneksi selesai, siap lagi dalam 2 detik (Ctrl+C untuk berhenti)."
    sleep 2
done