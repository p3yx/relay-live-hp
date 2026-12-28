# Relay Live — Aplikasi Native (pengganti Termux)

Arsitektur:

```
PC: obs_engine.py (libobs, tanpa buka OBS)
  --RTMP murah-->  HP: aplikasi "Relay Live HP" (native, ffmpeg-kit)
  --RTMP tee multi-->  TikTok / YouTube / Shopee / dll
```

Tidak perlu Termux lagi. Aplikasi Android di HP mendengarkan RTMP di
`rtmp://<IP-HP>:1935/live/tes`, men-transcode (atau copy), lalu meneruskan
ke semua URL tujuan sekaligus.

Encode tetap di HP: HP langsung menjalankan `obs_engine.py` di PC (kartu
**Engine PC** di aplikasi, lewat `engine_control.py` port 8770). Engine
hanya me-render scene dan mengirim stream ringan (ultrafast) ke HP; HP
yang meng-encode (mediacodec/libx264) dan push ke platform. PC tidak perlu
membuka OBS manual dan tidak meng-encode hasil akhir. Mode `direct` di
`engine_control.py` (PC push langsung ke platform) hanya tersedia sebagai
API desktop — tidak ada tombolnya di aplikasi mobile.

Backup script lama (sebelum perubahan ini):
`Desktop\Live-Script-backup-20261228-074516` (+ `.zip`, hash terverifikasi).

## File di folder ini

| File | Fungsi |
|---|---|
| `obs_engine.py` | Engine live PC (libobs). `--hp` sekarang juga bisa menyalakan relay via HTTP kontrol aplikasi (port 8768), fallback cara lama (probe port 1935) tetap didukung. |
| `live.bat` | Jalankan engine langsung ke platform (tanpa HP). |
| `live-hp.bat` | Jalankan engine lewat relay HP: `--hp 192.168.0.232 --bitrate 4000`. |
| `engine_control.py` + `engine-control.bat` | Server kontrol di PC (port 8770): aplikasi mobile bisa menyalakan/mematikan `obs_engine.py`. |
| `relay_phone.py` | Kontrol relay di HP dari desktop: `status/start/stop/add/remove/clear/config/log`. |
| `relay.sh` | Script relay Termux lama (hanya referensi/backup). |

## Aplikasi mobile "Relay Live HP"

Proyek: `D:\apk tools\relay-live-hp` (package `com.peyxdev.relaylive`).
Engine memakai FFmpegKit native (`ffmpeg-kit-full-gpl 7.1.6`): encoder
`h264_mediacodec` dan `libx264`, filter scale, tee ke banyak tujuan —
perintah ffmpeg yang sama seperti `relay.sh` versi menu.

Tab:

- **RELAY** — status, URL PC (salin untuk OBS/`obs_engine.py`), badge encoder,
  statistik ffmpeg, mulai/hentikan, log. Ada juga kartu **Engine PC** untuk
  menyalakan/mematikan `obs_engine.py` di desktop lewat `engine_control.py`.
- **TUJUAN** — kelola URL RTMP tujuan (tambah dari ketik/clipboard, hapus).
- **SETTING** — mode ENCODE/COPY, encoder AUTO/LIBX264/MEDIACODEC, skala
  1080v/1080h/720v/720h/asli, FPS, bitrate, preset, log mode, port & stream
  key lokal, alamat kontrol engine PC. Padanan menu 1–10 di relay.sh.

Kontrol HTTP aplikasi (port **8768**): halaman status di browser HP/PC,
`GET /status.json`, `GET /log.txt`, `POST /start`, `POST /stop`,
`POST /add?url=...`, `POST /remove?url=...`, `POST /clear`,
`POST /config?scale=720v&fps=30&bitrate=3500&encoder=auto&mode=encode&preset=veryfast&port=1935&key=tes&log=info`.

## Cara pakai

1. Di PC jalankan `engine-control.bat` (opsional, untuk kontrol dari HP).
2. Di HP buka **Relay Live HP** → tab **TUJUAN** → tambah URL RTMP platform.
3. Tekan **MULAI RELAY** (atau dari PC: `python relay_phone.py start`).
4. Di PC jalankan `live-hp.bat` — engine menemukan HP, relay menyala,
   stream diteruskan ke semua tujuan. Atau dari aplikasi HP tekan
   **Jalankan Engine — Encode di HP** pada kartu Engine PC (HP menjalankan
   `obs_engine.py` lewat `engine_control.py`, lalu HP meng-encode).
