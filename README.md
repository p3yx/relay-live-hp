# Relay Live HP

Aplikasi Android native untuk **relay live PC -> HP -> platform**. HP menerima stream dari PC (OBS/`obs_engine.py`), lalu **meneruskannya apa adanya (relay copy/remux, tanpa encode di HP)** ke banyak platform (TikTok, YouTube, Shopee, Twitch, Kick, Facebook, RTMP custom) sekaligus.

Repo: https://github.com/p3yx/relay-live-hp

## Fitur utama

- **Relay murni tanpa encode**: stream diteruskan apa adanya (`copy`) ke semua tujuan; resolusi/FPS/bitrate mengikuti sumber PC/OBS. Backend `BINARY` (ffmpeg standalone di dalam APK, tanpa Termux).
- **Multi tujuan**: satu stream dari PC bisa dipush ke banyak URL RTMP sekaligus.
- **Kontrol dari HP**: tab Relay / Tujuan / Setting.
- **Engine PC dari HP**: aplikasi bisa menjalankan `obs_engine.py` di PC lewat `engine_control.py` (port 8770).
- **Server kontrol HTTP** di HP (port 8768): status/log/start/stop/add/remove/config.
- **Setting mengikuti OBS** (mode relay script): script engine memakai setting OBS (encoder/bitrate/preset/resolusi) sesuai profil/setting OBS, tanpa override hardcode.
- **Izin baterai**: saat awal buka aplikasi diminta pengecualian optimasi baterai agar relay stabil.
- **Statistik kecepatan internet realtime** di tab Relay (download/upload).
- **Icon platform otomatis** untuk tujuan RTMP (YouTube, TikTok, Twitch, Kick, Facebook, Shopee, dll).
- **Toggle tujuan ON/OFF** tanpa menghapus URL dari list.
- **Panel GUI PC (`RelayLiveHP.exe`)** — kelola engine, relay HP, tujuan, detail HP/PC, dan log dari satu jendela (tanpa script). Ikon panel selaras dengan ikon aplikasi HP.

## Arsitektur

```
PC (OBS scene/source + obs_engine.py/libobs)
  -- RTMP dari PC -->  HP: Relay Live HP (relay copy, tanpa encode)
  -- RTMP tee multi-tujuan --------->  YouTube / TikTok / Shopee / Twitch / dll
```

- PC menyiapkan scene/game capture (OBS/libobs). 
- HP menerima RTMP lokal lalu meneruskannya (copy) ke platform.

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
- Python 3 terpasang (hanya perlu bila menjalankan panel dari script; **tidak perlu bila memakai `RelayLiveHP.exe`**).
- ADB/platform-tools (opsional, untuk deteksi IP HP via USB/TCP serta detail model/baterai HP di panel).
- PC dan HP satu jaringan (WiFi/LAN yang sama) untuk mode relay.

**Cara paling mudah (installer setup — untuk PC baru):**

1. Download **`RelayLiveHP-Setup.exe`** dari halaman **Releases**: https://github.com/p3yx/relay-live-hp/releases
2. Jalankan setup → pilih folder tujuan (default `%LOCALAPPDATA%\Programs\RelayLiveHP`) → klik **Pasang**.
3. Setup mengekstrak panel + script engine, membuat pintasan Desktop/Start Menu, dan mendaftarkan uninstall (Settings > Apps / pintasan Uninstall di Start Menu).
4. Buka pintasan **Relay Live HP** di desktop → klik **Yes** pada UAC Administrator (Game Capture).
5. OBS Studio tetap harus terpasang terpisah di PC.

**Alternatif (tanpa install, portable):**

