package com.peyxdev.relaylive

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

private fun hex(s: String) = Color(android.graphics.Color.parseColor(s))
val BG = hex("#0B0E14")
val BG_TOP = hex("#0E1522")
val TOP = hex("#10141D")
val SURFACE = hex("#141B28")
val SURFACE2 = hex("#1C2536")
val BORDER = hex("#27334A")
val RED = hex("#E62117")
val RED_DARK = hex("#B91B11")
val TEXT = hex("#F2F4F8")
val MUTED = hex("#8A94A6")
val LIME = hex("#A6B56C")
val GREEN = hex("#3DDC84")

class MainActivity : ComponentActivity() {

    private val notifPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            notifPerm.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        // Hidupkan service kontrol (HTTP 8768) sejak aplikasi dibuka, agar
        // relay bisa di-start/stop dari browser atau script desktop PC.
        try {
            ContextCompat.startForegroundService(
                this,
                Intent(this, RelayService::class.java).setAction(RelayService.ACTION_CONTROL),
            )
        } catch (e: Exception) {
        }
        requestBatteryOptimizationExemption()
        setContent { AppScreen(this) }
    }

    private fun requestBatteryOptimizationExemption() {
        try {
            val prefs = getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
            if (prefs.getBoolean("battery_prompt_done", false)) return
            val pm = getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
            if (pm.isIgnoringBatteryOptimizations(packageName)) {
                prefs.edit().putBoolean("battery_prompt_done", true).apply()
                return
            }
            prefs.edit().putBoolean("battery_prompt_done", true).apply()
            val intent = Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                data = android.net.Uri.parse("package:$packageName")
            }
            startActivity(intent)
        } catch (e: Exception) {
            // Fallback: buka halaman pengaturan baterai umum
            try {
                startActivity(Intent(android.provider.Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            } catch (_: Exception) {
            }
        }
    }
}

private fun copyText(ctx: Context, label: String, value: String) {
    val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    cm.setPrimaryClip(ClipData.newPlainText(label, value))
    Toast.makeText(ctx, "Disalin: $value", Toast.LENGTH_SHORT).show()
}

/** HTTP kecil untuk kontrol engine_control.py di PC (port 8770). */
private fun httpText(urlStr: String, method: String): String? {
    return try {
        val conn = URL(urlStr).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 4000
        conn.readTimeout = 4000
        conn.instanceFollowRedirects = true
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.bufferedReader()?.readText() ?: ""
        conn.disconnect()
        if (code in 200..299) text else null
    } catch (e: Throwable) {
        null
    }
}

private fun fetchEngineStatus(base: String): JSONObject? {
    val text = httpText("$base/status", "GET") ?: return null
    return try {
        JSONObject(text)
    } catch (e: Throwable) {
        null
    }
}

private fun postEngine(base: String, path: String): JSONObject? {
    val text = httpText(base + path, "POST") ?: return null
    return try {
        JSONObject(text)
    } catch (e: Throwable) {
        null
    }
}

private fun platformOf(url: String): String {
    val u = url.lowercase()
    return when {
        "youtube.com" in u || "youtu.be" in u || "yt.be" in u -> "YouTube"
        "tiktok" in u -> "TikTok"
        "twitch" in u || "live-video.net" in u || "ttvnw" in u || "jtvnw" in u -> "Twitch"
        "kick.com" in u || "kick.stre" in u -> "Kick"
        "facebook.com" in u || "fbcdn" in u || "fb.gg" in u -> "Facebook"
        "shopee" in u -> "Shopee"
        "bigo" in u -> "Bigo"
        "restream" in u -> "Restream"
        "trovo" in u -> "Trovo"
        "nimotv" in u || "nimo.tv" in u -> "Nimo"
        else -> "RTMP"
    }
}

