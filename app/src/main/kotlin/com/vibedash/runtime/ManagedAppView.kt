package com.vibedash.runtime

import android.annotation.SuppressLint
import android.content.Context
import android.webkit.ConsoleMessage
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.File
import java.security.MessageDigest

/** App HTML is never loaded with a registry credential or on a credential-bearing origin. */
@SuppressLint("SetJavaScriptEnabled")
internal class ManagedAppView(context: Context) : WebView(context) {
    data class Package(val id: String, val appId: String, val html: String, val digest: String, val file: File)

    fun show(app: Package, identity: String, ready: () -> Unit, failed: (String) -> Unit) {
        val origin = origin(identity, app.appId)
        val entry = "$origin/index.html"
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            blockNetworkLoads = true
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(false)
            mediaPlaybackRequiresUserGesture = true
            cacheMode = WebSettings.LOAD_NO_CACHE
        }
        // Unique native-intercepted origin per device/app. Nothing resolves this host over a network.
        // allow-same-origin enables per-app localStorage; code cannot access portal or another app's origin.
        val policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; " +
            "img-src data: blob:; media-src data: blob:; font-src data:; connect-src 'none'; " +
            "worker-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; " +
            "sandbox allow-scripts allow-same-origin; frame-ancestors 'none'"
        var broken = false
        fun fail(code: String) { if (!broken) { broken = true; post { failed(code) } } }
        webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(message: ConsoleMessage): Boolean {
                if (message.messageLevel() == ConsoleMessage.MessageLevel.ERROR &&
                    (message.message().contains("Uncaught") || message.message().contains("SyntaxError"))) {
                    fail("app_script_error")
                }
                // Do not forward user app data or console output to the registry/logs.
                return true
            }
        }
        setDownloadListener { _, _, _, _, _ -> /* Downloads are not an app capability. */ }
        webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
                return if (request.isForMainFrame && request.url.toString() == entry) {
                    WebResourceResponse("text/html", "utf-8", 200, "OK", mapOf(
                        "Content-Security-Policy" to policy, "Cache-Control" to "no-store",
                        "X-Content-Type-Options" to "nosniff", "Referrer-Policy" to "no-referrer",
                        "X-DNS-Prefetch-Control" to "off",
                        "Permissions-Policy" to "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
                    ), ByteArrayInputStream(("<!doctype html><script>" + BOOTSTRAP + "</script>\n" + app.html).toByteArray(Charsets.UTF_8)))
                } else {
                    WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), ByteArrayInputStream(ByteArray(0)))
                }
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean = true

            override fun onPageFinished(view: WebView, url: String) {
                if (url != entry || broken) return
                view.evaluateJavascript("""
                    (() => !!document.body && (document.body.innerText.trim().length > 0 ||
                      [...document.querySelectorAll('img,canvas,svg')].some(e => {
                        const r=e.getBoundingClientRect(); return r.width>0 && r.height>0;
                      })))()
                """.trimIndent()) { result ->
                    if (broken) return@evaluateJavascript
                    if (result != "true") { fail("dashboard_empty"); return@evaluateJavascript }
                    view.postVisualStateCallback(0, object : VisualStateCallback() {
                        override fun onComplete(requestId: Long) { if (!broken) ready() }
                    })
                }
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) fail("network_error")
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                fail("renderer_exited")
                return true
            }
        }
        loadUrl(entry)
    }

    companion object {
        private const val BOOTSTRAP = "(function(){['RTCPeerConnection','webkitRTCPeerConnection','mozRTCPeerConnection','RTCIceGatherer','RTCIceTransport','RTCDtlsTransport','WebTransport','ShadowRealm'].forEach(function(name){Object.defineProperty(window,name,{value:undefined,writable:false,configurable:false});});})();"
        const val MAX_HTML_BYTES = 1024 * 1024
        const val MIN_WEBVIEW_MAJOR = 120
        fun supported(): Boolean = (getCurrentWebViewPackage()?.versionName?.substringBefore('.')?.toIntOrNull() ?: 0) >= MIN_WEBVIEW_MAJOR

        fun origin(identity: String, appId: String): String {
            val hash = MessageDigest.getInstance("SHA-256").digest("$identity:$appId".toByteArray())
                .joinToString("") { "%02x".format(it) }
            return "https://app-${hash.take(48)}.invalid"
        }

        fun read(file: File, expectedId: String): Package {
            check(file.length() in 1..(8L * MAX_HTML_BYTES))
            val data = JSONObject(file.readText(Charsets.UTF_8))
            val id = data.getString("id")
            val appId = data.getString("app_id")
            val html = data.getString("html")
            val bytes = html.toByteArray(Charsets.UTF_8)
            val digest = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
            check(id == expectedId && appId.matches(Regex("[a-f0-9]{32}")))
            check(bytes.size in 1..MAX_HTML_BYTES && bytes.size == data.getInt("size") && digest == data.getString("sha256"))
            return Package(id, appId, html, digest, file)
        }
    }
}
