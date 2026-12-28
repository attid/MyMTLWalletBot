plugins {
    id("com.android.application") version "9.3.1"
}

dependencies {
    implementation("androidx.webkit:webkit:1.14.0")
}

val testnetCode = providers.gradleProperty("testnetVersionCode").orElse("1").get().toInt()

val walletMode = "testnet"
android {
    buildFeatures { buildConfig = true }
    namespace = "io.github.attid.mtl.testnet"
    compileSdk = 36
    defaultConfig {
        buildConfigField("boolean", "TESTNET", (walletMode == "testnet").toString())
        minSdk = 30
        targetSdk = 36
        versionCode = testnetCode
        versionName = "0.1.$testnetCode"
    }
    sourceSets["main"].assets.directories.add("build/wallet")
}

val buildWallet = tasks.register<Exec>("buildWallet") {
    workingDir("../pwa")
    environment("VITE_ANDROID", "1")
    commandLine("pnpm", "exec", "vite", "build", "--mode", walletMode)
}

val packageWallet = tasks.register<Sync>("packageWallet") {
    dependsOn(buildWallet)
    from("build/site")
    exclude("service-worker.js")
    into(layout.buildDirectory.dir("wallet"))
    doLast {
        val html = destinationDir.resolve("index.html").readText()
        check("https://horizon-testnet.stellar.org" in html &&
            "https://horizon.stellar.org" !in html && "serviceWorker" !in html)
    }
}

tasks.named("preBuild") { dependsOn(packageWallet) }
