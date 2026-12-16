import java.net.URI

plugins {
    id("com.android.application") version "8.10.1"
    id("org.jetbrains.kotlin.android") version "2.2.0"
}

val registryOrigin = providers.gradleProperty("vibedashRegistryOrigin").orElse("").get()
if (registryOrigin.isNotEmpty()) {
    val url = URI(registryOrigin)
    require(url.scheme == "https" && url.host != null && url.userInfo == null &&
        url.path in listOf("", "/") && url.rawPath in listOf("", "/") &&
        url.query == null && url.fragment == null) {
        "vibedashRegistryOrigin must be an HTTPS origin."
    }
}

android {
    namespace = "com.vibedash.runtime"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.vibedash.runtime"
        minSdk = 30
        targetSdk = 36
        versionCode = 10
        versionName = "0.3.6"
        buildConfigField("String", "REGISTRY_ORIGIN", "\"$registryOrigin\"")
    }

    buildFeatures { buildConfig = true }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    implementation("androidx.core:core:1.15.0")
    implementation("com.google.zxing:core:3.5.4")
}
