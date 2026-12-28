plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.peyxdev.relaylive"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.peyxdev.relaylive"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        // HP tujuan arm64 (Redmi). Membatasi ABI membuat APK jauh lebih kecil
        // karena FFmpegKit membawa native library per ABI.
        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    signingConfigs {
        // Keystore TIDAK ikut repo. Set env RELAY_KEYSTORE ke file .keystore
        // lokal, contoh (PowerShell):
        //   $env:RELAY_KEYSTORE = "D:\path\debug.keystore"
        // Config release hanya dibuat bila file keystore-nya ada.
        val relKey = System.getenv("RELAY_KEYSTORE") ?: "debug.keystore"
        val relFile = file(relKey)
        if (relFile.exists()) {
            create("release") {
                storeFile = relFile
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
        debug {
            // Bila RELAY_KEYSTORE diset, debug ikut signing yang sama agar bisa
            // menimpa release tanpa ganti tanda tangan; jika tidak, pakai
            // signing debug bawaan AGP.
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        isCoreLibraryDesugaringEnabled = true
    }
    kotlinOptions { jvmTarget = "17" }

    buildFeatures { compose = true }

    packaging {
        resources { excludes += "/META-INF/{AL2.0,LGPL2.1}" }
        jniLibs { useLegacyPackaging = true }
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.09.03")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.2")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.3")

    // FFmpeg native (pengganti ffmpeg di Termux): listen RTMP + tee ke banyak
    // tujuan, encoder h264_mediacodec dan libx264, filter scale/lanczos.
    implementation("dev.ffmpegkit-maintained:ffmpeg-kit-full-gpl:7.1.6")
    // POM varian maintained tidak menyertakan dependensi ini, padahal
    // FFmpegKitConfig membutuhkannya (crash NoClassDefFoundError tanpanya).
    implementation("com.arthenica:smart-exception-java:0.2.1")
}
