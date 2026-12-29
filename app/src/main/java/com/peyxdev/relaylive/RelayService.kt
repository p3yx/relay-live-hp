package com.peyxdev.relaylive

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import com.arthenica.ffmpegkit.FFmpegKit
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CountDownLatch
import kotlin.concurrent.thread

/**
 * Service relay native (pengganti Termux + relay.sh):
 * - menjalankan loop ffmpeg `-listen 1` -> tee ke semua URL tujuan,
 * - menahan wake-lock + wifi-lock selama relay berjalan (padanan
 *   termux-wake-lock),
 * - menyediakan server kontrol HTTP kecil di port 8768 supaya relay bisa
 *   di-start/stop/dicek dari browser HP lain atau script di desktop PC.
 */
class RelayService : Service() {

    companion object {
        const val ACTION_CONTROL = "com.peyxdev.relaylive.CONTROL"
        const val ACTION_START = "com.peyxdev.relaylive.START"
        const val ACTION_STOP = "com.peyxdev.relaylive.STOP"
        const val CONTROL_PORT = 8768
        private const val CHANNEL_ID = "relay_live"
        private const val NOTIF_ID = 1001
    }

    @Volatile private var loopRunning = false
    @Volatile private var sessionId: Long = -1L
    @Volatile private var httpRunning = false

