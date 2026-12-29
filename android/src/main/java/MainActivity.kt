package io.github.attid.mtl.testnet

import android.app.Activity
import android.Manifest.permission.CAMERA
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager.PERMISSION_GRANTED
import android.net.Uri
import android.os.Process
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import org.json.JSONObject
import android.os.Bundle
import android.view.WindowInsets
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import java.io.IOException

private const val CAMERA_CODE = 1
private const val FILE_CODE = 2
private val HOME = if (BuildConfig.TESTNET) "https://appassets.androidplatform.net/" else "https://app.eurmtl.me/"
private val HORIZON = if (BuildConfig.TESTNET) "horizon-testnet.stellar.org" else "horizon.stellar.org"
private val telegram = Regex("https://t[.]me/[a-zA-Z0-9_]{2,29}[bB][oO][tT][?]start=(pwa|key|copy)_[a-zA-Z0-9_-]{1,60}")

class MainActivity : Activity() {
    private lateinit var wallet: WebView
    private val biometric = BiometricAccess(this)
    private val backup = BackupExport(this)
    private var camera: PermissionRequest? = null
    private var picker: ValueCallback<Array<Uri>>? = null
    private var loaded = false
    private var pendingLink: String? = null

    private val chrome = object : WebChromeClient() {
        override fun onPermissionRequest(request: PermissionRequest) {
            if (request.origin.toString().trimEnd('/') != HOME.dropLast(1) ||
                request.resources.singleOrNull() != PermissionRequest.RESOURCE_VIDEO_CAPTURE ||
                camera != null || wallet.url != HOME) {
                request.deny()
            } else if (checkSelfPermission(CAMERA) == PERMISSION_GRANTED) {
                request.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE))
            } else {
                camera = request
                requestPermissions(arrayOf(CAMERA), CAMERA_CODE)
            }
        }

        override fun onPermissionRequestCanceled(request: PermissionRequest) {
            if (camera === request) camera = null
        }

        override fun onShowFileChooser(
            view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams
        ): Boolean {
            if (picker != null || view.url != HOME || params.mode != FileChooserParams.MODE_OPEN)
                return false
            val document = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = "*/*"
                val types = params.acceptTypes.filter { it.isNotBlank() }
                if (types.isNotEmpty()) putExtra(Intent.EXTRA_MIME_TYPES, types.toTypedArray())
            }
            try {
                startActivityForResult(document, FILE_CODE)
                picker = callback
            } catch (_: ActivityNotFoundException) {
                callback.onReceiveValue(null)
            }
            return true
        }
    }

    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, permissions, results)
        if (code != CAMERA_CODE) return
        val request = camera ?: return
        camera = null
        if (results.singleOrNull() == PERMISSION_GRANTED && wallet.url == HOME)
            request.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE))
        else request.deny()
    }

    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        super.onActivityResult(code, result, data)
        if (code == BackupExport.REQUEST) return backup.complete(result, data?.data)
        if (code != FILE_CODE) return
        val callback = picker ?: return
        picker = null
        val uri = data?.data
        val valid = result == RESULT_OK && uri?.scheme == "content" &&
            checkUriPermission(uri, Process.myPid(), Process.myUid(),
                Intent.FLAG_GRANT_READ_URI_PERMISSION) == PERMISSION_GRANTED
        callback.onReceiveValue(if (valid) arrayOf(uri) else null)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        receiveLink(intent)
    }

    private fun receiveLink(intent: Intent) {
        if (intent.action != Intent.ACTION_VIEW) return
        val link = intent.dataString ?: return
        if (link.length > 98304 || !(link.startsWith("web+stellar:pay?") ||
            link.startsWith("web+stellar:tx?"))) return
        pendingLink = link
        deliverLink()
    }

    private fun deliverLink() {
        val link = pendingLink ?: return
        if (!loaded || wallet.url != HOME) return
        pendingLink = null
        // Hydration can finish after onPageFinished. Keep the value until the page consumes it.
        wallet.evaluateJavascript(
            "window.mtlLink = ${JSONObject.quote(link)}; window.dispatchEvent(new Event('mtl-link'));",
            null
        )
    }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE)
        wallet = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            if (!BuildConfig.TESTNET && WebViewFeature.isFeatureSupported(WebViewFeature.WEB_AUTHENTICATION)) {
                WebSettingsCompat.setWebAuthenticationSupport(
                    settings, WebSettingsCompat.WEB_AUTHENTICATION_SUPPORT_FOR_APP
                )
            }
            webChromeClient = chrome
            webViewClient = WalletClient {
                loaded = true
                deliverLink()
            }
            setOnApplyWindowInsetsListener { view, insets ->
                val edges = insets.getInsets(WindowInsets.Type.systemBars() or
                    WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                view.setPadding(edges.left, edges.top, edges.right, edges.bottom)
                insets
            }
        }
        biometric.attach(wallet, HOME.dropLast(1))
        backup.attach(wallet, HOME.dropLast(1))
        setContentView(wallet)
        if (state == null) receiveLink(intent)
        wallet.loadUrl(HOME)
    }

    override fun onStop() {
        biometric.cancel()
        if (loaded && wallet.url == HOME) {
            wallet.evaluateJavascript("window.dispatchEvent(new Event('mtl-lock'))", null)
        }
        super.onStop()
    }

    override fun onDestroy() {
        camera?.deny()
        picker?.onReceiveValue(null)
        (wallet.parent as? android.view.ViewGroup)?.removeView(wallet)
        wallet.destroy()
        super.onDestroy()
    }
}

private class WalletClient(private val ready: () -> Unit) : WebViewClient() {
    override fun onPageFinished(view: WebView, url: String) {
        if (url == HOME) ready()
    }

    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
        val url = request.url.toString()
        if (!BuildConfig.TESTNET && request.isForMainFrame && request.hasGesture() &&
            view.url == HOME && telegram.matches(url)) {
            try {
                view.context.startActivity(Intent(Intent.ACTION_VIEW, request.url))
            } catch (_: ActivityNotFoundException) {
                // The pairing code remains visible for manual entry.
            }
        }
        return url != HOME
    }

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val uri = request.url
        if (!request.isForMainFrame && uri.scheme == "https" &&
            uri.authority == HORIZON) return null
        if (!BuildConfig.TESTNET && !request.isForMainFrame &&
            uri.toString().startsWith(HOME + "api/v1/") &&
            (request.method == "GET" || request.method == "POST")) return null

        if (!uri.toString().startsWith(HOME) || request.method != "GET") return missing()
        val path = uri.path?.removePrefix("/")?.ifEmpty { "index.html" } ?: return missing()
        if (path.startsWith("/") || ".." in path) return missing()
        val mime = when (path.substringAfterLast('.')) {
            "html" -> "text/html"
            "js" -> "text/javascript"
            "css" -> "text/css"
            "png" -> "image/png"
            "json" -> "application/json"
            "webmanifest" -> "application/manifest+json"
            "wasm" -> "application/wasm"
            else -> return missing()
        }
        return try {
            WebResourceResponse(mime, null, view.context.assets.open(path))
        } catch (_: IOException) {
            missing()
        }
    }

    private fun missing() = WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", emptyMap(), null)
}
