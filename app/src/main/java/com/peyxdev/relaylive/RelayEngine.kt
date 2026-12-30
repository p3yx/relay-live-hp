package com.peyxdev.relaylive

import android.content.Context
import android.content.SharedPreferences
import com.arthenica.ffmpegkit.FFmpegKit
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONArray
import java.net.Inet4Address
import java.net.NetworkInterface

/**
 * Konfigurasi relay — padanan persis dari ~/.relay_live.conf pada relay.sh
 * versi Termux (MODE, ENCODER, SCALE, FPS, BITRATE, PRESET, LOCAL_PORT,
 * LOCAL_KEY, LOG_MODE, URLS).
 */
data class RelayConfig(
    val mode: String = "encode",          // "encode" | "copy"
    val encoder: String = "auto",         // "auto" | "libx264" | "mediacodec"
    val scale: String = "1080v",          // asli | 1080v | 1080h | 720v | 720h
    val fps: Int = 60,
    val bitrate: Int = 6500,              // kbps
    val preset: String = "veryfast",      // veryfast | superfast | ultrafast
    val localPort: Int = 1935,
    val localKey: String = "streampx",
    val logMode: String = "info",         // "info" | "warning"
    val hwaccel: Boolean = false,         // decode hardware (mediacodec) bila encode
    val backend: String = "binary",       // "binary" (standalone di APK) | "ffmpegkit"; "termux" lama dinormalisasi
    val urls: List<String> = emptyList(),
    val disabled: List<String> = emptyList(),
    val filter: String = "bilinear",      // lanczos | bilinear | sharpen | sharpen2 | denoise | off
) {
    /** URL yang benar-benar aktif (dijalankan ke output). */
    val activeUrls: List<String>
        get() = urls.filter { it !in disabled }

    fun pcUrl(ip: String) = "rtmp://$ip:$localPort/live/$localKey"

    fun scaleLabel() = when (scale) {
        "1080v" -> "1080x1920 (Vertikal 1080p)"
        "1080h" -> "1920x1080 (Horizontal 1080p)"
        "720v" -> "720x1280 (Vertikal 720p)"
        "720h" -> "1280x720 (Horizontal 720p)"
        else -> "Asli (Ikut PC)"
    }

    fun filterLabel() = when (filter) {
        "lanczos" -> "Lanczos (tajam, CPU lebih)"
        "bilinear" -> "Bilinear (default, seimbang)"
        "sharpen" -> "Lanczos + Sharpen ringan"
        "sharpen2" -> "Lanczos + Sharpen kuat"
        "denoise" -> "Denoise ringan + Sharpen"
        "off" -> "Off (tanpa filter)"
        else -> "Bilinear"
    }
}

/** Nilai lama "termux" dan kosong sama-sama berarti binary standalone. */
fun normalizeBackend(raw: String?): String = when (raw) {
    "ffmpegkit" -> "ffmpegkit"
    else -> "binary"
}

fun loadConfig(prefs: SharedPreferences): RelayConfig {
    val urls = mutableListOf<String>()
    val disabled = mutableListOf<String>()
    try {
        val arr = JSONArray(prefs.getString("urls", "[]") ?: "[]")
        for (i in 0 until arr.length()) urls.add(arr.optString(i))
    } catch (e: Exception) {
    }
    try {
        val arr = JSONArray(prefs.getString("disabled", "[]") ?: "[]")
        for (i in 0 until arr.length()) disabled.add(arr.optString(i))
    } catch (e: Exception) {
    }
    val filter = prefs.getString("filter", "bilinear") ?: "bilinear"
    return RelayConfig(
        mode = prefs.getString("mode", "encode") ?: "encode",
        encoder = prefs.getString("encoder", "auto") ?: "auto",
        scale = prefs.getString("scale", "1080v") ?: "1080v",
        fps = prefs.getInt("fps", 60),
        bitrate = prefs.getInt("bitrate", 6500),
        preset = prefs.getString("preset", "veryfast") ?: "veryfast",
        localPort = prefs.getInt("port", 1935),
        localKey = prefs.getString("localKey", "streampx") ?: "streampx",
        logMode = prefs.getString("logMode", "info") ?: "info",
        hwaccel = prefs.getBoolean("hwaccel", false),
        backend = normalizeBackend(prefs.getString("backend", null)),
        urls = urls.filter { it.isNotBlank() },
        disabled = disabled.filter { it.isNotBlank() },
        filter = filter,
    )
}

