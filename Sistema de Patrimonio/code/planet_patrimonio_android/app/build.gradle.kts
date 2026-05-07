import org.gradle.api.GradleException

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val appUrlDebug = providers.gradleProperty("APP_URL_DEBUG").orElse("http://192.168.11.9:5000")
val appUrlRelease = providers.gradleProperty("APP_URL_RELEASE").orElse("https://patrimonio.seudominio.com")
if (!appUrlRelease.get().startsWith("https://", ignoreCase = true)) {
    throw GradleException("APP_URL_RELEASE deve usar HTTPS em builds de produção.")
}

android {
    namespace = "com.planet.patrimonio.mobile"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.planet.patrimonio.mobile"
        minSdk = 24
        targetSdk = 35
        versionCode = 4
        versionName = "1.3.0"
        buildConfigField("String", "APP_URL_EMULATOR", "\"${appUrlDebug.get()}\"")
        buildConfigField("String", "APP_URL_DEVICE", "\"${appUrlRelease.get()}\"")

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
            manifestPlaceholders["usesCleartextTraffic"] = "true"
        }
        release {
            isMinifyEnabled = false
            manifestPlaceholders["usesCleartextTraffic"] = "false"
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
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
        buildConfig = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.core:core-splashscreen:1.0.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.activity:activity-ktx:1.9.2")
    implementation("androidx.constraintlayout:constraintlayout:2.1.4")
    implementation("androidx.recyclerview:recyclerview:1.3.2")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
}
