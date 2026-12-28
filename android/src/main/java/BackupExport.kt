package io.github.attid.mtl.testnet

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.webkit.WebView
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONArray
import org.json.JSONObject

internal class BackupExport(private val activity: Activity) {
    companion object {
        const val REQUEST = 3
    }

    private class Pending(val box: String, val reply: (String) -> Unit)
    private var pending: Pending? = null

    fun attach(view: WebView, origin: String) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        WebViewCompat.addWebMessageListener(view, "mtlBackup", setOf(origin)) {
            _, message, source, mainFrame, reply ->
            if (!mainFrame || source.toString().trimEnd('/') != origin) return@addWebMessageListener
            val data = message.data ?: return@addWebMessageListener
            if (data.length > 2048) return@addWebMessageListener
            val request = runCatching { JSONObject(data) }.getOrNull() ?: return@addWebMessageListener
            val box = request.optString("box")
            fun respond(status: String) {
                if (!activity.isDestroyed) reply.postMessage(JSONObject()
                    .put("token", request.optString("token")).put("value", status).toString())
            }
            val fields = runCatching { JSONArray(box) }.getOrNull()
            if (pending != null || box.length >= 1024 || fields?.length() != 6 ||
                fields.optString(0) != (if (BuildConfig.TESTNET) "testnet-v1" else "stellar-v1") || fields.optString(1) != "backup") {
                respond("error")
                return@addWebMessageListener
            }
            pending = Pending(box, ::respond)
            try {
                activity.startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "application/json"
                    putExtra(Intent.EXTRA_TITLE, "mtl-wallet.json")
                }, REQUEST)
            } catch (_: Exception) {
                pending = null
                respond("error")
            }
        }
    }

    fun complete(result: Int, uri: Uri?) {
        val export = pending ?: return
        pending = null
        if (result == Activity.RESULT_CANCELED) return export.reply("cancel")
        if (result != Activity.RESULT_OK || uri == null || uri.scheme != "content")
            return export.reply("error")
        Thread {
            val saved = runCatching {
                val stream = requireNotNull(activity.contentResolver.openOutputStream(uri, "wt"))
                stream.use { it.write(export.box.toByteArray()) }
            }.isSuccess
            activity.runOnUiThread { export.reply(if (saved) "saved" else "error") }
        }.start()
    }
}