@Composable
private fun PlatformIcon(url: String, size: Int = 30) {
    val p = platformOf(url)
    val bg = when (p) {
        "YouTube" -> Color(0xFFFF0000)
        "TikTok" -> Color(0xFF111111)
        "Twitch" -> Color(0xFF9146FF)
        "Kick" -> Color(0xFF53FC18)
        "Facebook" -> Color(0xFF1877F2)
        "Shopee" -> Color(0xFFEE4D2D)
        "Bigo" -> Color(0xFF00C8FF)
        "Restream" -> Color(0xFF286FFF)
        "Trovo" -> Color(0xFF19D66B)
        "Nimo" -> Color(0xFF6C3BFF)
        else -> RED
    }
    val fg = when (p) {
        "Kick" -> Color(0xFF111111)
        else -> Color.White
    }
    Box(
        Modifier.size(size.dp).clip(RoundedCornerShape(9.dp)).background(bg),
        contentAlignment = Alignment.Center,
    ) {
        when (p) {
            "YouTube" -> {
                // play triangle
                androidx.compose.foundation.Canvas(modifier = Modifier.size((size * 0.45f).dp)) {
                    val w = this.size.width
                    val h = this.size.height
                    val path = androidx.compose.ui.graphics.Path().apply {
                        moveTo(w * 0.15f, h * 0.1f)
                        lineTo(w * 0.9f, h * 0.5f)
                        lineTo(w * 0.15f, h * 0.9f)
                        close()
                    }
                    drawPath(path, color = Color.White)
                }
            }
            "TikTok" -> Text("♪", color = Color(0xFF00F2EA), fontSize = (size * 0.55f).sp, fontWeight = FontWeight.Bold)
            "Twitch" -> Text("◈", color = Color.White, fontSize = (size * 0.5f).sp, fontWeight = FontWeight.Bold)
            "Kick" -> Text("K", color = fg, fontSize = (size * 0.52f).sp, fontWeight = FontWeight.ExtraBold)
            "Facebook" -> Text("f", color = Color.White, fontSize = (size * 0.6f).sp, fontWeight = FontWeight.Bold)
            "Shopee" -> Text("S", color = Color.White, fontSize = (size * 0.55f).sp, fontWeight = FontWeight.Bold)
            "Bigo" -> Text("B", color = Color.White, fontSize = (size * 0.55f).sp, fontWeight = FontWeight.Bold)
            "Restream" -> Text("R", color = Color.White, fontSize = (size * 0.55f).sp, fontWeight = FontWeight.Bold)
            "Trovo" -> Text("T", color = Color.White, fontSize = (size * 0.55f).sp, fontWeight = FontWeight.Bold)
            "Nimo" -> Text("N", color = Color.White, fontSize = (size * 0.55f).sp, fontWeight = FontWeight.Bold)
            else -> Text("RT", color = Color.White, fontSize = (size * 0.38f).sp, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
fun AppScreen(activity: MainActivity) {
    val ctx = LocalContext.current
    val prefs = remember {
        ctx.getSharedPreferences("relay_live_hp", Context.MODE_PRIVATE)
    }
    var tab by remember { mutableIntStateOf(0) }
    var cfg by remember { mutableStateOf(loadConfig(prefs)) }
    var ip by remember { mutableStateOf(RelayEngine.getHpIp()) }
    var tick by remember { mutableIntStateOf(0) }
    var engineBaseSaved by remember {
        mutableStateOf(prefs.getString("engine_base", "") ?: "")
    }
    var engineRunning by remember { mutableStateOf(false) }
    var enginePid by remember { mutableStateOf<Int?>(null) }
    var engineReachable by remember { mutableStateOf(false) }

    fun update(newCfg: RelayConfig) {
        cfg = newCfg
        saveConfig(prefs, newCfg)
    }

    // Alamat kontrol engine PC: dari setting, atau otomatis .142:8770 di subnet yang sama.
    fun effectiveEngineBase(): String {
        val saved = engineBaseSaved.trim().trimEnd('/')
        if (saved.isNotEmpty()) return saved
        val parts = ip.split(".")
        return if (parts.size == 4) {
            "http://${parts[0]}.${parts[1]}.${parts[2]}.142:8770"
        } else {
            "http://192.168.0.142:8770"
        }
    }

    fun refreshEngineStatus() {
        val base = effectiveEngineBase()
        Thread {
            val st = fetchEngineStatus(base)
            activity.runOnUiThread {
                engineReachable = st != null
                engineRunning = st?.optBoolean("running", false) ?: false
                enginePid = if (st != null && !st.isNull("pid")) st.optInt("pid") else null
                tick++
            }
        }.start()
    }

    fun engineAction(path: String, successMsg: String) {
        val base = effectiveEngineBase()
        Thread {
            val res = postEngine(base, path)
            activity.runOnUiThread {
                if (res == null) {
                    Toast.makeText(
                        activity,
                        "Tidak terhubung ke $base — jalankan engine-control.bat di PC",
                        Toast.LENGTH_LONG,
                    ).show()
                } else {
                    Toast.makeText(activity, successMsg, Toast.LENGTH_SHORT).show()
                }
                refreshEngineStatus()
            }
        }.start()
    }

    LaunchedEffect(Unit) {
        Thread {
            RelayEngine.detectEncoders()
            activity.runOnUiThread { tick++ }
        }.start()
        refreshEngineStatus()
        while (true) {
            delay(4000)
            ip = RelayEngine.getHpIp()
            refreshEngineStatus()
            tick++
        }
    }

    val logs by RelayState.logs.collectAsState()
    val running = RelayState.running
    val waiting = RelayState.waitingForPc
    val statusText = when {
        !running -> "BERHENTI"
        waiting -> "MENUNGGU PC"
        else -> "LIVE"
    }
    val statusColor = when {
        !running -> MUTED
        waiting -> LIME
        else -> GREEN
    }

    MaterialTheme(
        colorScheme = androidx.compose.material3.darkColorScheme(
            primary = RED,
            onPrimary = Color.White,
            background = BG,
            onBackground = TEXT,
            surface = SURFACE,
            onSurface = TEXT,
        )
    ) {
        Column(
            Modifier.fillMaxSize()
                .background(Brush.verticalGradient(listOf(BG_TOP, BG)))
        ) {
            // Header
            Row(
                Modifier.fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Image(
                    painterResource(R.mipmap.ic_launcher),
                    contentDescription = null,
                    modifier = Modifier.size(42.dp).clip(RoundedCornerShape(12.dp)),
                )
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f)) {
                    Text("Relay Live HP", color = TEXT, fontSize = 19.sp,
                        fontWeight = FontWeight.Bold)
                    Text("PC  →  HP  →  Platform", color = MUTED, fontSize = 11.sp)
                }
                Row(
                    Modifier.clip(RoundedCornerShape(999.dp))
                        .background(SURFACE2)
                        .border(1.dp, BORDER, RoundedCornerShape(999.dp))
                        .padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        Modifier.size(8.dp).clip(CircleShape)
                            .background(statusColor)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(statusText, color = statusColor, fontSize = 10.sp,
                        fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
                }
            }

            // Tab segmented modern
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp)
                    .clip(RoundedCornerShape(16.dp)).background(SURFACE)
                    .border(1.dp, BORDER, RoundedCornerShape(16.dp))
                    .padding(4.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                SegmentTab("RELAY", tab == 0, Modifier.weight(1f)) { tab = 0 }
                SegmentTab("TUJUAN", tab == 1, Modifier.weight(1f)) { tab = 1 }
                SegmentTab("SETTING", tab == 2, Modifier.weight(1f)) { tab = 2 }
            }
            Spacer(Modifier.height(6.dp))

            when (tab) {
                0 -> RelayTab(
                    activity, cfg, ip, logs, running, waiting,
                    engineBase = effectiveEngineBase(),
                    engineReachable = engineReachable,
                    engineRunning = engineRunning,
                    enginePid = enginePid,
                    onEngineStartRelay = {
                        val hp = if (ip.isNotBlank() && ip != "IP_HP") "&hp=$ip" else ""
                        val key = java.net.URLEncoder.encode(cfg.localKey, "UTF-8")
                        engineAction(
                            "/start?mode=relay&bitrate=4000&width=0&height=0&key=$key$hp",
                            "Engine PC dijalankan — encode di HP",
                        )
                    },
                    onEngineStop = { engineAction("/stop", "Engine PC dihentikan") },
                ) { tick++ }
                1 -> DestinationsTab(cfg, onChange = ::update)
                else -> SettingTab(
                    cfg, onChange = ::update,
                    engineBase = effectiveEngineBase(),
                    onEngineBase = { value ->
                        engineBaseSaved = value.trim().trimEnd('/')
                        prefs.edit().putString("engine_base", engineBaseSaved).apply()
                        refreshEngineStatus()
                    },
                )
            }
        }
    }
    @Suppress("UNUSED_EXPRESSION") tick
}

@Composable
private fun SegmentTab(label: String, active: Boolean, modifier: Modifier, onClick: () -> Unit) {
    Box(
        modifier.shadow(if (active) 8.dp else 0.dp, RoundedCornerShape(12.dp))
            .clip(RoundedCornerShape(12.dp))
            .background(if (active) RED else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(vertical = 9.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            label,
            color = if (active) Color.White else MUTED,
            fontSize = 12.sp,
            fontWeight = if (active) FontWeight.Bold else FontWeight.Normal,
            letterSpacing = 0.8.sp,
        )
    }
}

@Composable
private fun NetworkSpeedCard() {
    var downBps by remember { mutableStateOf(0L) }
    var upBps by remember { mutableStateOf(0L) }
    var lastRx by remember { mutableStateOf(android.net.TrafficStats.getTotalRxBytes()) }
    var lastTx by remember { mutableStateOf(android.net.TrafficStats.getTotalTxBytes()) }
    var lastTime by remember { mutableStateOf(System.currentTimeMillis()) }

    LaunchedEffect(Unit) {
        while (true) {
            kotlinx.coroutines.delay(1000)
            val now = System.currentTimeMillis()
            val rx = android.net.TrafficStats.getTotalRxBytes()
            val tx = android.net.TrafficStats.getTotalTxBytes()
            val dt = (now - lastTime).coerceAtLeast(1L)
            if (rx >= 0 && lastRx >= 0) downBps = ((rx - lastRx) * 1000L / dt).coerceAtLeast(0L)
            if (tx >= 0 && lastTx >= 0) upBps = ((tx - lastTx) * 1000L / dt).coerceAtLeast(0L)
            lastRx = rx; lastTx = tx; lastTime = now
        }
    }

    fun fmt(bps: Long): String {
        val kb = bps / 1024.0
        val mb = kb / 1024.0
        return when {
            mb >= 1.0 -> String.format(java.util.Locale.US, "%.2f Mbps", mb)
            kb >= 1.0 -> String.format(java.util.Locale.US, "%.1f Kbps", kb)
            else -> "$bps B/s"
        }
    }

    Card(
        colors = CardDefaults.cardColors(containerColor = SURFACE),
        shape = RoundedCornerShape(24.dp),
        modifier = Modifier.fillMaxWidth().border(1.dp, BORDER, RoundedCornerShape(24.dp)),
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Kecepatan Internet", color = TEXT, fontSize = 15.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                Text("REALTIME", color = LIME, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
            }
            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Card(
                    colors = CardDefaults.cardColors(containerColor = SURFACE2),
                    shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Text("DOWNLOAD", color = MUTED, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
                        Spacer(Modifier.height(6.dp))
                        Text(fmt(downBps), color = GREEN, fontSize = 20.sp, fontWeight = FontWeight.ExtraBold)
                        Spacer(Modifier.height(4.dp))
                        Text("↓ RX", color = MUTED, fontSize = 10.sp)
                    }
                }
                Card(
                    colors = CardDefaults.cardColors(containerColor = SURFACE2),
                    shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Text("UPLOAD", color = MUTED, fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
                        Spacer(Modifier.height(6.dp))
                        Text(fmt(upBps), color = RED, fontSize = 20.sp, fontWeight = FontWeight.ExtraBold)
                        Spacer(Modifier.height(4.dp))
                        Text("↑ TX", color = MUTED, fontSize = 10.sp)
                    }
                }
            }
        }
    }
}

