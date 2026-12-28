# Relay Live HP

Aplikasi Android native yang menjadi **relay live PC → HP → platform**, pengganti relay Termux (`relay.sh`). HP menjalankan `obs_engine.py` di PC, menerima stream ringannya, lalu **meng-encode di HP** (MediaCodec / libx264) dan push ke banyak platform (TikTok, YouTube, Shopee, Twitch, Kick, Facebook, RTMP custom) sekaligus.

![Relay Live HP](docs/screenshot-relay.png)

## Arsitektur

```
PC (obs_engine.py / libobs, tanpa membuka OBS)
  -- stream ringan (ultrafast) -->  HP: Relay Live HP (binary ffmpeg standalone / FFmpegKit)
  -- RTMP tee multi-tujuan -->  TikTok / YouTube / Shopee / Twitch / ...
```

- PC hanya me-render scene untuk game. Tidak perlu membuka OBS manual dan tidak meng-encode hasil akhir.
- Encode hasil akhir dilakukan HP (hardware `h264_mediacodec` atau software `libx264`), dengan upscale/downscale, fps, dan bitrate yang bisa diatur.
- HP juga bisa menyalakan/mematikan `obs_engine.py` di PC dari aplikasi (kartu **Engine PC**, lewat server kecil `engine_control.py` port 8770).

## Fitur aplikasi (Android, arm64)

- **Tab RELAY** — status, URL PC lengkap (salin untuk OBS/`obs_engine.py`), box IP HP utuh + tombol salin, badge encoder, statistik bersih (frame/fps/speed), mulai/hentikan, log. Kartu **Engine PC** untuk menjalankan `obs_engine.py` dari HP.
- **Tab TUJUAN** — kelola URL RTMP tujuan: tambah dari ketikan/clipboard, hapus per item, hapus semua.
- **Tab SETTING** — padanan menu `relay.sh`: mode ENCODE/COPY, encoder AUTO/LIBX264/MEDIACODEC, skala `1080v/1080h/720v/720h/asli`, FPS, bitrate, preset CPU, log mode, port & stream key lokal PC→HP, alamat engine control.
- Foreground service + wake-lock/Wi-Fi lock selama relay berjalan; loop otomatis menyambung ulang.
- Server kontrol HTTP di HP port **8768**: halaman status di browser, `GET /status.json`, `GET /log.txt`, `POST /start`, `POST /stop`, `POST /add?url=...`, `POST /remove?url=...`, `POST /clear`, `POST /config?scale=720v&fps=30&bitrate=3500&encoder=auto...`.

Aplikasi: `com.peyxdev.relaylive` — proyek di `app/` (Kotlin + Jetpack Compose). Relay punya dua backend yang bisa dipilih di Setting: **BINARY** (binary ffmpeg Android standalone yang ditanam di APK lewat `scripts/download-termux-ffmpeg.py` — pipeline mediacodec yang sama seperti script Termux, tanpa aplikasi Termux) dan **FFmpegKit** (`ffmpeg-kit-full-gpl 7.1.6` + `smart-exception-java`).

## Script desktop (`desktop/`)

| File | Fungsi |
|---|---|
| `obs_engine.py` | Engine live PC (libobs langsung, tanpa aplikasi OBS). `--hp auto` menemukan HP lewat mDNS adb atau kontrol HTTP aplikasi (port 8768) dan menyalakan relay otomatis; fallback cara lama (probe port 1935) tetap didukung. OBS harus tetap terpasang (DLL/plugin dipakai). |
| `engine_control.py` | Server kontrol di PC (port 8770): HP bisa start/stop `obs_engine.py`. Default mode `relay` (encode di HP); mode `direct` (PC push langsung ke platform, API desktop saja) dan `test=<file.flv>` (rekam 15 detik, tidak live) juga tersedia. |
| `start-relay.bat` | **Start cepat di desktop**: meminta UAC (Administrator, untuk Game Capture), menyalakan `engine_control.py` **di background tanpa jendela** (pythonw, port 8770) bila belum jalan, lalu menampilkan status relay di HP. |
| `stop-relay.bat` | Hentikan engine lalu server background port 8770. |
| `engine-control.bat` | Jalankan `engine_control.py` di background saja (elevated, tanpa jendela). |
| `relay_phone.py` | Kontrol relay HP dari desktop: `status`, `start`, `stop`, `add`, `remove`, `clear`, `config k=v`, `log`, `engine-status/start/stop`. |
| `live-hp.bat` | Jalankan engine lewat relay HP: `--hp <IP-HP> --bitrate 4000`. |
| `live.bat` | Jalankan engine langsung ke platform (tanpa HP). |
| `relay.sh` | Script relay Termux lama (referensi). |
| `RELAY-NATIVE.md` | Catatan migrasi Termux → aplikasi native. |

## Cara pakai

1. Di PC jalankan **`desktop\start-relay.bat`** (sekali klik) — `engine_control.py` menyala di port 8770.
2. Di HP buka **Relay Live HP** → tab **TUJUAN** → tambah URL RTMP platform (server + stream key dari dashboard masing-masing, via salin-tempel).
3. Di HP tekan **Jalankan Engine — Encode di HP** (atau `relay_phone.py engine-start` / `live-hp.bat` di PC). HP yang menjalankan `obs_engine.py`, meng-encode, dan push ke semua tujuan.

URL yang ditempel di OBS/`obs_engine.py` tersedia di kartu URL PC aplikasi: `rtmp://<IP-HP>:1935/live/<key-lokal>` (default `.../live/tes`).

## Build Android

Syarat: JDK 17 + Android SDK 35. Di mesin pengembangan ini toolchain ada di `D:\apk tools\toolchain` (`env.ps1` menyiapkan `JAVA_HOME`/`ANDROID_HOME`).

```powershell
cd relay-live-hp
. "D:\apk tools\toolchain\env.ps1"   # sesuaikan path toolchain kamu
$env:RELAY_KEYSTORE = "D:\path\debug.keystore"  # keystore TIDAK ikut repo
.\gradlew.bat assembleRelease
# APK: app\build\outputs\apk\release\app-release.apk
```

Build debug biasa (`.\gradlew.bat assembleDebug`) memakai signing debug bawaan. APK release resmi tersedia di halaman [Releases](../../releases) (arm64-v8a saja).

Catatan build: POM varian maintained FFmpegKit tidak menyertakan dependensi `smart-exception-java`, jadi proyek menyatakannya eksplisit di `app/build.gradle.kts`.

## Keamanan & privasi

- Stream key platform hanya hidup di aplikasi HP (SharedPreferences) dan profil OBS di PC — **tidak ada di repo ini**.
- Server kontrol (HP 8768, PC 8770) hanya untuk LAN rumah; jangan expose ke internet.
- Repo ini tidak berisi keystore; release APK ditandatangani keystore lokal penulis.

## Lisensi

Proyek personal oleh PeyxDev. Aplikasi memakai FFmpegKit varian **full-gpl** (GPLv3) — patuhi ketentuan GPL bila mendistribusikan ulang.
