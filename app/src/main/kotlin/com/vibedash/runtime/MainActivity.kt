package com.vibedash.runtime

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.view.Gravity
import android.view.View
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
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

class MainActivity : Activity() {
    private enum class LoadFailure(val code: String, val message: Int) {
        REDIRECT("cross_origin_redirect", R.string.redirect_blocked),
        NETWORK("network_error", R.string.load_failed),
        HTTP("http_error", R.string.load_failed),
        RENDERER("renderer_exited", R.string.renderer_exited),
        DOWNLOAD("download_response", R.string.dashboard_download),
        DASHBOARD_EMPTY("dashboard_empty", R.string.dashboard_empty),
        APP_DOWNLOAD("app_download", R.string.app_download_failed),
        APP_SCRIPT("app_script_error", R.string.app_script_failed),
        APP_RUNTIME("app_runtime_unsupported", R.string.app_runtime_unsupported),
        MEDIA_DOWNLOAD("media_download", R.string.media_download_failed),
        MEDIA_DECODE("media_decode", R.string.media_decode_failed),
        TIMEOUT("load_timeout", R.string.load_failed),
    }

    private class Page(
        val view: View,
        val assignment: DeviceRegistry.State.Assigned,
        val restoring: Boolean,
        val refreshing: Boolean,
        val manual: Boolean,
    ) {
        var timeout: Runnable? = null
        var download: Future<*>? = null
        var mediaFile: File? = null
        var probe: Runnable? = null
        var innerRendered = false
        val apiObservations = mutableMapOf<String, Long>()
    }

