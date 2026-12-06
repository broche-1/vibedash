package com.vibedash.runtime

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

class MainActivity : Activity() {
    private var webView: WebView? = null
    private var errorMessage: Int? = null
    private var pageUrl: Uri? = null
    private var deploymentId: String? = null
    private val pendingReport = AtomicReference<DeviceRegistry.Report?>()
    private var registry: DeviceRegistry? = null
    private val pollExecutor = Executors.newSingleThreadScheduledExecutor()
    private var pollTask: ScheduledFuture<*>? = null
    private var pollGeneration = 0
    private var lastDeviceState: DeviceRegistry.State? = null
    private val assignments by lazy { getSharedPreferences("assignments", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val config = runCatching { DeviceRegistry.fromFile(this) }
        if (config.isFailure) {
            showStatus(R.string.invalid_config)
            return
        }

        registry = config.getOrNull()
        val device = registry
        val initialUrl = if (device == null) {
            DEMO_URL
        } else {
            assignments.getString(device.cacheKey, null)?.let { DeviceRegistry.parseAppUrl(it) }
        }
        if (initialUrl == null) {
            showStatus(R.string.connecting_to_registry)
            return
        }

        pageUrl = initialUrl
        val previousState = savedInstanceState?.takeIf { it.getString("pageUrl") == initialUrl.toString() }
        val previousError = previousState?.getInt("errorMessage")?.takeIf { it != 0 }
        if (previousError != null) showError(previousError) else openPage(initialUrl, previousState)
    }

    override fun onStart() {
        super.onStart()
        val device = registry ?: return
        val generation = ++pollGeneration
        pollTask = pollExecutor.scheduleWithFixedDelay({
            pendingReport.get()?.let { report ->
                runCatching { device.report(report) }.onSuccess {
                    pendingReport.compareAndSet(report, null)
                }
            }
            val result = runCatching { device.fetchState() }
            runOnUiThread {
                if (generation != pollGeneration) return@runOnUiThread
                result.onSuccess { state ->
                    if (state != lastDeviceState) {
                        lastDeviceState = state
                        when (state) {
                            is DeviceRegistry.State.Pairing -> {
                                assignments.edit().remove(device.cacheKey).apply()
                                pageUrl = null
                                deploymentId = null
                                destroyWebView()
                                showPairing(device, state.code)
                            }
                            is DeviceRegistry.State.Assigned -> showAssignment(device, state)
                        }
                    }
                }.onFailure {
                    if (pageUrl == null && lastDeviceState == null) {
                        showStatus(R.string.registry_unavailable)
                    }
                }
            }
        }, 0, 15, TimeUnit.SECONDS)
    }

    private fun showAssignment(device: DeviceRegistry, assignment: DeviceRegistry.State.Assigned) {
        val url = assignment.url
        assignments.edit().putString(device.cacheKey, url?.toString()).apply()
        val changed = pageUrl != url || deploymentId != assignment.deploymentId
        pageUrl = url
        deploymentId = assignment.deploymentId
        if (url == null) {
            destroyWebView()
            showStatus(R.string.waiting_for_assignment)
        } else if (changed) {
            openPage(url)
        }
    }

    override fun onStop() {
        pollGeneration++
        pollTask?.cancel(true)
        pollTask = null
        super.onStop()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) {
            window.insetsController?.apply {
                systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                hide(WindowInsets.Type.systemBars())
            }
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        pageUrl?.let { outState.putString("pageUrl", it.toString()) }
        webView?.saveState(outState)
        errorMessage?.let { outState.putInt("errorMessage", it) }
    }

    override fun onDestroy() {
        pollExecutor.shutdownNow()
        destroyWebView()
        super.onDestroy()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun openPage(target: Uri, savedState: Bundle? = null) {
        destroyWebView()
        errorMessage = null
        val view = WebView(this)
        webView = view
        val id = deploymentId
        var visible = false

        fun fail(message: Int) {
            if (webView === view) {
                id?.let { pendingReport.set(DeviceRegistry.Report(it, "failed")) }
                showError(message)
            }
        }

        view.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        }
        view.webViewClient = object : WebViewClient() {
            override fun onPageCommitVisible(view: WebView, url: String) {
                if (id == null || visible || webView !== view) return
                val page = Uri.parse(url)
                if (page.scheme != "https" || page.host != target.host ||
                    (page.port != -1 && page.port != 443)
                ) return
                view.postVisualStateCallback(0, object : WebView.VisualStateCallback() {
                    override fun onComplete(requestId: Long) {
                        if (webView === view && !visible) {
                            visible = true
                            pendingReport.set(DeviceRegistry.Report(id, "active"))
                        }
                    }
                })
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                return request.isForMainFrame &&
                    (url.scheme != "https" || url.host != target.host ||
                        (url.port != -1 && url.port != 443))
            }

            override fun onReceivedError(
                view: WebView,
                request: WebResourceRequest,
                error: WebResourceError,
            ) {
                if (request.isForMainFrame) fail(R.string.load_failed)
            }

            override fun onReceivedHttpError(
                view: WebView,
                request: WebResourceRequest,
                errorResponse: WebResourceResponse,
            ) {
                if (request.isForMainFrame) fail(R.string.load_failed)
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                fail(R.string.renderer_exited)
                return true
            }
        }
        setContentView(view)
        if (savedState == null || view.restoreState(savedState) == null) {
            view.loadUrl(target.toString())
        }
        if (id != null) {
            view.postDelayed({ if (!visible) fail(R.string.load_failed) }, 25_000)
        }
    }

    private fun showError(message: Int) {
        destroyWebView()
        errorMessage = message
        showStatus(message, pageUrl)
    }

    private fun showPairing(device: DeviceRegistry, code: String) {
        showStatus(R.string.pairing_code, code = code, pairingLink = device.pairingLink(code))
    }

    private fun showStatus(
        message: Int,
        retryUrl: Uri? = null,
        code: String? = null,
        pairingLink: String? = null,
    ) {
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            val padding = (24 * resources.displayMetrics.density).toInt()
            setPadding(padding, padding, padding, padding)
            addView(TextView(context).apply {
                gravity = Gravity.CENTER
                text = if (code == null) getString(message) else getString(message, code)
            })
            if (pairingLink != null) {
                val size = (192 * resources.displayMetrics.density).toInt()
                val qr = QRCodeWriter().encode(pairingLink, BarcodeFormat.QR_CODE, size, size)
                val pixels = IntArray(qr.width * qr.height) { index ->
                    if (qr[index % qr.width, index / qr.width]) Color.BLACK else Color.WHITE
                }
                addView(ImageView(context).apply {
                    contentDescription = getString(R.string.pairing_qr)
                    setImageBitmap(Bitmap.createBitmap(pixels, qr.width, qr.height, Bitmap.Config.ARGB_8888))
                }, LinearLayout.LayoutParams(size, size).apply { topMargin = padding / 2 })
            }
            if (retryUrl != null) {
                addView(Button(context).apply {
                    setText(R.string.retry)
                    setOnClickListener { openPage(retryUrl) }
                })
            }
        }
        setContentView(content)
    }

    private fun destroyWebView() {
        val view = webView ?: return
        webView = null
        (view.parent as? ViewGroup)?.removeView(view)
        view.destroy()
    }

    private companion object {
        val DEMO_URL: Uri = Uri.parse("https://en.m.wikipedia.org/wiki/Calendar")
    }
}
