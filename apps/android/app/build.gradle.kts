import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

// Ondertekenen voor een release: keystore.properties naast settings.gradle.kts (niet in git), of
// de omgeving (CI): PLATFORM_KEYSTORE, PLATFORM_KEYSTORE_PASSWORD, PLATFORM_KEY_ALIAS,
// PLATFORM_KEY_PASSWORD. Zonder: alleen een debug-build.
val signing = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
fun secret(key: String, env: String): String? = signing.getProperty(key) ?: System.getenv(env)

android {
    namespace = "org.platform.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.platform.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 74
        versionName = "0.8.5"
        // MapLibre (Navigatie) brengt eigen code per processor mee: alleen wat telefoons, tv's
        // en de emulator gebruiken (scheelt een kleine 15 MB)
        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64")
        }
    }

    val store = secret("storeFile", "PLATFORM_KEYSTORE")
    signingConfigs {
        // Een vaste debug-sleutel in het repo (geen geheim: alleen voor de debug-APK). Zonder
        // maakt elke CI-run een eigen sleutel en installeert een nieuwe APK niet over de oude.
        getByName("debug") {
            storeFile = rootProject.file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
        if (store != null) {
            create("release") {
                storeFile = file(store)
                storePassword = secret("storePassword", "PLATFORM_KEYSTORE_PASSWORD")
                keyAlias = secret("keyAlias", "PLATFORM_KEY_ALIAS")
                keyPassword = secret("keyPassword", "PLATFORM_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            if (store != null) signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")

    implementation("androidx.core:core-ktx:1.20.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.navigation:navigation-compose:2.10.2")
    implementation("androidx.security:security-crypto:1.1.0")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    implementation("androidx.documentfile:documentfile:1.1.0")
    // Gesprekken (0.3.0): de token-brug alleen voor de origin van het platform (addWebMessageListener)
    implementation("androidx.webkit:webkit:1.12.1")

    implementation("androidx.media3:media3-exoplayer:1.5.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.5.1")
    implementation("androidx.media3:media3-ui:1.5.1")
    implementation("androidx.media3:media3-session:1.5.1")
    implementation("androidx.media3:media3-cast:1.5.1")
    // Chromecast: de cast-knop en het kiezen van een toestel
    implementation("com.google.android.gms:play-services-cast-framework:21.5.0")
    implementation("androidx.mediarouter:mediarouter:1.9.1")
    implementation("androidx.appcompat:appcompat:1.8.0")
    // App-vergrendeling (0.2.43)
    implementation("androidx.biometric:biometric:1.4.0")

    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("io.coil-kt:coil-compose:2.7.0")

    // Navigatie (0.6.0): de kaart, ook offline uit een PMTiles-bestand (pmtiles://file://)
    implementation("org.maplibre.gl:android-sdk:12.3.0")
    // Navigatie in Android Auto (0.7.0): Car App Library, NavigationTemplate
    implementation("androidx.car.app:app:1.4.0")

    testImplementation("junit:junit:4.13.2")
}