    private lateinit var screen: FrameLayout
    private lateinit var controls: LinearLayout
    private lateinit var homeButton: Button
    private var family: FamilyLauncher? = null
    private var selectedTile: String? = null
    private var launcherRequired = false
    private lateinit var refreshButton: Button
    private lateinit var refreshSettings: Button
    private lateinit var softwareSettings: SoftwareUpdateSettings
    private var foreground = false
    private var artworkControlsVisible = false
    private val hideArtworkControls = Runnable {
        artworkControlsVisible = false
        updateRefreshControls()
    }
    private var checkingRefresh = false
    private var lastLoadAt = 0L
    private val autoRefresh = Runnable {
        val page = displayedPage
        if (foreground && page != null && loadingPage == null && !checkingRefresh) reloadHostedPage(page)
    }
    private var displayedPage: Page? = null
    private var loadingPage: Page? = null
    private var statusView: View? = null
    private var reportOutbox: DeviceReportOutbox? = null
    private var reportOutboxKey: String? = null
    private val displayedDeploymentId = AtomicReference<String?>()
    private var registry: DeviceRegistry? = null
    private val mediaExecutor = Executors.newSingleThreadExecutor()
    private val pollExecutor = Executors.newSingleThreadScheduledExecutor()
    private var pollTask: ScheduledFuture<*>? = null
    private var pollGeneration = 0
    private var lastDeviceState: DeviceRegistry.State? = null
    private val assignments by lazy { getSharedPreferences("assignments", MODE_PRIVATE) }
    private val refreshPreferences by lazy { getSharedPreferences("refresh", MODE_PRIVATE) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT) {
                if (launcherRequired) showHome() else finish()
            }
        }
        screen = FrameLayout(this)
        refreshButton = Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            setText(R.string.refresh_now)
            setOnClickListener { refreshNow() }
        }
        refreshSettings = Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            setText(R.string.refresh_settings)
            setOnClickListener { showRefreshSettings() }
        }
        val settingsButton = Button(this, null, android.R.attr.borderlessButtonStyle).apply {
            text = "Settings"
            setOnClickListener { softwareSettings.show() }
        }
        softwareSettings = SoftwareUpdateSettings(this, settingsButton)
        homeButton = Button(this).apply {
            text = "Home"
            setOnClickListener { showHome() }
        }
        controls = LinearLayout(this).apply {
            gravity = Gravity.END
            setBackgroundColor(Color.rgb(25, 47, 41))
            addView(homeButton)
            addView(refreshButton)
            addView(refreshSettings)
            addView(settingsButton)
        }
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(screen, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
            addView(controls, LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            ))
        })

        updateRefreshControls()
        val config = runCatching { DeviceRegistry.fromConfiguration(this) }
        if (config.isFailure) {
            showStatus(R.string.invalid_config)
            return
        }

        registry = config.getOrNull()
        val device = registry
        if (device != null) {
            family = FamilyLauncher(this, device.cacheKey, mediaExecutor)
            launcherRequired = family?.requiresHome == true
            if (launcherRequired) { showHome(); return }
        }
        val initialUrl = if (device == null) {
            DEMO_URL
        } else {
            assignments.getString(device.cacheKey, null)?.let { DeviceRegistry.parseAppUrl(it) }
        }
        if (initialUrl == null) {
            showStatus(R.string.connecting_to_registry)
            return
        }

        val id = device?.let { assignments.getString("${it.cacheKey}:deployment", null) }
        val previousState = savedInstanceState?.takeIf {
            it.getString("pageUrl") == initialUrl.toString() && it.getString("pageId") == id
        }
        openPage(DeviceRegistry.State.Assigned(initialUrl, id, hosted = device?.let { assignments.getBoolean("${it.cacheKey}:hosted", false) } == true), restoring = device != null, savedState = previousState)
    }

    override fun onStart() {
        super.onStart()
        foreground = true
        softwareSettings.onStart()
        (displayedPage?.view as? ArtworkView)?.setForeground(true)
        (loadingPage?.view as? ArtworkView)?.setForeground(true)
        (displayedPage?.view as? ManagedAppView)?.onResume()
        startPolling()
        scheduleAutoRefresh()
    }

    private fun startPolling() {
        val device = registry ?: return
        val generation = ++pollGeneration
        pollTask = pollExecutor.scheduleWithFixedDelay(
            { pollDevice(device, generation) }, 0, 15, TimeUnit.SECONDS,
        )
    }

    private fun pollDevice(device: DeviceRegistry, generation: Int, manual: Boolean = false) {
        flushReports(device)
        val result = runCatching { device.fetchState(displayedDeploymentId.get()) }
        val requestedAt = SystemClock.elapsedRealtime()
        val library = if ((result.getOrNull() as? DeviceRegistry.State.Assigned)?.launcherRevision != null)
            runCatching { device.fetchLauncher() } else null
        runOnUiThread {
            if (generation != pollGeneration) return@runOnUiThread
            if (manual) checkingRefresh = false
            result.onSuccess { state ->
                if (state is DeviceRegistry.State.Assigned && state.launcherRevision != null) {
                    val wasRequired = launcherRequired
                    launcherRequired = true
                    if (family == null) family = FamilyLauncher(this, device.cacheKey, mediaExecutor)
                    val oldRevision = family?.manifest?.optInt("revision")
                    val fresh = library?.getOrNull()
                    val launcher = requireNotNull(family)
                    if (device.launcherRevision == null) cacheUpdatedApps(device, launcher.items)
                    val command = fresh?.remove("switch") as? org.json.JSONObject
                    val accepted = fresh != null && runCatching {
                        if (oldRevision != fresh.getInt("revision")) launcher.accept(fresh)
                        device.launcherRevision = fresh.getInt("revision")
                    }.isSuccess
                    if (accepted && oldRevision != device.launcherRevision) {
                        cacheUpdatedApps(device, launcher.items)
                    }
                    val current = family?.items?.find { it.getString("id") == selectedTile && !it.getBoolean("hidden") }
                    val changedPin = family?.manifest?.optInt("pin_revision") != openedPinRevision
                    val changedLock = current?.optBoolean("requires_pin") == true && !openedLocked
                    if (!wasRequired || (selectedTile == null && oldRevision != family?.manifest?.optInt("revision")) ||
                        (selectedTile != null && (current == null || changedPin || changedLock))) showHome()
                    if (accepted && foreground) {
                        val target = launcher.consume(command, SystemClock.elapsedRealtime() - requestedAt)
                        if (target != null) {
                            device.receivedSwitch = command?.getString("id")
                            showHome()
                            launcher.items.firstOrNull { it.getString("id") == target && !it.getBoolean("hidden") }
                                ?.let { launcher.select(it, ::openTile) }
                        } else if (current != null && selectedTile != null) {
                            refreshTile(current)
                        }
                    }
                    lastDeviceState = state
                    return@onSuccess
                }
                applyDeviceState(device, state, manual)
                if (manual && state is DeviceRegistry.State.Assigned && state.url != null && loadingPage == null) {
                    val page = displayedPage
                    if (page?.assignment != state) {
                        openPage(state, manual = true)
                    } else if (device.isManagedContent(state.url)) {
                        refreshNotice(R.string.latest_snapshot)
                    } else {
                        reloadHostedPage(page, manual = true)
                    }
                }
            }.onFailure {
                if (manual) {
                    refreshNotice(R.string.refresh_check_failed)
                } else if (!launcherRequired && displayedPage == null && loadingPage == null && lastDeviceState == null) {
                    showStatus(R.string.registry_unavailable)
                }
            }
            if (manual) {
                updateRefreshControls()
                scheduleAutoRefresh()
            }
        }
    }

    private fun applyDeviceState(device: DeviceRegistry, state: DeviceRegistry.State, manual: Boolean) {
        if (state == lastDeviceState) return
        lastDeviceState = state
        when (state) {
            is DeviceRegistry.State.Pairing -> {
                clearAssignment(device)
                showPairing(device, state.code)
            }
            is DeviceRegistry.State.Assigned -> {
                if (state.url == null) {
                    clearAssignment(device)
                    showStatus(R.string.waiting_for_assignment, heading = R.string.tablet_paired_heading)
                } else {
                    loadDesired(manual)
                }
            }
            DeviceRegistry.State.Unpaired -> {
                clearAssignment(device)
                registry = runCatching { device.renewIdentity(this) }.getOrNull()
                pollTask?.cancel(true)
                pollTask = null
                if (registry == null) {
                    showStatus(R.string.device_unpaired)
                } else {
                    lastDeviceState = null
                    showStatus(R.string.connecting_to_registry)
                    startPolling()
                }
            }
        }
    }

    private var openedPinRevision = 0
    private var openedLocked = false

    // Warm only previously opened, unlocked managed apps. Never start a hidden WebView.
    private var previousApps = emptyMap<String, String>()
    private fun cacheUpdatedApps(device: DeviceRegistry, items: List<org.json.JSONObject>) {
        val directory = filesDir.resolve("apps/${device.cacheKey}")
        val next = mutableMapOf<String, String>()
        var warming = false
        for (item in items) {
            val tile = item.getString("id")
            if (item.getBoolean("hidden") || item.getBoolean("requires_pin")) continue
            val url = DeviceRegistry.parseAppUrl(item.getString("url")) ?: continue
            val release = device.appReleaseId(url) ?: continue
            next[tile] = release
            val old = previousApps[tile] ?: continue
            if (warming || tile == selectedTile || release == old || !directory.resolve("$old.json").isFile) continue
            warming = true
            mediaExecutor.execute {
                runCatching {
                    device.downloadApp(url, directory)
                    runOnUiThread {
                        if (previousApps[tile] == release) {
                            directory.resolve("$old.json").delete()
                            if (foreground && selectedTile == null && family?.dialog?.isShowing == false) showHome()
                        }
                    }
                }
            }
        }
        previousApps = next
    }

    private var attemptedRelease: String? = null
    private var lastTouch = -60_000L

    override fun dispatchTouchEvent(event: android.view.MotionEvent): Boolean {
        lastTouch = SystemClock.elapsedRealtime()
        return super.dispatchTouchEvent(event)
    }

    private fun openTile(item: org.json.JSONObject) {
        val current = family?.items?.find {
            it.getString("id") == item.getString("id") && !it.getBoolean("hidden")
        } ?: return
        selectedTile = current.getString("id")
        openedPinRevision = family?.manifest?.optInt("pin_revision") ?: 0
        openedLocked = current.getBoolean("requires_pin")
        loadTile(current)
    }

    private fun loadTile(item: org.json.JSONObject) {
        attemptedRelease = item.getString("deployment_id")
        openPage(DeviceRegistry.State.Assigned(DeviceRegistry.parseAppUrl(item.getString("url")),
            attemptedRelease, hosted = item.optBoolean("hosted")))
    }

    private fun refreshTile(item: org.json.JSONObject) {
        val id = item.getString("deployment_id")
        if (loadingPage?.assignment?.deploymentId != null && loadingPage?.assignment?.deploymentId != id) {
            discardLoadingPage()
        }
        if (loadingPage == null && shouldRefreshTile(id, attemptedRelease, displayedDeploymentId.get(),
                item.getString("kind"), SystemClock.elapsedRealtime() - lastTouch)) loadTile(item)
    }

    private fun showHome() {
        family?.dismiss()
        selectedTile = null
        discardLoadingPage()
        displayedPage?.let(::dispose)
        displayedPage = null
        displayedDeploymentId.set(null)
        registry?.surface = "home"
        statusView?.let(screen::removeView)
        val home = family?.home(::openTile) ?: return
        statusView = home
        screen.addView(home, FrameLayout.LayoutParams(-1,-1))
        updateRefreshControls()
        scheduleAutoRefresh()
    }

    @Deprecated("Native launcher handles Back")
    override fun onBackPressed() {
        if (launcherRequired) showHome() else super.onBackPressed()
    }

    private fun refreshNow() {
        val page = displayedPage ?: return
        if (launcherRequired) {
            if (registry?.isManagedContent(requireNotNull(page.assignment.url)) != true) reloadHostedPage(page, manual = true)
            else refreshNotice(R.string.latest_snapshot)
            return
        }
        if (loadingPage != null || checkingRefresh) return
        val device = registry
        if (device == null) {
            reloadHostedPage(page, manual = true)
        } else {
            checkingRefresh = true
            updateRefreshControls()
            val generation = pollGeneration
            pollExecutor.execute { pollDevice(device, generation, manual = true) }
        }
    }

    private fun reloadHostedPage(page: Page, manual: Boolean = false) {
        val url = requireNotNull(page.assignment.url)
        if (registry?.isManagedContent(url) == true) return
        val current = (page.view as? WebView)?.url?.let(DeviceRegistry::parseAppUrl)
        val destination = current?.takeIf { it.host.equals(url.host, ignoreCase = true) } ?: url
        openPage(page.assignment, refreshing = true, manual = manual, destination = destination)
    }

    private fun refreshKey(url: Uri): String = "${registry?.cacheKey.orEmpty()}:$url"

    private fun refreshInterval(url: Uri): Int = refreshPreferences.getInt(refreshKey(url), 0)

    private fun showRefreshSettings() {
        val url = displayedPage?.assignment?.url ?: return
        val key = refreshKey(url)
        val selected = REFRESH_MINUTES.indexOf(refreshPreferences.getInt(key, 0)).coerceAtLeast(0)
        AlertDialog.Builder(this)
            .setTitle(R.string.refresh_settings)
            .setSingleChoiceItems(R.array.refresh_intervals, selected) { dialog, which ->
                refreshPreferences.edit().putInt(key, REFRESH_MINUTES[which]).apply()
                scheduleAutoRefresh()
                dialog.dismiss()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun scheduleAutoRefresh() {
        screen.removeCallbacks(autoRefresh)
        val url = displayedPage?.assignment?.url ?: return
        if (!foreground || loadingPage != null || checkingRefresh || registry?.isManagedContent(url) == true) return
        val minutes = refreshInterval(url)
        if (minutes > 0) {
            val elapsed = SystemClock.elapsedRealtime() - lastLoadAt
            val remaining = TimeUnit.MINUTES.toMillis(minutes.toLong()) - elapsed
            screen.postDelayed(autoRefresh, remaining.coerceAtLeast(0))
        }
    }

    private fun updateRefreshControls() {
        val url = displayedPage?.assignment?.url
        val hideForArtwork = displayedPage?.view is ArtworkView && !artworkControlsVisible
        controls.visibility = if (hideForArtwork && !launcherRequired) View.GONE else View.VISIBLE
        homeButton.visibility = if (launcherRequired) View.VISIBLE else View.GONE
        refreshButton.visibility = if (url == null) View.GONE else View.VISIBLE
        refreshButton.isEnabled = loadingPage == null && !checkingRefresh
        refreshSettings.visibility = if (url != null && registry?.isManagedContent(url) != true) View.VISIBLE else View.GONE
    }

    private fun refreshNotice(message: Int) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
    }

    private fun loadDesired(manual: Boolean = false) {
        if (launcherRequired) return
        val assignment = lastDeviceState as? DeviceRegistry.State.Assigned ?: return
        if (assignment.url == null || loadingPage?.restoring == true ||
            loadingPage?.assignment == assignment
        ) return

        if (displayedPage?.assignment == assignment) {
            discardLoadingPage()
            updateRefreshControls()
            scheduleAutoRefresh()
        } else {
            openPage(assignment, manual = manual)
        }
    }

    private fun clearAssignment(device: DeviceRegistry) {
        family?.clear()
        family = null
        launcherRequired = false
        previousApps = emptyMap()
        selectedTile = null
        assignments.getStringSet("${device.cacheKey}:app-origins", emptySet()).orEmpty().toSet()
            .forEach { android.webkit.WebStorage.getInstance().deleteOrigin(it) }
        assignments.edit().remove(device.cacheKey).remove("${device.cacheKey}:deployment")
            .remove("${device.cacheKey}:app-origins").remove("${device.cacheKey}:hosted").apply()
        outbox(device).clear()
        device.surface = "idle"
        displayedDeploymentId.set(null)
        discardLoadingPage()
        val previous = displayedPage
        displayedPage = null
        previous?.let(::dispose)
        val cache = cacheDir.resolve("media/${device.cacheKey}")
        mediaExecutor.execute {
            cache.deleteRecursively()
            val apps = filesDir.resolve("apps/${device.cacheKey}")
            apps.deleteRecursively()
        }
        updateRefreshControls()
        scheduleAutoRefresh()
    }

    override fun onResume() {
        super.onResume()
        softwareSettings.onResume()
    }

    override fun onPause() {
        softwareSettings.onPause()
        super.onPause()
    }

    @Suppress("DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        softwareSettings.onActivityResult(requestCode, resultCode)
    }

    override fun onStop() {
        softwareSettings.onStop()
        family?.dismiss()
        if (launcherRequired) showHome()
        foreground = false
        (displayedPage?.view as? ArtworkView)?.setForeground(false)
        (loadingPage?.view as? ArtworkView)?.setForeground(false)
        (displayedPage?.view as? ManagedAppView)?.onPause()
        checkingRefresh = false
        screen.removeCallbacks(autoRefresh)
        screen.removeCallbacks(hideArtworkControls)
        artworkControlsVisible = false
        updateRefreshControls()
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
        displayedPage?.let {
            outState.putString("pageUrl", it.assignment.url.toString())
            outState.putString("pageId", it.assignment.deploymentId)
            (it.view as? WebView)?.saveState(outState)
        }
    }

    override fun onDestroy() {
        softwareSettings.close()
        family?.dismiss()
        pollExecutor.shutdownNow()
        mediaExecutor.shutdownNow()
        discardLoadingPage()
        val previous = displayedPage
        displayedPage = null
        previous?.let(::dispose)
        super.onDestroy()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun openPage(
        assignment: DeviceRegistry.State.Assigned,
        restoring: Boolean = false,
        savedState: Bundle? = null,
        refreshing: Boolean = false,
        manual: Boolean = false,
        destination: Uri = requireNotNull(assignment.url),
    ) {
        val device = registry
        report(assignment, "loading")
        if (device != null && device.appReleaseId(destination) != null) {
            openManagedApp(device, assignment, destination, restoring, manual)
            return
        }
        if (device != null && device.mediaFileName(destination) != null) {
            openArtwork(device, assignment, destination, restoring, manual)
            return
        }
        val target = destination
        val dashboardHeaders = registry?.dashboardHeaders(target)
        discardLoadingPage()
        val view = WebView(this)
        val page = Page(view, assignment, restoring, refreshing, manual)
        loadingPage = page
        updateRefreshControls()
        scheduleAutoRefresh()
        view.setBackgroundColor(Color.WHITE)
        view.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        view.isFocusable = false
        view.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            if (refreshing) cacheMode = WebSettings.LOAD_NO_CACHE
        }

        fun matchesOrigin(url: Uri): Boolean =
            url.scheme == "https" && url.host == target.host && (url.port == -1 || url.port == 443)

        view.setDownloadListener { url, _, _, _, _ ->
            if (loadingPage === page && url == target.toString()) failPage(page, LoadFailure.DOWNLOAD)
        }
        view.webViewClient = object : WebViewClient() {
            override fun onPageCommitVisible(view: WebView, url: String) {
                if (dashboardHeaders != null || loadingPage !== page || !matchesOrigin(Uri.parse(url))) return
                report(page, "outer_loaded")
                if (assignment.hosted) startHostedProbe(page) else showWhenDrawn()
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (dashboardHeaders == null || loadingPage !== page || url != target.toString()) return
                view.evaluateJavascript(DASHBOARD_CONTENT_CHECK) { result ->
                    if (loadingPage !== page) return@evaluateJavascript
                    if (result == "true") showWhenDrawn()
                    else failPage(page, LoadFailure.DASHBOARD_EMPTY)
                }
            }

            private fun showWhenDrawn() {
                view.postVisualStateCallback(0, object : WebView.VisualStateCallback() {
                    override fun onComplete(requestId: Long) {
                        if (loadingPage === page) revealPage(page)
                    }
                })
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (!request.isForMainFrame) return dashboardHeaders != null
                if (dashboardHeaders == null && matchesOrigin(request.url) && (!launcherRequired || request.url.toString() == target.toString())) return false
                if (loadingPage === page) {
                    view.post { if (loadingPage === page) failPage(page, LoadFailure.REDIRECT) }
                }
                return true
            }

            override fun onReceivedError(
                view: WebView,
                request: WebResourceRequest,
                error: WebResourceError,
            ) {
                if (request.isForMainFrame) failPage(page, LoadFailure.NETWORK)
            }

            override fun onReceivedHttpError(
                view: WebView,
                request: WebResourceRequest,
                errorResponse: WebResourceResponse,
            ) {
                if (request.isForMainFrame) failPage(page, LoadFailure.HTTP)
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                failPage(page, LoadFailure.RENDERER)
                return true
            }
        }

        // Keep the candidate attached and drawing under the current page until it is ready.
        attachCandidate(page, 25_000)
        if (dashboardHeaders != null) {
            view.loadUrl(target.toString(), dashboardHeaders)
        } else if (savedState == null || view.restoreState(savedState) == null) {
            view.loadUrl(target.toString())
        }
    }

    private fun attachCandidate(page: Page, timeoutMillis: Long) {
        screen.addView(page.view, 0, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT,
        ))
        val timeout = Runnable { if (loadingPage === page) failPage(page, LoadFailure.TIMEOUT) }
        page.timeout = timeout
        page.view.postDelayed(timeout, timeoutMillis)
    }

    private fun openManagedApp(
        device: DeviceRegistry, assignment: DeviceRegistry.State.Assigned, url: Uri,
        restoring: Boolean, manual: Boolean,
    ) {
        discardLoadingPage()
        val view = ManagedAppView(this)
        view.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        view.isFocusable = false
        val page = Page(view, assignment, restoring, refreshing = false, manual = manual)
        loadingPage = page
        updateRefreshControls()
        scheduleAutoRefresh()
        attachCandidate(page, 45_000)
        if (!ManagedAppView.supported()) { failPage(page, LoadFailure.APP_RUNTIME); return }
        page.download = mediaExecutor.submit {
            val result = runCatching { device.downloadApp(url, filesDir.resolve("apps/${device.cacheKey}")) }
            runOnUiThread {
                if (loadingPage !== page) return@runOnUiThread
                val app = result.getOrNull()
                if (app == null) { failPage(page, LoadFailure.APP_DOWNLOAD); return@runOnUiThread }
                report(page, "downloaded")
                report(page, "verified")
                val originKey = "${device.cacheKey}:app-origins"
                val origins = assignments.getStringSet(originKey, emptySet()).orEmpty().toMutableSet()
                origins.add(ManagedAppView.origin(device.cacheKey, app.appId))
                assignments.edit().putStringSet(originKey, origins).apply()
                view.show(app, device.cacheKey, { if (loadingPage === page) revealPage(page) }) { code ->
                    val failure = LoadFailure.entries.firstOrNull { it.code == code } ?: LoadFailure.APP_SCRIPT
                    if (loadingPage === page) failPage(page, failure)
                    else if (displayedPage === page) report(page, "failed", failure.code)
                }
            }
        }
    }

    private fun openArtwork(
        device: DeviceRegistry,
        assignment: DeviceRegistry.State.Assigned,
        url: Uri,
        restoring: Boolean,
        manual: Boolean,
    ) {
        discardLoadingPage()
        val view = ArtworkView(this)
        view.contentDescription = getString(R.string.artwork_controls)
        val page = Page(view, assignment, restoring, refreshing = false, manual = manual)
        view.setOnClickListener {
            if (displayedPage === page) {
                artworkControlsVisible = true
                updateRefreshControls()
                screen.removeCallbacks(hideArtworkControls)
                screen.postDelayed(hideArtworkControls, 8_000)
            }
        }
        loadingPage = page
        view.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        view.setForeground(foreground)
        updateRefreshControls()
        scheduleAutoRefresh()
        attachCandidate(page, 90_000)
        val cache = cacheDir.resolve("media/${device.cacheKey}")
        page.download = mediaExecutor.submit {
            val download = runCatching { device.downloadMedia(url, cache) }
            val file = download.getOrNull()
            val video = file?.extension == "mp4"
            val image = if (file != null && !video) decodeArtwork(file) else null
            runOnUiThread {
                if (loadingPage !== page) return@runOnUiThread
                if (file != null) report(page, "downloaded")
                page.mediaFile = file
                val ready = { if (loadingPage === page) revealPage(page) }
                when {
                    file == null -> failPage(page, LoadFailure.MEDIA_DOWNLOAD)
                    video -> view.showLoop(file, ready) { failPage(page, LoadFailure.MEDIA_DECODE) }
                    image != null -> view.showImage(image, ready)
                    else -> failPage(page, LoadFailure.MEDIA_DECODE)
                }
            }
        }
    }

    private fun decodeArtwork(file: File): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, bounds)
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null
        var sample = 1
        while (bounds.outWidth / sample > 2400 || bounds.outHeight / sample > 2400) sample *= 2
        return BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    private fun revealPage(page: Page) {
        page.timeout?.let { page.view.removeCallbacks(it) }
        page.timeout = null
        loadingPage = null
        val previous = displayedPage
        displayedPage = page
        artworkControlsVisible = false
        screen.removeCallbacks(hideArtworkControls)
        lastLoadAt = SystemClock.elapsedRealtime()
        displayedDeploymentId.set(page.assignment.deploymentId)
        registry?.surface = "experience"
        val tile = selectedTile
        if (tile != null && !openedLocked) page.view.postDelayed({
            if (foreground && displayedPage === page && selectedTile == tile && !openedLocked)
                family?.capture(tile, page.assignment.deploymentId, page.view)
        }, 1500)
        previous?.let(::dispose)
        pruneMediaCache(page, previous)
        pruneAppCache(page, previous)
        statusView?.let(screen::removeView)
        statusView = null
        page.view.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_AUTO
        page.view.isFocusableInTouchMode = true
        registry?.let { device ->
            assignments.edit()
                .putString(device.cacheKey, page.assignment.url.toString())
                .putString("${device.cacheKey}:deployment", page.assignment.deploymentId)
                .putBoolean("${device.cacheKey}:hosted", page.assignment.hosted)
                .apply()
        }
        if (!page.refreshing) report(page, "active")
        if (page.manual) refreshNotice(R.string.screen_refreshed)
        if (page.restoring) loadDesired()
        updateRefreshControls()
        scheduleAutoRefresh()
    }

    private fun failPage(page: Page, failure: LoadFailure) {
        if (loadingPage !== page && displayedPage !== page) return
        if (loadingPage === page) loadingPage = null
        if (displayedPage === page) {
            displayedPage = null
            displayedDeploymentId.set(null)
        }
        dispose(page)
        if (failure == LoadFailure.MEDIA_DECODE) page.mediaFile?.delete()
        if (!page.refreshing || displayedPage == null) report(page, "failed", failure.code)
        if (page.refreshing) lastLoadAt = SystemClock.elapsedRealtime()
        if (page.manual && displayedPage != null) refreshNotice(R.string.refresh_failed)
        if (displayedPage == null) {
            showStatus(failure.message, retry = page.assignment.takeIf { loadingPage == null })
        }
        if (page.restoring && lastDeviceState != page.assignment) loadDesired()
        updateRefreshControls()
        scheduleAutoRefresh()
    }

    @Synchronized private fun outbox(device: DeviceRegistry): DeviceReportOutbox {
        if (reportOutboxKey != device.cacheKey) {
            val key = "${device.cacheKey}:reports"
            val initial = runCatching {
                val data = org.json.JSONArray(assignments.getString(key, "[]"))
                (0 until minOf(data.length(), DeviceReportOutbox.LIMIT)).map { DeviceRegistry.readReport(data.getJSONObject(it)) }
            }.getOrDefault(emptyList())
            reportOutbox = DeviceReportOutbox(initial) { values ->
                assignments.edit().putString(key, org.json.JSONArray(values.map(DeviceRegistry::reportJson)).toString()).apply()
            }
            reportOutboxKey = device.cacheKey
        }
        return requireNotNull(reportOutbox)
    }

    private fun flushReports(device: DeviceRegistry) {
        val queue = outbox(device)
        val batch = queue.batch()
        if (batch.isNotEmpty()) runCatching { device.report(batch) }.onSuccess { queue.acknowledge(batch) }
    }

    private fun report(assignment: DeviceRegistry.State.Assigned, status: String, reason: String? = null,
                       observedAt: Long = System.currentTimeMillis() / 1000, apiOrigin: String? = null) {
        val device = registry ?: return
        val id = assignment.deploymentId ?: return
        outbox(device).put(DeviceReport(id,status,reason,observedAt,apiOrigin))
        if (!pollExecutor.isShutdown) pollExecutor.execute { flushReports(device) }
    }

    private fun report(page: Page, status: String, failureReason: String? = null) = report(page.assignment,status,failureReason)

    private fun startHostedProbe(page: Page) {
        if (page.probe != null) return
        val view = page.view as? WebView ?: return
        val probe = object : Runnable {
            override fun run() {
                if (loadingPage !== page && displayedPage !== page) return
                if (view.url != page.assignment.url.toString()) return
                view.evaluateJavascript("(()=>typeof window.wonderframedProbe==='function'?window.wonderframedProbe():null)()") { raw ->
                    if (loadingPage !== page && displayedPage !== page) return@evaluateJavascript
                    runCatching {
                        check(raw.length <= 8192)
                        val text = org.json.JSONTokener(raw).nextValue() as? String ?: return@runCatching
                        val value = org.json.JSONObject(text)
                        if (value.optInt("version") != 1) return@runCatching
                        if (value.optBoolean("inner_rendered") && !page.innerRendered) {
                            page.innerRendered = true
                            report(page,"inner_rendered")
                            if (loadingPage === page) revealPage(page)
                        }
                        val fetches = value.optJSONArray("api_fetches")
                        if (fetches != null && fetches.length() <= 8) for (i in 0 until fetches.length()) {
                            val item = fetches.getJSONObject(i)
                            val origin = item.getString("origin")
                            val at = item.getLong("at") / 1000
                            if (origin.length <= 200 && at > 0 && at <= System.currentTimeMillis()/1000+300 &&
                                at > (page.apiObservations[origin] ?: 0)) {
                                page.apiObservations[origin] = at
                                report(page.assignment,"api_fetched",observedAt=at,apiOrigin=origin)
                            }
                        }
                    }
                    if (loadingPage === page || displayedPage === page) view.postDelayed(this, if (page.innerRendered) 15_000 else 500)
                }
            }
        }
        page.probe = probe
        view.post(probe)
    }

    private fun showPairing(device: DeviceRegistry, code: String) {
        showStatus(R.string.pairing_instructions, code = code, pairingLink = device.pairingLink(code),
            heading = R.string.scan_pairing_heading)
    }

    private fun showStatus(
        message: Int,
        retry: DeviceRegistry.State.Assigned? = null,
        code: String? = null,
        pairingLink: String? = null,
        heading: Int? = null,
    ) {
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.DKGRAY)
            val padding = (24 * resources.displayMetrics.density).toInt()
            setPadding(padding, padding, padding, padding)
            if (heading != null) {
                addView(TextView(context).apply {
                    gravity = Gravity.CENTER
                    textSize = 32f
                    isAccessibilityHeading = true
                    setText(heading)
                })
            }
            addView(TextView(context).apply {
                gravity = Gravity.CENTER
                textSize = 18f
                setText(message)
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
            if (code != null) {
                addView(TextView(context).apply {
                    gravity = Gravity.CENTER
                    text = getString(R.string.pairing_code, code)
                }, LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = padding / 2 })
            }
            if (retry != null) {
                addView(Button(context).apply {
                    setText(R.string.retry)
                    setOnClickListener { openPage(retry) }
                })
            }
        }
        statusView?.let(screen::removeView)
        statusView = content
        screen.addView(content, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT,
        ))
    }

    private fun discardLoadingPage() {
        val page = loadingPage ?: return
        loadingPage = null
        dispose(page)
    }

    private fun dispose(page: Page) {
        page.timeout?.let { page.view.removeCallbacks(it) }
        page.probe?.let { page.view.removeCallbacks(it) }
        page.download?.cancel(true)
        screen.removeView(page.view)
        (page.view as? ArtworkView)?.release()
        (page.view as? WebView)?.destroy()
    }

    private fun pruneAppCache(page: Page, previous: Page?) {
        val device = registry ?: return
        val id = page.assignment.url?.let(device::appReleaseId) ?: return
        val previousId = previous?.assignment?.url?.let(device::appReleaseId)
        val directory = filesDir.resolve("apps/${device.cacheKey}")
        val collection = family?.items.orEmpty().mapNotNull { DeviceRegistry.parseAppUrl(it.getString("url"))?.let(device::appReleaseId)?.let { id -> "$id.json" } }
        mediaExecutor.execute {
            directory.resolve("$id.json").setLastModified(System.currentTimeMillis())
            val keep = mutableSetOf("$id.json").apply { addAll(collection) }
            if (previousId != null) keep.add("$previousId.json")
            else directory.listFiles()?.filter { it.extension == "json" && it.name !in keep }
                ?.maxByOrNull { it.lastModified() }?.let { keep.add(it.name) }
            directory.listFiles()?.filter { it.name !in keep }?.forEach { it.delete() }
        }
    }

    private fun pruneMediaCache(page: Page, previous: Page?) {
        val device = registry ?: return
        val keep = setOfNotNull(page.mediaFile?.name, previous?.mediaFile?.name) + family?.items.orEmpty().mapNotNull { DeviceRegistry.parseAppUrl(it.getString("url"))?.let(device::mediaFileName) }
        val cache = cacheDir.resolve("media/${device.cacheKey}")
        mediaExecutor.execute {
            cache.listFiles()?.filter { it.extension != "part" && it.name !in keep }?.forEach { it.delete() }
        }
    }

    private companion object {
        // Managed releases may be text dashboards or artwork with no visible captions.
        val DASHBOARD_CONTENT_CHECK = """
            (() => {
                if (!document.body) return false;

                function isVisible(element) {
                    if (getComputedStyle(element).visibility !== 'visible') return false;
                    for (let ancestor = element; ancestor; ancestor = ancestor.parentElement) {
                        if (getComputedStyle(ancestor).opacity === '0') return false;
                    }
                    return true;
                }

                function intersectsViewport(rect) {
                    return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.right > 0 &&
                        rect.top < innerHeight && rect.left < innerWidth;
                }

                for (const image of document.images) {
                    if (image.complete && image.naturalWidth > 0 && image.naturalHeight > 0 &&
                        isVisible(image) && intersectsViewport(image.getBoundingClientRect())) return true;
                }

                const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                const range = document.createRange();
                for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                    if (!node.textContent.trim()) continue;
                    const parent = node.parentElement;
                    if (parent.closest('script, style, noscript, template') || !isVisible(parent)) continue;
                    range.selectNodeContents(node);
                    if (Array.from(range.getClientRects()).some(intersectsViewport)) return true;
                }
                return false;
            })()
        """.trimIndent()

        val REFRESH_MINUTES = intArrayOf(0, 1, 5, 15, 60, 1440)
        val DEMO_URL: Uri = Uri.parse("https://en.wikipedia.org/wiki/Calendar")
    }
}