fun saveConfig(prefs: SharedPreferences, cfg: RelayConfig) {
    val arr = JSONArray()
    cfg.urls.forEach { arr.put(it) }
    val disArr = JSONArray()
    cfg.disabled.forEach { disArr.put(it) }
    prefs.edit()
        .putString("mode", cfg.mode)
        .putString("encoder", cfg.encoder)
        .putString("scale", cfg.scale)
        .putInt("fps", cfg.fps)
        .putInt("bitrate", cfg.bitrate)
        .putString("preset", cfg.preset)
        .putInt("port", cfg.localPort)
        .putString("localKey", cfg.localKey)
        .putString("logMode", cfg.logMode)
        .putBoolean("hwaccel", cfg.hwaccel)
        .putString("backend", cfg.backend)
        .putString("urls", arr.toString())
        .putString("disabled", disArr.toString())
        .putString("filter", cfg.filter)
        .apply()
}

enum class LogLevel { INFO, OK, WARN, ERROR, STREAM }

data class LogEntry(val text: String, val level: LogLevel)

/** Status hidup relay yang dibaca UI (dan server kontrol HTTP). */
object RelayState {
    @Volatile var running = false
    @Volatile var waitingForPc = true
    @Volatile var activeEncoder = "libx264"
    @Volatile var hasMediacodec = false
    @Volatile var hasLibx264 = false
    @Volatile var encodersChecked = false
    @Volatile var lastExitCode: Int? = null
    @Volatile var startedAt: Long = 0L
    @Volatile var statsLine = ""

    val logs = MutableStateFlow<List<LogEntry>>(emptyList())
    private val lock = Any()
    private val ring = ArrayDeque<LogEntry>()

    fun classify(line: String): LogLevel {
        val l = line.lowercase()
        return when {
            l.contains("error") || l.contains("gagal") || l.contains("failed") ||
                l.contains("cannot") || l.contains("i/o error") ||
                l.contains("broken pipe") || l.contains("permission denied") ||
                l.contains("invalid argument") || l.contains("connection refused") ||
                l.contains("connection reset") -> LogLevel.ERROR
            l.contains("warning") || l.contains("peringatan") -> LogLevel.WARN
            line.startsWith("Input #") || line.startsWith("Output #") ||
                line.contains("Stream #") || line.contains("Stream:") -> LogLevel.STREAM
            l.contains("berhasil") || l.contains("successful") ||
                l.contains("terhubung") || l.contains("siap") ||
                line.contains("OK") -> LogLevel.OK
            else -> LogLevel.INFO
        }
    }

    fun addLog(raw: String) {
        // Pecah \r dan \n: baris progress ffmpeg sering terpotong \r sehingga
        // tampil berantakan — setiap fragmen menjadi satu baris log bersih.
        for (part in raw.split('\r', '\n')) {
            val clean = part.trim()
            if (clean.isBlank()) continue
            // Baris statistik frame=... masuk ke statsLine saja.
            if (clean.startsWith("frame=")) continue
            val entry = LogEntry(clean, classify(clean))
            synchronized(lock) {
                ring.addLast(entry)
                while (ring.size > 500) ring.removeFirst()
                logs.value = ring.toList()
            }
        }
    }

    fun clearLog() {
        synchronized(lock) {
            ring.clear()
            logs.value = emptyList()
        }
    }
}

object RelayEngine {

