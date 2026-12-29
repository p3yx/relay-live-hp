# Relay Live HP

Aplikasi Android native untuk **relay live PC -> HP -> platform**. HP menerima stream dari PC (OBS/`obs_engine.py`), lalu **meng-encode di HP** (MediaCodec / libx264) dan push ke banyak platform (TikTok, YouTube, Shopee, Twitch, Kick, Facebook, RTMP custom) sekaligus.

Repo: https://github.com/p3yx/relay-live-hp

## Fitur utama

- **Encode final di HP** (bukan di PC): backend `BINARY` (ffmpeg standalone di dalam APK, tanpa Termux) atau `FFmpegKit`.
- **Multi tujuan**: satu stream dari PC bisa dipush ke banyak URL RTMP sekaligus.
- **Kontrol dari HP**: tab Relay / Tujuan / Setting.
- **Engine PC dari HP**: aplikasi bisa menjalankan `obs_engine.py` di PC lewat `engine_control.py` (port 8770).
- **Server kontrol HTTP** di HP (port 8768): status/log/start/stop/add/remove/config.
- **Setting mengikuti OBS** (mode relay script): script engine memakai setting OBS (encoder/bitrate/preset/resolusi) sesuai profil/setting OBS, tanpa override hardcode.
- **Izin baterai**: saat awal buka aplikasi diminta pengecualian optimasi baterai agar relay stabil.
- **Statistik kecepatan internet realtime** di tab Relay (download/upload).
- **Icon platform otomatis** untuk tujuan RTMP (YouTube, TikTok, Twitch, Kick, Facebook, Shopee, dll).
- **Toggle tujuan ON/OFF** tanpa menghapus URL dari list.

## Arsitektur

```
PC (OBS scene/source + obs_engine.py/libobs)
  -- RTMP transport ringan ke HP -->  HP: Relay Live HP (encode di HP)
  -- RTMP tee multi-tujuan --------->  YouTube / TikTok / Shopee / Twitch / dll
```

- PC menyiapkan scene/game capture (OBS/libobs). 
- HP menerima RTMP lokal dan melakukan encode + push ke platform.

## Instalasi

### 1) Instal aplikasi di HP (Android arm64)

1. Download APK dari halaman **Releases**: https://github.com/p3yx/relay-live-hp/releases
2. Install APK di HP (izinkan install dari sumber luar jika diminta).
3. Buka aplikasi **Relay Live HP**.
4. Saat pertama buka, izinkan:
   - **Notifikasi** (untuk foreground service)
   - **Abaikan optimasi baterai** (agar relay tidak dimatikan sistem)

### 2) Siapkan PC

Syarat di PC:
- OBS Studio terpasang (DLL/plugin OBS dipakai oleh `obs_engine.py`).
- Python 3 terpasang.
- ADB/platform-tools (opsional, untuk deteksi IP HP via USB/TCP).
- PC dan HP satu jaringan (WiFi/LAN yang sama) untuk mode relay.

File script PC ada di folder `desktop/`:
- `relay_gui.py` + `RelayLiveGUI.bat` (**panel GUI PC** — disarankan, lihat di bawah)
- `engine_control.py` (server kontrol engine, port 8770)
- `obs_engine.py` (engine OBS/libobs)
- `start-relay.bat` / `stop-relay.bat` / `engine-control.bat`

## Cara Pakai

### A. Pakai Panel GUI PC (disarankan — tanpa script)

Jalankan `desktop\RelayLiveGUI.bat`, atau pakai **`RelayLiveHP.exe`** (ikon selaras ikon aplikasi HP; sudah minta Administrator lewat manifest UAC). EXE dibangun dari `relay_gui.py` dengan `desktop\build-exe.bat` (PyInstaller, onefile — hasil `desktop\dist\RelayLiveHP.exe`, tidak ikut repo).
Semua kontrol engine & relay ada di satu jendela:

1. **Kartu status di atas** — Engine Control (8770), Engine OBS, Relay HP (8768), update otomatis.
2. **Tab Engine PC** — pilih mode `Relay ke HP` / `Direct ke platform`, isi IP HP, stream key lokal (`streampx`), scene/profile/collection OBS (dibaca otomatis dari config OBS). Urutan: **Jalankan Engine Control → Jalankan Engine**.
3. **Tab Relay HP** — Deteksi HP (atau isi IP manual), **Mulai/Hentikan Relay**, atur encoder/scale/fps/bitrate/preset lalu **Terapkan Setting ke HP**, tambah/hapus tujuan RTMP.
4. **Tab Detail HP & PC** — HP terhubung (model, Android, baterai, respon ms via ADB, URL PC, encoder, output, uptime, tujuan aktif) dan info PC (nama, IP LAN, hak akses, PID/mode/argumen engine, scene & profil aktif).
5. **Tab Log** — log engine (`engine.log`) dan log relay HP, auto-refresh.