@Composable
private fun RelayTab(
    activity: MainActivity,
    cfg: RelayConfig,
    ip: String,
    logs: List<LogEntry>,
    running: Boolean,
    waiting: Boolean,
    engineBase: String,
    engineReachable: Boolean,
    engineRunning: Boolean,
    enginePid: Int?,
    onEngineStartRelay: () -> Unit,
    onEngineStop: () -> Unit,
    onTick: () -> Unit,
) {
    val ctx = LocalContext.current
    val pcUrl = cfg.pcUrl(ip)
    val controlUrl = "http://$ip:${RelayService.CONTROL_PORT}/"

    val statusTitle = when {
        !running -> "Relay berhenti"
        waiting -> "Menunggu PC…"
        else -> "Live — meneruskan ke platform"
    }
    val statusDesc = when {
        !running -> "Tekan MULAI RELAY, lalu kirim live dari PC ke URL di bawah."
        waiting -> "Buka OBS / obs_engine.py di PC dan tempel URL PC ini sebagai server RTMP."
        else -> "Streaming masuk dari PC dan diteruskan ke semua tujuan."
    }
    val statusColor = when {
        !running -> MUTED
        waiting -> LIME
        else -> GREEN
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 12.dp)
    ) {
        // Kartu Engine PC: HP langsung menjalankan obs_engine.py di PC.
        Card(
            colors = CardDefaults.cardColors(containerColor = SURFACE),
            shape = RoundedCornerShape(24.dp),
            modifier = Modifier.fillMaxWidth()
                .border(1.dp, BORDER, RoundedCornerShape(24.dp)),
        ) {
            Column(Modifier.padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Engine PC", color = TEXT, fontSize = 16.sp,
                        fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                    Row(
                        Modifier.clip(RoundedCornerShape(999.dp))
                            .background(SURFACE2)
                            .border(1.dp, BORDER, RoundedCornerShape(999.dp))
                            .padding(horizontal = 9.dp, vertical = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            Modifier.size(7.dp).clip(CircleShape)
                                .background(
                                    when {
                                        engineRunning -> GREEN
                                        engineReachable -> LIME
                                        else -> Color(0xFFFF8A80)
                                    }
                                )
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            when {
                                engineRunning -> "BERJALAN"
                                engineReachable -> "SIAP"
                                else -> "TIDAK TERHUBUNG"
                            },
                            color = when {
                                engineRunning -> GREEN
                                engineReachable -> LIME
                                else -> Color(0xFFFF8A80)
                            },
                            fontSize = 9.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp,
                        )
                    }
                }
                Spacer(Modifier.height(6.dp))
                Text(
                    when {
                        engineRunning -> "obs_engine.py berjalan di PC${enginePid?.let { " (PID $it)" } ?: ""} — HP meng-encode stream-nya."
                        engineReachable -> "HP menjalankan obs_engine.py langsung di PC, encode tetap di HP:"
                        else -> "Jalankan engine-control.bat di PC agar HP bisa menyalakan obs_engine.py."
                    },
                    color = MUTED, fontSize = 12.sp, lineHeight = 17.sp,
                )
                Spacer(Modifier.height(10.dp))
                Button(
                    onClick = onEngineStartRelay,
                    enabled = !engineRunning,
                    colors = ButtonDefaults.buttonColors(containerColor = RED),
                    shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                ) {
                    Text("▶  JALANKAN ENGINE — ENCODE DI HP", fontWeight = FontWeight.Bold,
                        fontSize = 12.5.sp, letterSpacing = 0.4.sp)
                }
                Spacer(Modifier.height(6.dp))
                Text(
                    "HP langsung menjalankan obs_engine.py di PC. Engine hanya render scene " +
                        "dan mengirim stream ringan ke HP; HP yang meng-encode lalu push ke platform. " +
                        "PC fokus game, tidak perlu membuka OBS manual.",
                    color = MUTED, fontSize = 11.sp, lineHeight = 16.sp,
                )
                Spacer(Modifier.height(10.dp))
                OutlinedButton(
                    onClick = onEngineStop,
                    enabled = engineRunning,
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth().height(44.dp),
                ) {
                    Text("■  Berhenti", color = TEXT, fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold)
                }
                Spacer(Modifier.height(8.dp))
                Text(engineBase, color = MUTED, fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace)
            }
        }
        Spacer(Modifier.height(12.dp))

        // Kartu status
        Card(
            colors = CardDefaults.cardColors(containerColor = SURFACE),
            shape = RoundedCornerShape(24.dp),
            modifier = Modifier.fillMaxWidth()
                .border(1.dp, BORDER, RoundedCornerShape(24.dp)),
        ) {
            Column(Modifier.padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        Modifier.size(14.dp).clip(CircleShape).background(statusColor)
                    )
                    Spacer(Modifier.width(10.dp))
                    Text(statusTitle, color = TEXT, fontSize = 17.sp,
                        fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f),
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(
                        when {
                            !running -> "OFF"
                            waiting -> "WAIT"
                            else -> "LIVE"
                        },
                        color = statusColor, fontSize = 11.sp, fontWeight = FontWeight.Bold,
                        letterSpacing = 0.8.sp,
                    )
                }
                Spacer(Modifier.height(6.dp))
                Text(statusDesc, color = MUTED, fontSize = 12.sp)
                Spacer(Modifier.height(12.dp))

                // Baris statistik 2x2
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatTile(
                        "OUTPUT",
                        if (cfg.mode == "copy") "Ikut PC (COPY)" else cfg.scaleLabel()
                            .substringBefore(" ("),
                        Modifier.weight(1f),
                    )
                    StatTile(
                        "FRAME RATE",
                        if (cfg.mode == "copy") "Ikut PC" else "${cfg.fps} fps",
                        Modifier.weight(1f),
                    )
                }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatTile(
                        "BITRATE",
                        if (cfg.mode == "copy") "Asli PC" else "${cfg.bitrate} kbps",
                        Modifier.weight(1f),
                    )
                    StatTile(
                        "TUJUAN",
                        "${cfg.activeUrls.size} platform",
                        Modifier.weight(1f),
                        warn = cfg.activeUrls.isEmpty(),
                    )
                }
                Spacer(Modifier.height(12.dp))

                // Badge encoder: saat relay jalan pakai encoder aktual;
                // saat berhenti ikuti pilihan setting (hasil deteksi).
                val shownEncoder = when {
                    running -> RelayState.activeEncoder
                    !RelayState.encodersChecked -> ""
                    else -> RelayEngine.activeEncoder(cfg)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    EncoderBadge(
                        "MEDIACODEC",
                        RelayState.encodersChecked && RelayState.hasMediacodec,
                        shownEncoder == "h264_mediacodec",
                    )
                    EncoderBadge(
                        "LIBX264",
                        RelayState.encodersChecked && RelayState.hasLibx264,
                        shownEncoder == "libx264",
                    )
                    EncoderBadge(
                        "PILIHAN: ${cfg.encoder.uppercase()}",
                        true, false,
                    )
                }
                if (RelayState.statsLine.isNotEmpty()) {
                    Spacer(Modifier.height(10.dp))
                    Box(
                        Modifier.clip(RoundedCornerShape(10.dp))
                            .background(SURFACE2)
                            .border(1.dp, BORDER, RoundedCornerShape(10.dp))
                            .padding(horizontal = 10.dp, vertical = 6.dp)
                    ) {
                        Text(RelayState.statsLine, color = LIME, fontSize = 11.sp,
                            fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
        Spacer(Modifier.height(12.dp))

        // Kartu URL PC
        Card(
            colors = CardDefaults.cardColors(containerColor = SURFACE),
            shape = RoundedCornerShape(24.dp),
            modifier = Modifier.fillMaxWidth()
                .border(1.dp, BORDER, RoundedCornerShape(24.dp)),
        ) {
            Column(Modifier.padding(16.dp)) {
                Text("URL PC — UNTUK OBS / OBS_ENGINE.PY DI PC",
                    color = LIME, fontSize = 10.sp, fontWeight = FontWeight.Bold,
                    letterSpacing = 1.sp)
                Spacer(Modifier.height(8.dp))
                Box(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp))
                        .background(BG).border(1.dp, BORDER, RoundedCornerShape(14.dp))
                        .padding(horizontal = 12.dp, vertical = 12.dp)
                ) {
                    Text(pcUrl, color = TEXT, fontSize = 13.sp,
                        fontFamily = FontFamily.Monospace, lineHeight = 18.sp)
                }
                Spacer(Modifier.height(8.dp))
                // IP HP dapat kotak penuh sendiri agar selalu terbaca utuh.
                Box(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp))
                        .background(SURFACE2).border(1.dp, BORDER, RoundedCornerShape(14.dp))
                        .padding(horizontal = 12.dp, vertical = 10.dp)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("IP HP", color = MUTED, fontSize = 9.sp,
                                fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
                            Spacer(Modifier.height(3.dp))
                            Text(ip, color = TEXT, fontSize = 17.sp,
                                fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold)
                        }
                        Text("SALIN", color = LIME, fontSize = 10.sp, fontWeight = FontWeight.Bold,
                            letterSpacing = 0.8.sp,
                            modifier = Modifier.clip(RoundedCornerShape(999.dp))
                                .background(BG)
                                .border(1.dp, BORDER, RoundedCornerShape(999.dp))
                                .clickable { copyText(ctx, "IP HP", ip) }
                                .padding(horizontal = 12.dp, vertical = 7.dp))
                    }
                }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatTile("PORT", cfg.localPort.toString(), Modifier.weight(1f))
                    StatTile("STREAM KEY", cfg.localKey, Modifier.weight(1f))
                }
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = { copyText(ctx, "URL PC", pcUrl) },
                        modifier = Modifier.weight(1f).height(44.dp),
                        shape = RoundedCornerShape(14.dp),
                    ) { Text("Salin URL PC", color = TEXT, fontSize = 12.sp, fontWeight = FontWeight.SemiBold) }
                    OutlinedButton(
                        onClick = { copyText(ctx, "Kontrol", controlUrl) },
                        modifier = Modifier.weight(1f).height(44.dp),
                        shape = RoundedCornerShape(14.dp),
                    ) { Text("Salin URL Kontrol", color = TEXT, fontSize = 12.sp, fontWeight = FontWeight.SemiBold) }
                }
            }
        }
        Spacer(Modifier.height(14.dp))

        NetworkSpeedCard()
        Spacer(Modifier.height(14.dp))

        if (!running) {
            Button(
                onClick = {
                    if (cfg.urls.isEmpty()) {
                        Toast.makeText(
                            ctx, "Tambahkan URL RTMP tujuan dulu di tab TUJUAN",
                            Toast.LENGTH_LONG,
                        ).show()
                        return@Button
                    }
                    try {
                        ContextCompat.startForegroundService(
                            ctx,
                            Intent(ctx, RelayService::class.java)
                                .setAction(RelayService.ACTION_START),
                        )
                    } catch (e: Exception) {
                        Toast.makeText(ctx, "Gagal mulai: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                    onTick()
                },
                modifier = Modifier.fillMaxWidth().height(56.dp),
                shape = RoundedCornerShape(24.dp),
                colors = ButtonDefaults.buttonColors(containerColor = RED),
            ) { Text("▶   MULAI RELAY", fontWeight = FontWeight.Bold, fontSize = 15.sp, letterSpacing = 0.8.sp) }
        } else {
            OutlinedButton(
                onClick = {
                    try {
                        ctx.startService(
                            Intent(ctx, RelayService::class.java)
                                .setAction(RelayService.ACTION_STOP)
                        )
                    } catch (e: Exception) {
                    }
                    onTick()
                },
                modifier = Modifier.fillMaxWidth().height(54.dp),
                shape = RoundedCornerShape(24.dp),
                border = BorderStroke(1.5.dp, RED),
                colors = ButtonDefaults.outlinedButtonColors(
                    containerColor = SURFACE, contentColor = Color(0xFFFF6B61)
                ),
            ) { Text("■   HENTIKAN RELAY", color = Color(0xFFFF6B61), fontWeight = FontWeight.Bold, fontSize = 14.sp, letterSpacing = 0.6.sp) }
            Spacer(Modifier.height(6.dp))
            Text(
                "Kontrol HTTP tetap aktif di $controlUrl",
                color = MUTED, fontSize = 11.sp,
            )
        }
        Spacer(Modifier.height(16.dp))

        // Log berwarna per level dengan filter
        var logFilter by remember { mutableStateOf("ALL") }
        val errCount = logs.count { it.level == LogLevel.ERROR || it.level == LogLevel.WARN }
        val streamCount = logs.count { it.level == LogLevel.STREAM }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("LOG", color = LIME, fontSize = 11.sp, fontWeight = FontWeight.Bold,
                letterSpacing = 1.sp)
            Spacer(Modifier.width(8.dp))
            Box(
                Modifier.clip(RoundedCornerShape(999.dp)).background(SURFACE2)
                    .border(1.dp, BORDER, RoundedCornerShape(999.dp))
                    .padding(horizontal = 8.dp, vertical = 3.dp)
            ) {
                Text("${logs.size}", color = MUTED, fontSize = 10.sp, fontWeight = FontWeight.Bold)
            }
            Spacer(Modifier.weight(1f))
            Text("Bersihkan", color = MUTED, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
                modifier = Modifier.clip(RoundedCornerShape(999.dp))
                    .background(SURFACE2)
                    .border(1.dp, BORDER, RoundedCornerShape(999.dp))
                    .clickable { RelayState.clearLog() }
                    .padding(horizontal = 12.dp, vertical = 7.dp))
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            LogFilterChip("Semua", logFilter == "ALL") { logFilter = "ALL" }
            LogFilterChip("Masalah · $errCount", logFilter == "ERR") { logFilter = "ERR" }
            LogFilterChip("Stream · $streamCount", logFilter == "STREAM") { logFilter = "STREAM" }
        }
        Spacer(Modifier.height(8.dp))
        Card(
            colors = CardDefaults.cardColors(containerColor = hex("#0D1219")),
            shape = RoundedCornerShape(18.dp),
            modifier = Modifier.fillMaxWidth()
                .border(1.dp, BORDER, RoundedCornerShape(18.dp)),
        ) {
            val logScroll = rememberScrollState()
            LaunchedEffect(logs.size, logFilter) {
                delay(80)
                if (logScroll.maxValue > 0) logScroll.scrollTo(logScroll.maxValue)
            }
            Column(
                Modifier.fillMaxWidth().height(230.dp)
                    .verticalScroll(logScroll)
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                val filtered = when (logFilter) {
                    "ERR" -> logs.filter {
                        it.level == LogLevel.ERROR || it.level == LogLevel.WARN
                    }
                    "STREAM" -> logs.filter { it.level == LogLevel.STREAM }
                    else -> logs
                }
                val show = filtered.takeLast(200)
                if (show.isEmpty()) {
                    Text(
                        if (logs.isEmpty()) "Log kosong. Mulai relay untuk melihat Input #0 / Output #0."
                        else "Tidak ada log pada filter ini.",
                        color = MUTED, fontSize = 11.sp,
                    )
                } else {
                    for (entry in show) {
                        Row(verticalAlignment = Alignment.Top) {
                            Box(
                                Modifier.padding(top = 5.dp).size(7.dp)
                                    .clip(CircleShape)
                                    .background(logLevelColor(entry.level))
                            )
                            Spacer(Modifier.width(8.dp))
                            Text(
                                entry.text,
                                color = logLevelColor(entry.level),
                                fontSize = 10.5.sp,
                                fontFamily = FontFamily.Monospace,
                                lineHeight = 15.sp,
                                fontWeight = if (entry.level == LogLevel.ERROR ||
                                    entry.level == LogLevel.STREAM
                                ) FontWeight.SemiBold else FontWeight.Normal,
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }
                }
            }
        }
        Spacer(Modifier.height(20.dp))
    }
}

private fun logLevelColor(level: LogLevel): Color = when (level) {
    LogLevel.ERROR -> hex("#FF6B61")
    LogLevel.WARN -> hex("#FFB84D")
    LogLevel.OK -> GREEN
    LogLevel.STREAM -> TEXT
    LogLevel.INFO -> hex("#9AA5B5")
}

@Composable
private fun LogFilterChip(label: String, selected: Boolean, onClick: () -> Unit) {
    Text(
        label,
        color = if (selected) Color.White else MUTED,
        fontSize = 10.sp,
        fontWeight = FontWeight.Bold,
        letterSpacing = 0.5.sp,
        modifier = Modifier.clip(RoundedCornerShape(999.dp))
            .background(if (selected) RED else SURFACE2)
            .border(1.dp, if (selected) RED else BORDER, RoundedCornerShape(999.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 6.dp),
    )
}

@Composable
private fun StatTile(label: String, value: String, modifier: Modifier, warn: Boolean = false) {
    Column(
        modifier.clip(RoundedCornerShape(14.dp)).background(SURFACE2)
            .border(1.dp, BORDER, RoundedCornerShape(14.dp))
            .padding(horizontal = 10.dp, vertical = 9.dp)
    ) {
        Text(label, color = MUTED, fontSize = 9.sp, fontWeight = FontWeight.Bold,
            letterSpacing = 1.sp)
        Spacer(Modifier.height(3.dp))
        Text(value, color = if (warn) Color(0xFFFF8A80) else TEXT, fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun EncoderBadge(label: String, available: Boolean, active: Boolean) {
    val textColor = when {
        active -> GREEN
        available -> TEXT
        else -> MUTED
    }
    Row(
        Modifier.clip(RoundedCornerShape(999.dp))
            .background(if (active) hex("#123626") else SURFACE2)
            .border(1.dp, if (active) GREEN else BORDER, RoundedCornerShape(999.dp))
            .padding(horizontal = 9.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.size(7.dp).clip(CircleShape)
                .background(if (available) GREEN else MUTED)
        )
        Spacer(Modifier.width(5.dp))
        Text(label, color = textColor, fontSize = 9.sp, fontWeight = FontWeight.Bold,
            letterSpacing = 0.6.sp)
    }
}

@Composable
private fun DestinationsTab(cfg: RelayConfig, onChange: (RelayConfig) -> Unit) {
    val ctx = LocalContext.current
    var newUrl by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }

    fun addUrl(raw: String) {
        val url = raw.trim()
        when {
            url.isEmpty() -> error = "URL masih kosong."
            !url.contains("://") -> error = "URL harus lengkap, contoh: rtmp://server/live/key"
            cfg.activeUrls.contains(url) || cfg.disabled.contains(url) -> error = "URL ini sudah ada di daftar."
            else -> {
                error = ""
                newUrl = ""
                onChange(cfg.copy(urls = cfg.urls + url))
                Toast.makeText(ctx, "URL tujuan ditambahkan", Toast.LENGTH_SHORT).show()
            }
        }
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 14.dp)
    ) {
        Text("Tujuan Streaming", color = TEXT, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(4.dp))
        Text("Satu stream dari HP dikirim ke semua URL ini sekaligus (multi-platform).",
            color = MUTED, fontSize = 12.sp, lineHeight = 17.sp)
        Spacer(Modifier.height(14.dp))

        Card(
            colors = CardDefaults.cardColors(containerColor = SURFACE),
            shape = RoundedCornerShape(24.dp),
            modifier = Modifier.fillMaxWidth()
                .border(1.dp, BORDER, RoundedCornerShape(24.dp)),
        ) {
            Column(Modifier.padding(16.dp)) {
                FieldLabel("URL RTMP LENGKAP")
                RelayField(newUrl, "rtmp://server/live/stream-key") { newUrl = it }
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = { addUrl(newUrl) },
                        colors = ButtonDefaults.buttonColors(containerColor = RED),
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.weight(1f).height(46.dp),
                    ) { Text("+  Tambah URL", fontWeight = FontWeight.Bold, fontSize = 12.sp) }
                    OutlinedButton(
                        onClick = {
                            val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            val text = cm.primaryClip?.getItemAt(0)?.coerceToText(ctx)?.toString() ?: ""
                            if (text.isBlank()) {
                                error = "Clipboard kosong. Salin URL RTMP lengkap dulu."
                            } else {
                                addUrl(text)
                            }
                        },
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.weight(1f).height(46.dp),
                    ) { Text("Tempel Clipboard", color = TEXT, fontSize = 12.sp, fontWeight = FontWeight.SemiBold) }
                }
                if (error.isNotEmpty()) {
                    Spacer(Modifier.height(10.dp))
                    Text(error, color = Color(0xFFFF8A80), fontSize = 12.sp,
                        modifier = Modifier.clip(RoundedCornerShape(12.dp))
                            .background(hex("#2A1518"))
                            .fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp))
                }
            }
        }
        Spacer(Modifier.height(14.dp))

        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("TERSIMPAN", color = LIME, fontSize = 11.sp, fontWeight = FontWeight.Bold,
                letterSpacing = 1.sp, modifier = Modifier.weight(1f))
            if (cfg.urls.isNotEmpty()) {
                Text("Hapus semua", color = MUTED, fontSize = 11.sp,
                    modifier = Modifier.clickable {
                        onChange(cfg.copy(urls = emptyList(), disabled = emptyList()))
                    }
                        .padding(horizontal = 8.dp, vertical = 6.dp))
            }
        }
        Spacer(Modifier.height(8.dp))

        if (cfg.urls.isEmpty()) {
            Card(
                colors = CardDefaults.cardColors(containerColor = SURFACE),
                shape = RoundedCornerShape(18.dp),
                modifier = Modifier.fillMaxWidth()
                    .border(1.dp, BORDER, RoundedCornerShape(18.dp)),
            ) {
                Column(
                    Modifier.padding(20.dp).fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("◎", color = RED, fontSize = 26.sp, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.height(8.dp))
                    Text("Belum ada tujuan", color = TEXT, fontSize = 14.sp,
                        fontWeight = FontWeight.Bold)
                    Spacer(Modifier.height(4.dp))
                    Text("Relay belum bisa mulai sebelum ada URL tujuan.",
                        color = MUTED, fontSize = 12.sp, textAlign = TextAlign.Center)
                }
            }
        }
        cfg.urls.forEachIndexed { index, url ->
            Card(
                colors = CardDefaults.cardColors(containerColor = SURFACE),
                shape = RoundedCornerShape(18.dp),
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)
                    .border(1.dp, BORDER, RoundedCornerShape(18.dp)),
            ) {
                Row(
                    Modifier.padding(horizontal = 12.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    PlatformIcon(url, size = 34)
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(platformOf(url).uppercase(), color = LIME, fontSize = 9.sp,
                            fontWeight = FontWeight.Bold, letterSpacing = 1.sp)
                        Spacer(Modifier.height(2.dp))
                        Text(url, color = TEXT, fontSize = 11.5.sp,
                            fontFamily = FontFamily.Monospace, lineHeight = 15.sp)
                    }
                    val destOn = url !in cfg.disabled
                    Switch(
                        checked = destOn,
                        onCheckedChange = { v ->
                            onChange(cfg.copy(
                                disabled = if (v) cfg.disabled.filter { it != url }
                                         else cfg.disabled + url
                            ))
                        }
                    )
                                        Box(
                        Modifier.size(32.dp).clip(CircleShape).background(SURFACE2)
                            .clickable {
                                onChange(cfg.copy(
                                    urls = cfg.urls.filter { it != url },
                                    disabled = cfg.disabled.filter { it != url }
                                ))
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text("×", color = MUTED, fontSize = 17.sp)
                    }
                }
            }
        }
        Spacer(Modifier.height(16.dp))
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SettingTab(
    cfg: RelayConfig,
    onChange: (RelayConfig) -> Unit,
    engineBase: String,
    onEngineBase: (String) -> Unit,
) {
    var fpsText by remember(cfg.fps) { mutableStateOf(cfg.fps.toString()) }
    var bitrateText by remember(cfg.bitrate) { mutableStateOf(cfg.bitrate.toString()) }
    var portText by remember(cfg.localPort) { mutableStateOf(cfg.localPort.toString()) }
    var keyText by remember(cfg.localKey) { mutableStateOf(cfg.localKey) }
    var engineBaseText by remember(engineBase) { mutableStateOf(engineBase) }
    val isGpuEncoder = RelayEngine.activeEncoder(cfg) == "h264_mediacodec"

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 14.dp)
    ) {
        Text("Pengaturan Relay", color = TEXT, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(4.dp))
        Text("Tersimpan otomatis. Perubahan berlaku pada putaran relay berikutnya.",
            color = MUTED, fontSize = 12.sp, lineHeight = 17.sp)
        Spacer(Modifier.height(14.dp))

        SettingCard("Mode & Encoder") {
            FieldLabel("ENGINE RELAY")
            ChipRow(
                listOf(
                    "binary" to "BINARY — standalone (1080p halus)",
                    "ffmpegkit" to "FFmpegKit (bawaan)",
                ),
                cfg.backend,
            ) { onChange(cfg.copy(backend = it)) }
            Text(
                "BINARY menjalankan binary ffmpeg (build Android) yang ditanam di aplikasi — " +
                    "standalone, tanpa aplikasi Termux. Pipeline sama seperti script Termux.",
                color = MUTED, fontSize = 11.sp, modifier = Modifier.padding(top = 6.dp),
                lineHeight = 16.sp,
            )
            Spacer(Modifier.height(14.dp))
            FieldLabel("MODE")
            ChipRow(
                listOf("encode" to "ENCODE — ubah kualitas di HP", "copy" to "COPY — teruskan apa adanya"),
                cfg.mode,
            ) { onChange(cfg.copy(mode = it)) }
            if (cfg.mode == "encode") {
                Spacer(Modifier.height(14.dp))
                FieldLabel("ENCODER")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Chip("AUTO", cfg.encoder == "auto") { onChange(cfg.copy(encoder = "auto")) }
                    Chip("LIBX264", cfg.encoder == "libx264") { onChange(cfg.copy(encoder = "libx264")) }
                    Chip("MEDIACODEC", cfg.encoder == "mediacodec") { onChange(cfg.copy(encoder = "mediacodec")) }
                }
                Text("AUTO memakai mediacodec (hardware HP) jika tersedia.",
                    color = MUTED, fontSize = 11.sp, modifier = Modifier.padding(top = 6.dp))
                Spacer(Modifier.height(14.dp))
                FieldLabel("HW DECODE (MEDIACODEC)")
                ChipRow(
                    listOf("1" to "ON — decode hardware, lebih ringan", "0" to "OFF — decode software"),
                    if (cfg.hwaccel) "1" else "0",
                ) { onChange(cfg.copy(hwaccel = it == "1")) }
                Text("ON meringankan CPU HP secara besar — disarankan ON.",
                    color = MUTED, fontSize = 11.sp, modifier = Modifier.padding(top = 6.dp))
            } else {
                Spacer(Modifier.height(10.dp))
                Text("COPY tidak mengubah resolusi, fps, maupun bitrate dari PC.",
                    color = MUTED, fontSize = 11.sp)
            }
        }
        Spacer(Modifier.height(12.dp))

        if (cfg.mode == "encode") {
            SettingCard("Kualitas Video") {
                FieldLabel("RESOLUSI OUTPUT HP")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Chip("1080×1920 Vertikal", cfg.scale == "1080v") { onChange(cfg.copy(scale = "1080v")) }
                    Chip("1920×1080 Horizontal", cfg.scale == "1080h") { onChange(cfg.copy(scale = "1080h")) }
                    Chip("720×1280 Vertikal", cfg.scale == "720v") { onChange(cfg.copy(scale = "720v")) }
                    Chip("1280×720 Horizontal", cfg.scale == "720h") { onChange(cfg.copy(scale = "720h")) }
                    Chip("Asli (ikut PC)", cfg.scale == "asli") { onChange(cfg.copy(scale = "asli")) }
                }
                Spacer(Modifier.height(14.dp))
                FieldLabel("FRAME RATE")
                ChipRow(listOf("30" to "30 fps", "60" to "60 fps"), cfg.fps.toString()) {
                    val v = it.toIntOrNull() ?: 60
                    fpsText = v.toString()
                    onChange(cfg.copy(fps = v))
                }
                Spacer(Modifier.height(8.dp))
                RelayField(fpsText, "FPS kustom") { value ->
                    fpsText = value.filter { it.isDigit() }.take(3)
                    fpsText.toIntOrNull()?.takeIf { it in 10..120 }?.let {
                        onChange(cfg.copy(fps = it))
                    }
                }
                Spacer(Modifier.height(14.dp))
                FieldLabel("BITRATE (KBPS)")
                RelayField(bitrateText, "6500") { value ->
                    bitrateText = value.filter { it.isDigit() }.take(6)
                    bitrateText.toIntOrNull()?.takeIf { it in 200..30000 }?.let {
                        onChange(cfg.copy(bitrate = it))
                    }
                }
                Text("4500 untuk 720p60 · 6500–8000 untuk 1080p60.",
                    color = MUTED, fontSize = 11.sp, modifier = Modifier.padding(top = 6.dp))
                Spacer(Modifier.height(14.dp))
                FieldLabel("PRESET CPU - KHUSUS LIBX264")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Chip("fast", cfg.preset == "fast") { onChange(cfg.copy(preset = "fast")) }
                    Chip("faster", cfg.preset == "faster") { onChange(cfg.copy(preset = "faster")) }
                    Chip("veryfast - jernih", cfg.preset == "veryfast") { onChange(cfg.copy(preset = "veryfast")) }
                    Chip("superfast - seimbang", cfg.preset == "superfast") { onChange(cfg.copy(preset = "superfast")) }
                    Chip("ultrafast - ringan", cfg.preset == "ultrafast") { onChange(cfg.copy(preset = "ultrafast")) }
                }
            }
            Spacer(Modifier.height(12.dp))
        }
        Spacer(Modifier.height(14.dp))
        if (!isGpuEncoder) {
            SettingCard("Filter Video") {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Chip("Lanczos", cfg.filter == "lanczos") { onChange(cfg.copy(filter = "lanczos")) }
                    Chip("Bilinear", cfg.filter == "bilinear") { onChange(cfg.copy(filter = "bilinear")) }
                    Chip("Off", cfg.filter == "off") { onChange(cfg.copy(filter = "off")) }
                }
                Text("Lanczos: sharp tapi CPU lebih",
                    color = MUTED, fontSize = 10.sp, modifier = Modifier.padding(top = 6.dp))
                Text("Bilinear: seimbang (default)",
                    color = MUTED, fontSize = 10.sp, modifier = Modifier.padding(top = 6.dp))
                Text("Off: tanpa filter scaler",
                    color = MUTED, fontSize = 10.sp, modifier = Modifier.padding(top = 6.dp))
            }
            Spacer(Modifier.height(12.dp))
        }

        SettingCard("Koneksi PC → HP") {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.width(150.dp)) {
                    FieldLabel("PORT LOKAL")
                    RelayField(portText, "1935") { value ->
                        portText = value.filter { it.isDigit() }.take(5)
                        portText.toIntOrNull()?.takeIf { it in 1024..65535 }?.let {
                            onChange(cfg.copy(localPort = it))
                        }
                    }
                }
                Column(Modifier.width(170.dp)) {
                    FieldLabel("STREAM KEY LOKAL")
                    RelayField(keyText, "tes") { value ->
                        keyText = value.trim()
                        onChange(cfg.copy(localKey = keyText.ifEmpty { "tes" }))
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            Box(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(BG)
                    .border(1.dp, BORDER, RoundedCornerShape(12.dp))
                    .padding(horizontal = 12.dp, vertical = 10.dp)
            ) {
                Text(
                    "rtmp://<IP-HP>:${cfg.localPort}/live/${cfg.localKey}",
                    color = LIME, fontSize = 12.sp, fontFamily = FontFamily.Monospace,
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
            }
            Spacer(Modifier.height(14.dp))
            FieldLabel("LOG MODE")
            ChipRow(listOf("info" to "INFO — detail", "warning" to "WARNING — ringkas"), cfg.logMode) {
                onChange(cfg.copy(logMode = it))
            }
        }
        Spacer(Modifier.height(12.dp))

        SettingCard("Kontrol Engine PC") {
            FieldLabel("ALAMAT ENGINE CONTROL (PC)")
            RelayField(engineBaseText, "http://192.168.0.142:8770") { value ->
                engineBaseText = value.trim()
                onEngineBase(engineBaseText)
            }
            Text(
                "Server engine_control.py di PC (port 8770). Kosongkan = otomatis .142 di subnet HP.",
                color = MUTED, fontSize = 11.sp, modifier = Modifier.padding(top = 6.dp),
                lineHeight = 16.sp,
            )
        }
        Spacer(Modifier.height(20.dp))
    }
}

