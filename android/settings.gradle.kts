pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = if (providers.gradleProperty("walletMode").orNull == "mainnet") "mtl" else "mtl-testnet"