    private var wakeLock: PowerManager.WakeLock? = null
    private var wifiLock: WifiManager.WifiLock? = null
    private var httpSocket: ServerSocket? = null
    private var loopThread: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> {
                startForegroundNotif("Relay mulai...")
                startHttpServerOnce()
                startLoop()
            }
            ACTION_STOP -> {
                stopLoop()
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
            else -> {
                // Jangan tampilkan notif saat app dibuka / kontrol saja.
                startHttpServerOnce()
                if (loopRunning) {
                    startForegroundNotif("Relay berjalan")
                    startLoop()
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        stopLoop()
        httpRunning = false
        try {
            httpSocket?.close()
        } catch (e: Exception) {
        }
        releaseLocks()
        super.onDestroy()
    }

    // ------------------------------------------------------------- foreground

    private fun startForegroundNotif(text: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                CHANNEL_ID, "Relay Live", NotificationManager.IMPORTANCE_LOW
            )
            nm.createNotificationChannel(ch)
        }
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notif: Notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_stream)
            .setContentTitle("Relay Live HP")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
            )
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    private fun updateNotif(text: String) {
        try {
            startForegroundNotif(text)
        } catch (e: Exception) {
        }
    }

    // ------------------------------------------------------------------ locks

    private fun acquireLocks() {
        try {
            val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(
                PowerManager.PARTIAL_WAKE_LOCK, "RelayLive::WakeLock"
            ).apply {
                setReferenceCounted(false)
                acquire(4 * 60 * 60 * 1000L)
            }
        } catch (e: Exception) {
        }
        try {
            @Suppress("DEPRECATION")
            val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            wifiLock = wm.createWifiLock(
                WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "RelayLive::WifiLock"
            ).apply {
                setReferenceCounted(false)
                acquire()
            }
        } catch (e: Exception) {
        }
    }

    private fun releaseLocks() {
        try {
            wakeLock?.takeIf { it.isHeld }?.release()
        } catch (e: Exception) {
        }
        wakeLock = null
        try {
            wifiLock?.takeIf { it.isHeld }?.release()
        } catch (e: Exception) {
        }
        wifiLock = null
    }

    // ------------------------------------------------------------------- loop

    @Synchronized
    private fun startLoop() {
        if (loopRunning) {
            // Rekonsiliasi state jika thread masih hidup tapi UI/state sempat desync.
            RelayState.running = true
            if (RelayState.startedAt <= 0L) RelayState.startedAt = System.currentTimeMillis()
            updateNotif(if (RelayState.waitingForPc) "Relay berjalan - menunggu PC" else "Relay live")
            return
        }
        val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
        val cfg0 = loadConfig(prefs)
        if (cfg0.activeUrls.isEmpty()) {
            RelayState.addLog("[!] Belum ada URL RTMP tujuan. Tambahkan dulu lewat menu TUJUAN.")
            return
        }
        loopRunning = true
        RelayState.running = true
        RelayState.waitingForPc = true
        RelayState.startedAt = System.currentTimeMillis()
        acquireLocks()
        updateNotif("Relay berjalan - menunggu PC")
        if (RelayEngine.isBinaryBackend(cfg0)) {
            startTermuxRelay(cfg0)
        } else {
            loopThread = thread(name = "relay-loop") { runLoop() }
        }
    }

    // ------------------------------------------------------- backend Termux
    // Binary ffmpeg (build Android/Termux) ditanam di APK (jniLibs) dan
    // dijalankan sebagai proses native langsung — pipeline mediacodec yang
    // sama seperti relay.sh manual di Termux, tanpa aplikasi Termux.
    // Binary diambil lewat scripts/download-termux-ffmpeg.py.

    @Volatile private var termuxProcess: Process? = null

    private fun startTermuxRelay(cfg: RelayConfig) {
        val activeEnc = RelayEngine.activeEncoder(cfg)
        RelayState.activeEncoder = activeEnc
        RelayState.statsLine = "Binary ffmpeg standalone — menunggu PC"
        val ip = RelayEngine.getHpIp()
        RelayState.addLog("Relay dijalankan via binary ffmpeg standalone (di dalam aplikasi).")
        RelayState.addLog("Server PC : ${cfg.pcUrl(ip)}")
        RelayState.addLog("Status    : ${RelayEngine.infoLine(cfg, activeEnc)}")
        RelayState.addLog("Tujuan    : ${cfg.activeUrls.size} platform")
        updateNotif("Relay binary berjalan — menunggu PC")
        loopThread = thread(name = "relay-termux") { runTermuxLoop() }
    }

    private fun runTermuxLoop() {
        val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
        // Binary dinamai .so agar ikut ter-package AGP ke nativeLibraryDir.
        val ffmpegFile = java.io.File(applicationInfo.nativeLibraryDir, "libtermuxffmpeg.so")
        while (loopRunning) {
            val cfg = loadConfig(prefs)
            if (cfg.activeUrls.isEmpty()) {
                RelayState.addLog("[!] Belum ada URL RTMP tujuan. Tambahkan dulu lewat menu TUJUAN.")
                break
            }
            val activeEnc = RelayEngine.activeEncoder(cfg)
            RelayState.activeEncoder = activeEnc
            // WARNING: waitingForPc sudah di-set di startTermuxRelay/startLoop.
            // Jangan di-set di sini agar tidak ter-reset setiap kali ffmpeg restart di while loop.
            RelayState.statsLine = ""
            if (!ffmpegFile.exists()) {
                RelayState.addLog(
                    "Binary ffmpeg tidak ditemukan di APK (nativeLibraryDir). " +
                        "Jalankan scripts/download-termux-ffmpeg.py lalu build ulang."
                )
                break
            }
            val pb = ProcessBuilder(
                listOf(ffmpegFile.absolutePath) +
                    RelayEngine.buildArgs(cfg, activeEnc).toList()
            )
            pb.redirectErrorStream(true)
            pb.directory(cacheDir)
            val env = pb.environment()
            val libDir = applicationInfo.nativeLibraryDir
            env["LD_LIBRARY_PATH"] = libDir + ":" + (env["LD_LIBRARY_PATH"] ?: "")
            env["PATH"] = libDir + ":/system/bin:/system/xbin"
            env["HOME"] = filesDir.absolutePath
            val proc = try {
                pb.start()
            } catch (e: Throwable) {
                RelayState.addLog("Gagal menjalankan ffmpeg binary: ${e.message}")
                break
            }
            termuxProcess = proc
            RelayState.addLog("Menunggu koneksi dari PC...")
            try {
                proc.inputStream.bufferedReader().forEachLine { line ->
                    if (line.startsWith("frame=")) {
                        val frameM = Regex("""frame=\s*(\d+)""").find(line)
                        val fpsM = Regex("""fps=\s*([0-9.]+)""").find(line)
                        val speedM = Regex("""speed=\s*([0-9.]+)x""").find(line)
                        if (frameM != null) {
                            RelayState.waitingForPc = false
                            RelayState.statsLine =
                                "Frame ${frameM.groupValues[1]} · " +
                                    "${fpsM?.groupValues?.get(1) ?: "?"} fps · " +
                                    "${speedM?.groupValues?.get(1) ?: "?"}x · Binary"
                        }
                    } else {
                        RelayState.addLog(line)
                    }
                }
            } catch (e: Throwable) {
                if (loopRunning) RelayState.addLog("Baca log ffmpeg gagal: ${e.message}")
            }
            val code = try {
                proc.waitFor()
            } catch (e: InterruptedException) {
                proc.destroy()
                break
            }
            termuxProcess = null
            RelayState.waitingForPc = true
            if (!loopRunning) break
            RelayState.addLog("[!] ffmpeg binary berhenti (kode $code), ulang 3 detik...")
            try {
                Thread.sleep(3000)
            } catch (e: InterruptedException) {
                break
            }
        }
        loopRunning = false
        RelayState.running = false
        RelayState.waitingForPc = true
        termuxProcess = null
        releaseLocks()
        updateNotif("Relay berhenti — kontrol siap")
    }

    private fun stopTermuxRelay(cfg: RelayConfig) {
        try {
            termuxProcess?.destroy()
        } catch (e: Throwable) {
        }
        RelayState.addLog("Relay binary standalone dihentikan.")
        loopRunning = false
        RelayState.running = false
        RelayState.waitingForPc = true
        RelayState.statsLine = ""
        releaseLocks()
        updateNotif("Relay berhenti — kontrol siap")
    }

    @Synchronized
    private fun stopLoop() {
        val prefs0 = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
        if (RelayEngine.isBinaryBackend(loadConfig(prefs0)) && loopRunning) {
            stopTermuxRelay(loadConfig(prefs0))
            return
        }
        if (!loopRunning) {
            RelayState.running = false
            return
        }
        loopRunning = false
        RelayState.addLog("Relay dihentikan.")
        try {
            if (sessionId >= 0) FFmpegKit.cancel(sessionId)
        } catch (e: Throwable) {
        }
        // thread loop akan keluar lewat latch/completion callback lalu
        // melepaskan lock; jaga-jaga bila thread macet saat sleep.
        loopThread?.interrupt()
    }

    private fun runLoop() {
        val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
        while (loopRunning) {
            val cfg = loadConfig(prefs)
            if (cfg.activeUrls.isEmpty()) {
                RelayState.addLog("[!] Belum ada URL RTMP tujuan. Tambahkan dulu lewat menu TUJUAN.")
                break
            }
            val activeEnc = RelayEngine.activeEncoder(cfg)
            RelayState.activeEncoder = activeEnc
            RelayState.waitingForPc = true
            RelayState.statsLine = ""
            val ip = RelayEngine.getHpIp()

            RelayState.addLog("=========================================")
            RelayState.addLog("           RELAY LIVE BERJALAN           ")
            RelayState.addLog("=========================================")
            RelayState.addLog("Server PC : rtmp://$ip:${cfg.localPort}/live")
            RelayState.addLog("StreamKey : ${cfg.localKey}")
            RelayState.addLog("URL Penuh : ${cfg.pcUrl(ip)}")
            RelayState.addLog("Status    : ${RelayEngine.infoLine(cfg, activeEnc)}")
            RelayState.addLog("Log Mode  : ${cfg.logMode.uppercase()} (cek baris Input #0 & Output #0)")
            RelayState.addLog("Tujuan    : ${cfg.activeUrls.size} platform")
            RelayState.addLog("Tekan HENTIKAN di aplikasi untuk berhenti.")
            RelayState.addLog("=========================================")
            RelayState.addLog("Menunggu koneksi dari PC...")
            updateNotif("Menunggu PC di ${cfg.pcUrl(ip)}")

            val latch = CountDownLatch(1)
            try {
                val session = FFmpegKit.executeWithArgumentsAsync(
                    RelayEngine.buildArgs(cfg, activeEnc),
                    { s ->
                        RelayState.lastExitCode = s.returnCode?.value
                        RelayState.waitingForPc = true
                        latch.countDown()
                    },
                    { log ->
                        RelayState.addLog(log.message ?: "")
                    },
                    { stats ->
                        RelayState.waitingForPc = false
                        // Bitrate/size/time dari statistik tee tidak bermakna
                        // (bitrate=-1, size=0, time acak) — tampilkan yang bersih saja.
                        val fpsTxt = String.format(java.util.Locale.US, "%.1f", stats.videoFps)
                        val speedTxt = String.format(java.util.Locale.US, "%.2f", stats.speed)
                        RelayState.statsLine =
                            "Frame ${stats.videoFrameNumber} · $fpsTxt fps · ${speedTxt}x"
                    },
                )
                sessionId = session.sessionId
                if (!loopRunning) {
                    try {
                        FFmpegKit.cancel(sessionId)
                    } catch (e: Throwable) {
                    }
                }
                latch.await()
            } catch (e: InterruptedException) {
                // stopLoop() meng-interrupt thread; keluar dari while.
                break
            } catch (e: Throwable) {
                RelayState.addLog("Error ffmpeg: ${e.message}")
                try {
                    Thread.sleep(2000)
                } catch (ie: InterruptedException) {
                    break
                }
                continue
            }

            if (!loopRunning) break
            RelayState.addLog("")
            RelayState.addLog("[!] FFmpeg berhenti (kode: ${RelayState.lastExitCode}).")
            RelayState.addLog("Gulir ke atas untuk melihat log Input #0, Output #0, atau error.")
            RelayState.addLog("Menunggu 3 detik untuk ulang...")
            try {
                Thread.sleep(3000)
            } catch (e: InterruptedException) {
                break
            }
        }

        loopRunning = false
        RelayState.running = false
        RelayState.waitingForPc = true
        sessionId = -1L
        releaseLocks()
        updateNotif("Relay berhenti — kontrol siap")
    }

    // ------------------------------------------------------------ HTTP kontrol

    private fun startHttpServerOnce() {
        if (httpRunning) return
        httpRunning = true
        thread(name = "relay-http") {
            try {
                val server = ServerSocket(CONTROL_PORT)
                httpSocket = server
                RelayState.addLog("Kontrol HTTP siap di http://${RelayEngine.getHpIp()}:$CONTROL_PORT/")
                while (httpRunning) {
                    try {
                        val client = server.accept()
                        thread(name = "relay-http-client") { handleHttp(client) }
                    } catch (e: Exception) {
                        if (httpRunning) RelayState.addLog("HTTP error: ${e.message}")
                    }
                }
            } catch (e: Exception) {
                httpRunning = false
                RelayState.addLog("Kontrol HTTP gagal jalan di port $CONTROL_PORT: ${e.message}")
            }
        }
    }

    private fun handleHttp(client: Socket) {
        try {
            val reader = BufferedReader(InputStreamReader(client.getInputStream(), "UTF-8"))
            val requestLine = reader.readLine() ?: run {
                client.close(); return
            }
            var contentLength = 0
            while (true) {
                val line = reader.readLine() ?: break
                if (line.isEmpty()) break
                val lower = line.lowercase()
                if (lower.startsWith("content-length:")) {
                    contentLength = line.substringAfter(':').trim().toIntOrNull() ?: 0
                }
            }
            if (contentLength > 0) {
                val buf = CharArray(contentLength)
                var read = 0
                while (read < contentLength) {
                    val n = reader.read(buf, read, contentLength - read)
                    if (n < 0) break
                    read += n
                }
            }

            val parts = requestLine.split(" ")
            val method = parts.getOrNull(0) ?: "GET"
            val target = parts.getOrNull(1) ?: "/"
            val path = target.substringBefore('?')
            val query = target.substringAfter('?', "")
            val params = query.split("&").mapNotNull {
                val i = it.indexOf('=')
                if (i < 0) null else it.substring(0, i) to
                    java.net.URLDecoder.decode(it.substring(i + 1), "UTF-8")
            }.toMap()

            when {
                path == "/status.json" -> respondJson(client, statusJson())
                path == "/log.txt" -> respond(
                    client, 200, "text/plain; charset=utf-8",
                    RelayState.logs.value.joinToString("\n") { it.text }
                )
                path == "/start" && method == "POST" -> {
                    startLoop()
                    respondRedirect(client)
                }
                path == "/stop" && method == "POST" -> {
                    stopLoop()
                    respondRedirect(client)
                }
                path == "/add" && (method == "POST" || method == "GET") -> {
                    val url = params["url"]?.trim().orEmpty()
                    if (url.contains("://")) {
                        val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
                        val cfg = loadConfig(prefs)
                        if (!cfg.activeUrls.contains(url) && !cfg.disabled.contains(url)) {
                            saveConfig(prefs, cfg.copy(urls = cfg.urls + url))
                            RelayState.addLog("Tujuan ditambah (HTTP): $url")
                        }
                        respondJson(client, statusJson())
                    } else {
                        respond(client, 400, "application/json; charset=utf-8",
                            "{\"ok\":false,\"error\":\"url wajib berisi ://\"}")
                    }
                }
                path == "/remove" && (method == "POST" || method == "GET") -> {
                    val url = params["url"]?.trim().orEmpty()
                    val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
                    val cfg = loadConfig(prefs)
                    saveConfig(prefs, cfg.copy(urls = cfg.activeUrls.filter { it != url },
                        disabled = cfg.disabled.filter { it != url }))
                    RelayState.addLog("Tujuan dihapus (HTTP): $url")
                    respondJson(client, statusJson())
                }
                path == "/clear" && (method == "POST" || method == "GET") -> {
                    val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
                    val cfg = loadConfig(prefs)
                    saveConfig(prefs, cfg.copy(urls = emptyList(), disabled = emptyList()))
                    RelayState.addLog("Semua tujuan dihapus (HTTP).")
                    respondJson(client, statusJson())
                }
                path == "/config" && (method == "POST" || method == "GET") -> {
                    val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
                    var cfg = loadConfig(prefs)
                    params["mode"]?.let { if (it == "copy" || it == "encode") cfg = cfg.copy(mode = it) }
                    params["encoder"]?.let {
                        if (it in listOf("auto", "libx264", "mediacodec")) cfg = cfg.copy(encoder = it)
                    }
                    params["scale"]?.let {
                        if (it in listOf("asli", "1080v", "1080h", "720v", "720h")) cfg = cfg.copy(scale = it)
                    }
                    params["fps"]?.toIntOrNull()?.let { if (it in 10..120) cfg = cfg.copy(fps = it) }
                    params["bitrate"]?.toIntOrNull()?.let { if (it in 200..30000) cfg = cfg.copy(bitrate = it) }
                    params["preset"]?.let {
                        if (it in listOf("veryfast", "superfast", "ultrafast")) cfg = cfg.copy(preset = it)
                    }
                    params["port"]?.toIntOrNull()?.let { if (it in 1024..65535) cfg = cfg.copy(localPort = it) }
                    params["key"]?.trim()?.takeIf { it.isNotEmpty() }?.let { cfg = cfg.copy(localKey = it) }
                    params["log"]?.let { if (it == "info" || it == "warning") cfg = cfg.copy(logMode = it) }
                    params["hwaccel"]?.let {
                        cfg = cfg.copy(hwaccel = it.lowercase() in listOf("1", "true", "on", "yes"))
                    }
                    params["backend"]?.let {
                        cfg = cfg.copy(backend = normalizeBackend(it))
                    }
                    saveConfig(prefs, cfg)
                    RelayState.addLog("Setting diubah (HTTP): $params")
                    respondJson(client, statusJson())
                }
                else -> respond(client, 200, "text/html; charset=utf-8", homeHtml())
            }
        } catch (e: Exception) {
            try {
                client.close()
            } catch (ignored: Exception) {
            }
        }
    }

    /** Encoder yang ditampilkan: aktual saat berjalan, hasil pilihan setting saat berhenti. */
    private fun shownEncoder(cfg: RelayConfig): String = when {
        RelayState.running -> RelayState.activeEncoder
        !RelayState.encodersChecked -> RelayState.activeEncoder
        else -> RelayEngine.activeEncoder(cfg)
    }

    private fun statusJson(): String {
        val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
        val cfg = loadConfig(prefs)
        val shownEnc = shownEncoder(cfg)
        val ip = RelayEngine.getHpIp()
        val uptime = if (RelayState.running && RelayState.startedAt > 0)
            (System.currentTimeMillis() - RelayState.startedAt) / 1000 else 0
        fun esc(s: String) = s.replace("\\", "\\\\").replace("\"", "\\\"")
        val urls = cfg.activeUrls.joinToString(",") { "\"${esc(it)}\"" }
        return "{" +
            "\"running\":${RelayState.running}," +
            "\"waiting_for_pc\":${RelayState.waitingForPc}," +
            "\"encoder\":\"$shownEnc\"," +
            "\"encoder_choice\":\"${cfg.encoder}\"," +
            "\"has_mediacodec\":${RelayState.hasMediacodec}," +
            "\"has_libx264\":${RelayState.hasLibx264}," +
            "\"hwaccel\":${cfg.hwaccel}," +
            "\"backend\":\"${cfg.backend}\"," +
            "\"mode\":\"${cfg.mode}\"," +
            "\"scale\":\"${cfg.scale}\"," +
            "\"fps\":${cfg.fps}," +
            "\"bitrate\":${cfg.bitrate}," +
            "\"preset\":\"${cfg.preset}\"," +
            "\"local_port\":${cfg.localPort}," +
            "\"local_key\":\"${esc(cfg.localKey)}\"," +
            "\"ip\":\"$ip\"," +
            "\"pc_url\":\"${cfg.pcUrl(ip)}\"," +
            "\"destinations\":[$urls]," +
            "\"uptime_sec\":$uptime," +
            "\"last_exit_code\":${RelayState.lastExitCode ?: "null"}," +
            "\"stats\":\"${esc(RelayState.statsLine)}\"" +
            "}"
    }

    private fun homeHtml(): String {
        val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
        val cfg = loadConfig(prefs)
        val shownEnc = shownEncoder(cfg)
        val ip = RelayEngine.getHpIp()
        val state = if (RelayState.running) {
            if (RelayState.waitingForPc) "BERJALAN — menunggu PC" else "LIVE — terhubung ke PC"
        } else {
            "BERHENTI"
        }
        val logs = RelayState.logs.value.takeLast(80)
            .joinToString("\n") { it.text.replace("&", "&amp;").replace("<", "&lt;") }
        return """
            <!doctype html><html><head><meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <meta http-equiv="refresh" content="5">
            <title>Relay Live HP — Kontrol</title>
            <style>body{background:#0B0E14;color:#F2F4F8;font-family:sans-serif;margin:16px}
            .card{background:#151B26;border:1px solid #2A3348;border-radius:12px;padding:14px;margin-bottom:12px}
            button{background:#E62117;color:#fff;border:0;border-radius:10px;padding:12px 18px;font-weight:bold;margin-right:8px}
            button.stop{background:#1E2635;border:1px solid #2A3348}
            pre{white-space:pre-wrap;font-size:11px;color:#8A94A6} a{color:#A6B56C}</style></head>
            <body><h2>Relay Live HP</h2>
            <div class="card">Status: <b>$state</b><br>
            URL PC: ${cfg.pcUrl(ip)}<br>
            Encoder: $shownEnc (${cfg.encoder}) |
            Mode: ${cfg.mode} | Skala: ${cfg.scaleLabel()} |
            ${cfg.fps} fps @ ${cfg.bitrate} kbps<br>
            Tujuan: ${cfg.activeUrls.size} URL<br>
            ${RelayState.statsLine}</div>
            <form method="post" action="/start" style="display:inline"><button type="submit">MULAI RELAY</button></form>
            <form method="post" action="/stop" style="display:inline"><button class="stop" type="submit">HENTIKAN</button></form>
            <p><a href="/log.txt">Log lengkap (log.txt)</a> · <a href="/status.json">status.json</a></p>
            <div class="card"><pre>$logs</pre></div>
            </body></html>
        """.trimIndent()
    }

    private fun respond(client: Socket, code: Int, type: String, body: String) {
        val bytes = body.toByteArray(Charsets.UTF_8)
        val head = "HTTP/1.1 $code OK\r\nContent-Type: $type\r\n" +
            "Content-Length: ${bytes.size}\r\nConnection: close\r\n\r\n"
        client.getOutputStream().write(head.toByteArray(Charsets.UTF_8))
        client.getOutputStream().write(bytes)
        client.getOutputStream().flush()
        client.close()
    }

    private fun respondJson(client: Socket, body: String) =
        respond(client, 200, "application/json; charset=utf-8", body)

    private fun respondRedirect(client: Socket) {
        val head = "HTTP/1.1 303 See Other\r\nLocation: /\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        client.getOutputStream().write(head.toByteArray(Charsets.UTF_8))
        client.getOutputStream().flush()
        client.close()
    }
}
