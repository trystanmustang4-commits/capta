import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// Mesma versão do app de Windows (capta/__init__.py)
val appVersion: String = Regex("""__version__\s*=\s*"([^"]+)"""")
    .find(rootProject.file("../capta/__init__.py").readText())!!.groupValues[1]
val appVersionCode: Int = appVersion.split(".").map { it.filter(Char::isDigit).toIntOrNull() ?: 0 }
    .let { (it + listOf(0, 0, 0)).take(3) }.let { it[0] * 10000 + it[1] * 100 + it[2] }
val updateRepo: String = (project.findProperty("updateRepo") as String?) ?: Regex("""UPDATE_REPO\s*=\s*"([^"]*)"""")
    .find(rootProject.file("../capta/__init__.py").readText())!!.groupValues[1]

// Chave de assinatura: fora do repositório (variável CAPTA_SIGNING ou ../../Capta-assinatura)
val signingFile = file(System.getenv("CAPTA_SIGNING") ?: "../../../Capta-assinatura/keystore.properties")
val signingProps = Properties().apply { if (signingFile.exists()) signingFile.inputStream().use { load(it) } }

android {
    namespace = "app.capta"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.capta"
        minSdk = 26
        targetSdk = 36
        versionCode = appVersionCode
        versionName = appVersion
        buildConfigField("String", "UPDATE_REPO", "\"$updateRepo\"")
    }

    signingConfigs {
        if (signingProps.isNotEmpty()) {
            create("release") {
                storeFile = signingFile.parentFile.resolve(signingProps.getProperty("storeFile"))
                storePassword = signingProps.getProperty("storePassword")
                keyAlias = signingProps.getProperty("keyAlias")
                keyPassword = signingProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }

    splits {
        abi {
            isEnable = true
            reset()
            include("arm64-v8a", "armeabi-v7a", "x86_64", "x86")
            isUniversalApk = true
        }
    }

    packaging {
        jniLibs { useLegacyPackaging = true }   // youtubedl-android extrai os binários nativos
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlin { jvmToolchain(17) }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

// Nomes dos APKs: Capta-<versão>-<abi>.apk (o atualizador procura por esse padrão)
android.applicationVariants.all {
    val v = this
    outputs.all {
        val o = this as com.android.build.gradle.internal.api.BaseVariantOutputImpl
        val abi = o.getFilter("ABI") ?: "universal"
        o.outputFileName = "Capta-${v.versionName}-$abi.apk"
    }
}

dependencies {
    val ytdl = "0.18.1"
    implementation("io.github.junkfood02.youtubedl-android:library:$ytdl")
    implementation("io.github.junkfood02.youtubedl-android:ffmpeg:$ytdl")

    implementation(platform("androidx.compose:compose-bom:2025.10.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.activity:activity-compose:1.11.0")
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.4")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
}