    /** Padanan get_hp_ip() di script: IP LAN utama HP untuk URL PC. */
    fun getHpIp(): String {
        var fallback = ""
        try {
            val ifaces = NetworkInterface.getNetworkInterfaces().toList()
                .sortedBy { if (it.name.startsWith("wlan")) 0 else 1 }
            for (iface in ifaces) {
                if (!iface.isUp || iface.isLoopback || iface.isVirtual) continue
                for (addr in iface.inetAddresses) {
                    if (addr !is Inet4Address || addr.isLoopbackAddress) continue
                    val ip = addr.hostAddress ?: continue
                    if (ip.startsWith("192.168.") || ip.startsWith("10.") ||
                        ip.matches(Regex("172\\.(1[6-9]|2[0-9]|3[0-1])\\..*"))
                    ) {
                        if (iface.name.startsWith("wlan")) return ip
                        if (fallback.isEmpty()) fallback = ip
                    }
                }
            }
        } catch (e: Exception) {
        }
        return fallback.ifEmpty { "IP_HP" }
    }

    /** Padanan has_hw_encode(): cek encoder di binary ffmpeg native. */
    fun detectEncoders() {
        if (RelayState.encodersChecked) return
        RelayState.encodersChecked = true
        try {
            val session = FFmpegKit.execute("-hide_banner -loglevel error -encoders")
            val out = (session.output ?: "") + "\n" + try {
                session.allLogs.joinToString("\n") { it.message }
            } catch (e: Throwable) {
                ""
            }
            RelayState.hasMediacodec = out.contains("h264_mediacodec")
            RelayState.hasLibx264 = out.contains("libx264")
            RelayState.addLog(
                "Encoder tersedia: mediacodec=${RelayState.hasMediacodec} " +
                    "libx264=${RelayState.hasLibx264}"
            )
        } catch (e: Throwable) {
            // NoClassDefFoundError dll adalah Error, bukan Exception — jangan
            // sampai thread ini mematikan proses.
            RelayState.hasMediacodec = false
            RelayState.hasLibx264 = false
            RelayState.addLog("Gagal cek encoder: ${e.message}")
        }
    }

    /** Backend binary standalone (termasuk nilai lama "termux"). */
    fun isBinaryBackend(cfg: RelayConfig): Boolean =
        cfg.backend == "binary" || cfg.backend == "termux"

    /** Padanan get_active_encoder() di script. Backend binary selalu punya
     * mediacodec (ffmpeg standalone), tidak bergantung deteksi FFmpegKit. */
    fun activeEncoder(cfg: RelayConfig): String = "copy"

    fun infoLine(cfg: RelayConfig, activeEnc: String): String =
        "[HP] Relay COPY/REMUX (tanpa encode) - kualitas ikut sumber PC"

    /**
     * Bangun argumen ffmpeg yang sama seperti run_relay() di script:
     * listen RTMP lokal, lalu tee FLV ke semua URL tujuan.
     */
    fun buildArgs(cfg: RelayConfig, activeEnc: String): Array<String> {
        // Relay murni: copy/remux TANPA encode. Resolusi/fps/bitrate ikut sumber PC.
        val encodeArgs: List<String> = listOf("-c:v", "copy", "-c:a", "copy")

        val dests = cfg.activeUrls
        val opsi = if (dests.size > 1) "f=flv:onfail=ignore" else "f=flv"
        val tujuan = dests.joinToString("|") { "[$opsi]$it" }

        val args = mutableListOf(
            "-hide_banner",
            "-loglevel", cfg.logMode,
            "-stats",
            "-fflags", "+genpts",
        )
        args.addAll(
            listOf(
                "-f", "flv",
                "-listen", "1",
                "-i", "rtmp://0.0.0.0:${cfg.localPort}/live/${cfg.localKey}",
                "-map", "0:v",
                "-map", "0:a",
            )
        )
        args.addAll(encodeArgs)
        args.addAll(listOf("-max_muxing_queue_size", "1024", "-f", "tee", tujuan))
        return args.toTypedArray()
    }
}