1. Download **`RelayLiveHP.exe`** dari Releases.
2. Taruh EXE di folder yang sama dengan `engine_control.py` dan `obs_engine.py` (panel mencari kedua file itu di foldernya sendiri). Cara praktis: clone repo lalu jalankan EXE dari folder `desktop\`.
3. Dobel-klik EXE → klik **Yes** pada dialog Administrator.

File PC di folder `desktop/`:
- `relay_gui.py` + `RelayLiveGUI.bat` (**panel GUI PC** — disarankan, lihat di bawah)
- `RelayLiveHP.exe` (versi EXE panel, dari Releases / hasil `build-exe.bat`)
- `engine_control.py` (server kontrol engine, port 8770)
- `obs_engine.py` (engine OBS/libobs)
- `relay_icon.png` / `relay_icon.ico` (ikon panel, selaras ikon aplikasi HP)
- `start-relay.bat` / `stop-relay.bat` / `engine-control.bat`

## Cara Pakai

### A. Pakai Panel GUI PC / EXE (disarankan — tanpa script)

Jalankan **`RelayLiveHP.exe`** (dari Releases), atau `desktop\RelayLiveGUI.bat` / `python relay_gui.py`. EXE dibangun dari `relay_gui.py` dengan `desktop\build-exe.bat` (PyInstaller, onefile — hasil `desktop\dist\RelayLiveHP.exe`, tidak ikut repo). Ikon EXE selaras dengan ikon aplikasi HP.

**Alur live lengkap dari panel:**

1. **Siapkan HP dulu** — buka aplikasi Relay Live HP di HP, tab **TUJUAN** tambahkan URL RTMP platform, dan pastikan PC & HP satu WiFi/LAN.
2. **Buka panel** — dobel-klik `RelayLiveHP.exe`, klik **Yes** pada UAC Administrator. Kartu status di atas menunjukkan Engine Control (8770), Engine OBS, dan Relay HP (8768), terupdate otomatis.
3. **Tab Relay HP → Deteksi HP** (atau isi IP HP manual). URL PC tampil setelah HP terjangkau. Tambah/hapus tujuan RTMP bisa juga dari sini (relay di HP tanpa setting encode).
4. **Tab Engine PC** — pilih mode `Relay ke HP` (diteruskan HP ke platform) atau `Direct ke platform` (profil OBS). Scene/profile/collection OBS dibaca otomatis (kosongkan = default OBS). Stream key lokal default `streampx` (harus sama dengan HP).
5. **Jalankan Engine** (mode Relay otomatis menyalakan Engine Control 8770 bila belum jalan; mode **Direct** jalan langsung dari panel **tanpa Engine Control**). Ada tombol **⟳ Restart Engine** untuk mengulang engine dengan cepat, dan tombol Start/Stop masing-masing satu toggle yang mengikuti status.
6. **Pantau** — kartu status berubah menjadi LIVE saat stream PC masuk; tab **Detail HP & PC** menampilkan model/Android/baterai/respon HP (via ADB), URL PC, uptime, tujuan aktif, serta PID/mode/scene engine. Tab **Log** untuk log engine & relay.
7. **Berhenti** — tombol toggle yang sama berubah jadi **Hentikan Engine** / **Hentikan Relay** saat berjalan; tekan untuk berhenti (atau tombol STOP di aplikasi HP).

Setting panel tersimpan otomatis di `relay_gui.json` (tidak ikut repo). Kualitas stream mengikuti setting OBS/engine di PC; panel hanya mengatur tujuan/routing.
- **Overlay browser disatukan otomatis**: `obs_engine.py` membaca posisi/ukuran browser source yang visible dari file scene OBS asli, lalu merender semuanya dalam **satu** browser source (`Overlay Gabungan`) lewat proxy lokal `127.0.0.1:8781`. File scene OBS tidak diubah — pindah/ubah widget di OBS, posisinya ikut otomatis. Juga melepas `X-Frame-Options` (SAMEORIGIN) dan link `manifest.json` Sociabuzz agar warning log hilang.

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

4. **Setting di HP**
   - Tidak ada setting encode di HP (relay copy). Atur resolusi/FPS/bitrate/preset di OBS/engine PC.
   - Tab **SETTING** hanya berisi koneksi PC->HP (port lokal & stream key, default `streampx` port 1935).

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

## Catatan Penting & Troubleshooting

- **PC & HP harus satu jaringan**.
- Jika tombol START di HP tidak bisa jalan, pastikan:
  1. Engine PC sudah running (`http://127.0.0.1:8770/status`)
  2. Ada URL tujuan aktif di tab TUJUAN
  3. Stream key lokal HP sama dengan yang dipakai engine (`streampx` default)
- **OBS setting**: script engine mengikuti setting OBS (encoder/bitrate/preset/resolusi) secara default (tanpa override hardcode).
- Untuk performa, relay biner (mediacodec) di HP biasanya paling ringan.
- **Panel EXE**: bila muncul “engine_control.py tidak ditemukan”, EXE harus berada di folder yang sama dengan `engine_control.py` + `obs_engine.py`. Bila Game Capture hitam, pastikan panel berjalan sebagai Administrator (klik Yes saat UAC).
- **Detail model/baterai HP kosong**: info itu dibaca lewat ADB — sambungkan HP via USB/wireless debugging, atau abaikan (status relay tetap terbaca lewat HTTP 8768).
- **HP tidak terjangkau di panel**: isi IP HP manual di tab Relay HP, buka aplikasi Relay Live HP dulu, dan cek firewall Windows untuk port 8770 (PC) / 8768 & 1935 (HP).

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

## Build Panel PC (EXE) & Installer Setup

Syarat: Python 3 + PyInstaller (`pip install pyinstaller`).

```powershell
cd desktop
.\build-exe.bat      # hanya RelayLiveHP.exe
.\build-setup.bat    # RelayLiveHP.exe + payload.zip + RelayLiveHP-Setup.exe
# Hasil: desktop\dist\RelayLiveHP.exe dan desktop\dist\RelayLiveHP-Setup.exe
```

- `RelayLiveHP.exe` — panel portable (jalankan dari folder yang berisi `engine_control.py` + `obs_engine.py`).
- `RelayLiveHP-Setup.exe` — installer untuk PC baru (mengekstrak panel+engine, membuat pintasan, daftar uninstall). Uninstall: Settings > Apps atau `Uninstall.exe --uninstall`.

## Keamanan & Privasi

- Stream key platform disimpan lokal di HP (SharedPreferences) dan/atau profil OBS di PC — **tidak disimpan di repo**.
- Server kontrol (HP 8768, PC 8770) untuk LAN lokal; jangan expose ke internet publik.
- Keystore tidak ikut repo.

## Lisensi

Proyek personal oleh PeyxDev. Aplikasi memakai FFmpegKit varian **full-gpl** (GPLv3) — patuhi ketentuan GPL bila mendistribusikan ulang.
