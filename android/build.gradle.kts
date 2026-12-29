plugins {
    id("com.android.application") version "9.3.1"
}

dependencies {
    implementation("androidx.webkit:webkit:1.14.0")
}

val walletMode = providers.gradleProperty("walletMode").orElse("testnet").get()
require(walletMode == "testnet" || walletMode == "mainnet")
val testnet = walletMode == "testnet"
val versionProperty = if (testnet) "testnetVersionCode" else "mainnetVersionCode"
val walletCode = providers.gradleProperty(versionProperty).orElse("1").get().toInt()
if (!testnet) layout.buildDirectory.set(file("build-mainnet"))

android {
    buildFeatures { buildConfig = true }
    namespace = "io.github.attid.mtl.testnet"
    compileSdk = 36
    defaultConfig {
        buildConfigField("boolean", "TESTNET", testnet.toString())
        applicationId = if (testnet) "io.github.attid.mtl.testnet" else "io.github.attid.mtl"
        manifestPlaceholders["walletLabel"] = if (testnet) "MTL Wallet Testnet" else "MTL Wallet"
        minSdk = 30
        targetSdk = 36
        versionCode = walletCode
        versionName = if (testnet) "0.1.$walletCode" else "1.0.$walletCode"
    }
    sourceSets["main"].res.directories.add("src/$walletMode/res")
    sourceSets["main"].assets.directories.add(layout.buildDirectory.dir("wallet").get().asFile.path)
}

val buildWallet = tasks.register<Exec>("buildWallet") {
    workingDir("../pwa")
    environment("VITE_ANDROID", "1")
    environment("ANDROID_SITE", layout.buildDirectory.dir("site").get().asFile.path)
    commandLine("pnpm", "exec", "vite", "build", "--mode", walletMode)
}

val packageWallet = tasks.register<Sync>("packageWallet") {
    dependsOn(buildWallet)
    from(layout.buildDirectory.dir("site"))
    exclude("service-worker.js")
    into(layout.buildDirectory.dir("wallet"))
    doLast {
        val html = destinationDir.resolve("index.html").readText()
        check(("https://horizon-testnet.stellar.org" in html) == testnet)
        check(("https://horizon.stellar.org" in html) == !testnet)
        check("serviceWorker" !in html)
    }
}

tasks.named("preBuild") { dependsOn(packageWallet) }