@Composable
private fun SettingCard(title: String, content: @Composable () -> Unit) {
    Card(
        colors = CardDefaults.cardColors(containerColor = SURFACE),
        shape = RoundedCornerShape(24.dp),
        modifier = Modifier.fillMaxWidth().border(1.dp, BORDER, RoundedCornerShape(24.dp)),
    ) {
        Column(Modifier.padding(16.dp)) {
            Text(title, color = TEXT, fontSize = 15.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(12.dp))
            content()
        }
    }
}

@Composable
private fun FieldLabel(text: String) {
    Text(text, color = MUTED, fontSize = 10.sp, fontWeight = FontWeight.Bold,
        letterSpacing = 1.sp)
    Spacer(Modifier.height(7.dp))
}

@Composable
private fun RelayField(value: String, hint: String = "", onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        modifier = Modifier.fillMaxWidth(),
        singleLine = true,
        shape = RoundedCornerShape(16.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedTextColor = TEXT, unfocusedTextColor = TEXT,
            focusedBorderColor = RED, unfocusedBorderColor = BORDER,
            focusedContainerColor = SURFACE2, unfocusedContainerColor = SURFACE2,
            focusedLabelColor = LIME, unfocusedLabelColor = MUTED,
            cursorColor = RED,
            focusedPlaceholderColor = MUTED, unfocusedPlaceholderColor = MUTED,
        ),
        label = { Text(hint.ifEmpty { "…" }, fontSize = 12.sp) },
    )
}

@Composable
private fun Chip(label: String, selected: Boolean, onClick: () -> Unit) {
    Text(
        label,
        color = if (selected) Color.White else TEXT,
        fontSize = 12.sp,
        fontWeight = if (selected) FontWeight.Bold else FontWeight.Normal,
        modifier = Modifier.clip(RoundedCornerShape(999.dp))
            .background(if (selected) RED else SURFACE2)
            .border(1.dp, if (selected) RED else BORDER, RoundedCornerShape(999.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 9.dp),
    )
}

@Composable
private fun ChipRow(
    options: List<Pair<String, String>>,
    selected: String,
    onSelect: (String) -> Unit,
) {
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        for ((value, label) in options) {
            Chip(label, value == selected) { onSelect(value) }
        }
    }
}
