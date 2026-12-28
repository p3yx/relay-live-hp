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
    val localKey: String = "tes",
    val logMode: String = "info",         // "info" | "warning"
    val hwaccel: Boolean = false,         // decode hardware (mediacodec) bila encode
    val urls: List<String> = emptyList(),
) {
    fun pcUrl(ip: String) = "rtmp://$ip:$localPort/live/$localKey"

    fun scaleLabel() = when (scale) {
        "1080v" -> "1080x1920 (Vertikal 1080p)"
        "1080h" -> "1920x1080 (Horizontal 1080p)"
        "720v" -> "720x1280 (Vertikal 720p)"
        "720h" -> "1280x720 (Horizontal 720p)"
        else -> "Asli (Ikut PC)"
    }
}

fun loadConfig(prefs: SharedPreferences): RelayConfig {
    val urls = mutableListOf<String>()
    try {
        val arr = JSONArray(prefs.getString("urls", "[]") ?: "[]")
        for (i in 0 until arr.length()) urls.add(arr.optString(i))
    } catch (e: Exception) {
    }
    return RelayConfig(
        mode = prefs.getString("mode", "encode") ?: "encode",
        encoder = prefs.getString("encoder", "auto") ?: "auto",
        scale = prefs.getString("scale", "1080v") ?: "1080v",
        fps = prefs.getInt("fps", 60),
        bitrate = prefs.getInt("bitrate", 6500),
        preset = prefs.getString("preset", "veryfast") ?: "veryfast",
        localPort = prefs.getInt("port", 1935),
        localKey = prefs.getString("localKey", "tes") ?: "tes",
        logMode = prefs.getString("logMode", "info") ?: "info",
        hwaccel = prefs.getBoolean("hwaccel", false),
        urls = urls.filter { it.isNotBlank() },
    )
}

fun saveConfig(prefs: SharedPreferences, cfg: RelayConfig) {
    val arr = JSONArray()
    cfg.urls.forEach { arr.put(it) }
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
        .putString("urls", arr.toString())
        .apply()
}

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

    val logs = MutableStateFlow<List<String>>(emptyList())
    private val lock = Any()
    private val ring = ArrayDeque<String>()

    fun addLog(line: String) {
        val clean = line.trimEnd('\r', '\n')
        if (clean.isBlank()) return
        // Baris statistik frame=... dari ffmpeg masuk ke statsLine saja,
        // jangan memenuhi kotak log.
        if (clean.startsWith("frame=")) return
        synchronized(lock) {
            ring.addLast(clean)
            while (ring.size > 500) ring.removeFirst()
            logs.value = ring.toList()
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

    /** Padanan get_active_encoder() di script. */
    fun activeEncoder(cfg: RelayConfig): String = when {
        cfg.encoder == "libx264" -> "libx264"
        cfg.encoder == "mediacodec" && RelayState.hasMediacodec -> "h264_mediacodec"
        cfg.encoder == "auto" && RelayState.hasMediacodec -> "h264_mediacodec"
        else -> "libx264"
    }

    fun infoLine(cfg: RelayConfig, activeEnc: String): String = when {
        cfg.mode == "copy" -> "[HP] Mode COPY (resolusi & fps ikut PC)"
        activeEnc == "h264_mediacodec" ->
            "[HP] Hardware Encode (mediacodec) | ${cfg.scaleLabel()} | ${cfg.fps}fps @ ${cfg.bitrate}kbps"
        else ->
            "[HP] Software Encode (libx264 / ${cfg.preset}) | ${cfg.scaleLabel()} | ${cfg.fps}fps @ ${cfg.bitrate}kbps"
    }

    private fun vfArgs(scale: String, hwaccel: Boolean, mediacodecEnc: Boolean): List<String> {
        val dim = when (scale) {
            "1080v" -> 1080 to 1920
            "1080h" -> 1920 to 1080
            "720v" -> 720 to 1280
            "720h" -> 1280 to 720
            else -> null
        }
        if (dim == null) {
            // Tanpa scale + HW decode + encoder mediacodec: jalur surface-direct
            // seperti Termux — frame tinggal di surface GPU, TANPA filter/format
            // conversion sama sekali (zero-copy). Inilah jalur 1080p yang ringan.
            if (hwaccel && mediacodecEnc) return emptyList()
            // Tanpa scale tapi butuh download eksplisit (mis. encoder libx264).
            return if (hwaccel) listOf("-vf", "format=yuv420p") else emptyList()
        }
        val (w, h) = dim
        // setsar=1 + -s membantu memastikan resolusi & rasio piksel terkunci.
        // Di HP pakai bilinear (bukan lanczos seperti script Termux): lanczos
        // di 1080p menghabiskan banyak CPU dan membuat encode tertinggal.
        // Dengan hwaccel, frame datang sebagai mediacodec — format=yuv420p
        // memaksakan download ke software frame untuk filter/encoder.
        val vf = "scale=$w:$h:flags=bilinear,setsar=1" +
            if (hwaccel) ",format=yuv420p" else ""
        return listOf("-vf", vf, "-s", "${w}x$h")
    }

    /**
     * Bangun argumen ffmpeg yang sama seperti run_relay() di script:
     * listen RTMP lokal, lalu tee FLV ke semua URL tujuan.
     */
    fun buildArgs(cfg: RelayConfig, activeEnc: String): Array<String> {
        val keyint = cfg.fps * 2
        val bufSize = cfg.bitrate * 2
        val fpsFlag = listOf("-fps_mode", "cfr")
        val useHwaccel = cfg.hwaccel && cfg.mode == "encode"

        val encodeArgs: List<String> = when {
            cfg.mode == "copy" -> listOf("-c:v", "copy", "-c:a", "copy")
            activeEnc == "h264_mediacodec" -> vfArgs(cfg.scale, useHwaccel, true) + listOf(
                "-c:v", "h264_mediacodec",
                "-b:v", "${cfg.bitrate}k",
                "-maxrate", "${cfg.bitrate}k",
                "-bufsize", "${bufSize}k",
                "-g", keyint.toString(),
                "-r", cfg.fps.toString(),
            ) + fpsFlag + listOf("-c:a", "copy")
            else -> vfArgs(cfg.scale, useHwaccel, false) + listOf(
                "-c:v", "libx264",
                "-preset", cfg.preset,
                "-tune", "zerolatency",
                "-profile:v", "high",
                "-pix_fmt", "yuv420p",
                "-b:v", "${cfg.bitrate}k",
                "-maxrate", "${cfg.bitrate}k",
                "-bufsize", "${bufSize}k",
                "-g", keyint.toString(),
                "-keyint_min", keyint.toString(),
                "-sc_threshold", "0",
                "-r", cfg.fps.toString(),
            ) + fpsFlag + listOf("-c:a", "copy")
        }

        val opsi = if (cfg.urls.size > 1) "f=flv:onfail=ignore" else "f=flv"
        val tujuan = cfg.urls.joinToString("|") { "[$opsi]$it" }

        val args = mutableListOf(
            "-hide_banner",
            "-loglevel", cfg.logMode,
            "-stats",
            "-fflags", "+genpts",
        )
        if (useHwaccel) {
            // Decode hardware: beban CPU turun besar, jalur mediacodec penuh.
            args.addAll(listOf("-hwaccel", "mediacodec"))
        }
        args.addAll(
            listOf(
                "-f", "flv",
                "-listen", "1",
                "-thread_queue_size", "1024",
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