Setting panel tersimpan otomatis di `relay_gui.json` (tidak ikut repo). Setting encode tetap mengikuti OBS — panel hanya mengatur tujuan/routing dan setting encode di HP.

### B. Pakai dari aplikasi HP

1. **Jalankan engine control di PC**
   - Jalankan `desktop\engine-control.bat` (disarankan **Run as Administrator** untuk Game Capture).
   - Pastikan port 8770 aktif: buka `http://127.0.0.1:8770/status`.

2. **Buka app Relay Live HP di HP**
   - Cek IP HP muncul di aplikasi.
   - Pastikan HP dan PC satu jaringan.

3. **Tambah tujuan streaming**
   - Buka tab **TUJUAN**.
   - Tambah URL RTMP lengkap (contoh): `rtmp://a.rtmp.youtube.com/live2/STREAM_KEY`
   - Bisa pakai tombol paste/clipboard.
   - Toggle ON/OFF untuk mengaktifkan/nonaktifkan tujuan tanpa menghapus.

4. **Atur setting (opsional)**
   - Tab **SETTING**:
     - Encoder: `AUTO` / `MEDIACODEC` (GPU HP) / `LIBX264` (CPU)
     - Mode: `ENCODE` / `COPY`
     - Skala/FPS/Bitrate/Preset sesuai kebutuhan
     - Filter Video tampil saat encoder CPU (libx264); disembunyikan saat GPU (mediacodec)
   - Default stream key lokal PC->HP: `streampx` (port 1935)

5. **Jalankan engine PC dari HP**
   - Di tab Relay, tekan tombol **Jalankan Engine - Encode di HP**.
   - App akan memanggil engine control PC (`/start`) dengan key/parameter.

6. **Mulai relay**
   - Tekan **START/MULAI RELAY** di app.
   - Status akan berubah dari `menunggu PC` menjadi aktif saat stream dari PC masuk.

7. **Stop**
   - Stop relay dari app.
   - Stop engine PC dari app atau jalankan `desktop\stop-relay.bat`.

### C. Pakai manual via browser/API HP (debug)

Server kontrol HP: `http://<IP-HP>:8768/`

Contoh:
- Status: `http://<IP-HP>:8768/status.json`
- Log: `http://<IP-HP>:8768/log.txt`
- Start: `POST /start`
- Stop: `POST /stop`
- Tambah tujuan: `/add?url=rtmp://...`
- Clear: `/clear`
- Config: `/config?encoder=auto&bitrate=6000&fps=30&scale=1080v`

### D. Pakai script desktop (alternatif)

- `start-relay.bat` : start engine control (background) + cek status relay HP.
- `engine-control.bat` : jalankan server kontrol engine PC (port 8770).
- `stop-relay.bat` : stop engine.
- `relay_phone.py` : kontrol relay HP dari PC (`status/start/stop/add/remove/config/log`).

## Catatan Penting

- **PC & HP harus satu jaringan**.
- Jika tombol START di HP tidak bisa jalan, pastikan:
  1. Engine PC sudah running (`http://127.0.0.1:8770/status`)
  2. Ada URL tujuan aktif di tab TUJUAN
  3. Stream key lokal HP sama dengan yang dipakai engine (`streampx` default)
- **OBS setting**: script engine mengikuti setting OBS (encoder/bitrate/preset/resolusi) secara default (tanpa override hardcode).
- Untuk performa, relay biner (mediacodec) di HP biasanya paling ringan.

## Build Android

Syarat: JDK 17 + Android SDK 35.

```powershell
cd relay-live-hp
. "D:\apk tools\toolchain\env.ps1"   # sesuaikan path toolchain kamu
$env:RELAY_KEYSTORE = "D:\path\debug.keystore"  # keystore tidak ikut repo
.\gradlew.bat assembleDebug
# APK debug: app\build\outputs\apk\debug\app-debug.apk
```

Build release:

```powershell
.\gradlew.bat assembleRelease
# APK: app\build\outputs\apk\release\app-release.apk
```

## Keamanan & Privasi

- Stream key platform disimpan lokal di HP (SharedPreferences) dan/atau profil OBS di PC — **tidak disimpan di repo**.
- Server kontrol (HP 8768, PC 8770) untuk LAN lokal; jangan expose ke internet publik.
- Keystore tidak ikut repo.

## Lisensi

Proyek personal oleh PeyxDev. Aplikasi memakai FFmpegKit varian **full-gpl** (GPLv3) — patuhi ketentuan GPL bila mendistribusikan ulang.
