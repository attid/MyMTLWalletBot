package io.github.attid.mtl.testnet

import android.app.Activity
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricManager.Authenticators.BIOMETRIC_STRONG
import android.hardware.biometrics.BiometricPrompt
import android.os.CancellationSignal
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.webkit.WebView
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import java.security.KeyStore
import java.util.UUID
import javax.crypto.KeyGenerator
import javax.crypto.Mac

internal class BiometricAccess(private val activity: Activity) {
    private val store by lazy { KeyStore.getInstance("AndroidKeyStore").apply { load(null) } }
    private var active: CancellationSignal? = null

    fun attach(view: WebView, origin: String) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        WebViewCompat.addWebMessageListener(view, "mtlBiometric", setOf(origin)) {
            _, message, source, mainFrame, reply ->
            if (!mainFrame || source.toString().trimEnd('/') != origin) return@addWebMessageListener
            val data = message.data ?: return@addWebMessageListener
            if (data.length > 512) return@addWebMessageListener
            val request = runCatching { JSONObject(data) }.getOrNull() ?: return@addWebMessageListener
            fun respond(value: String) {
                if (!activity.isDestroyed)
                    reply.postMessage(JSONObject().put("token", request.optString("token"))
                        .put("value", value).toString())
            }
            try {
                handle(request, ::respond)
            } catch (_: Exception) {
                respond("")
            }
        }
    }

    fun cancel() {
        active?.cancel()
    }

    private fun handle(request: JSONObject, respond: (String) -> Unit) {
        val op = request.getString("op")
        if (op == "available") {
            val manager = activity.getSystemService(BiometricManager::class.java)
            respond(if (manager.canAuthenticate(BIOMETRIC_STRONG) == BiometricManager.BIOMETRIC_SUCCESS) "yes" else "")
            return
        }
        require(active == null)
        val account = request.getString("account")
        require(account.matches(Regex("G[A-Z2-7]{55}")))
        val id = request.getString("id")
        require(UUID.fromString(id).toString() == id)
        val network = if (BuildConfig.TESTNET) "Testnet" else "Mainnet"
        val alias = "mtl.${network.lowercase()}.$account.$id"
        if (op == "delete") {
            store.deleteEntry(alias)
            respond("ok")
            return
        }
        require(op == "enroll" || op == "unlock")
        val enrolling = op == "enroll"
        if (enrolling) {
            require(!store.containsAlias(alias))
            val spec = KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                .setKeySize(256)
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
                .setInvalidatedByBiometricEnrollment(true)
                .build()
            KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256, "AndroidKeyStore")
                .apply { init(spec) }.generateKey()
        }
        val signal = CancellationSignal()
        active = signal
        fun finish(value: String) {
            if (active !== signal) return
            active = null
            if (enrolling && value.isEmpty()) runCatching { store.deleteEntry(alias) }
            respond(value)
        }
        try {
            val mac = Mac.getInstance("HmacSHA256").apply { init(store.getKey(alias, null)) }
            val prompt = BiometricPrompt.Builder(activity)
                .setTitle(if (enrolling) "Настроить быстрый вход" else "Открыть кошелёк")
                .setSubtitle("$network · " + account.takeLast(8))
                .setAllowedAuthenticators(BIOMETRIC_STRONG)
                .setNegativeButton("Отмена", activity.mainExecutor) { _, _ -> finish("") }
                .build()
            prompt.authenticate(BiometricPrompt.CryptoObject(mac), signal, activity.mainExecutor,
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationError(code: Int, message: CharSequence) = finish("")

                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (signal.isCanceled || result.cryptoObject?.mac !== mac) return finish("")
                        val value = runCatching {
                            Base64.encodeToString(mac.doFinal(alias.toByteArray()), Base64.NO_WRAP)
                        }.getOrDefault("")
                        finish(value)
                    }
                })
        } catch (_: Exception) {
            finish("")
        }
    }
}
