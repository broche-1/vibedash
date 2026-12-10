package com.vibedash.runtime

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.ClipData
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Dashboard polling and APK updates have independent lifecycles and no shared credentials. */
internal class SoftwareUpdateSettings(private val host: Activity, private val entry: Button) {
    private val service = GitHubApkUpdates(host.applicationContext)
    private val preferences = host.getSharedPreferences("software_updates", Activity.MODE_PRIVATE)
    private val worker = Executors.newSingleThreadExecutor()
    private val handler = Handler(Looper.getMainLooper())
    private var foreground = false
    private var interactive = false
    private var closed = false
    private var busy = false
    private var available: ApkUpdatePolicy.Release? = null
    private var status = "Check for a newer version of the Android app."
    private var installerFile: File? = null
    private var dialog: AlertDialog? = null
    private var info: TextView? = null
    private var check: Button? = null
    private var install: Button? = null
    private val periodic = object : Runnable {
        override fun run() {
            if (!foreground || closed) return
            checkNow(manual = false)
            handler.postDelayed(this, TimeUnit.HOURS.toMillis(6))
        }
    }

    fun onStart() {
        foreground = true
        if (!BuildConfig.DEBUG) handler.post(periodic)
    }

    fun onResume() {
        interactive = true
        render()
    }

    fun onPause() { interactive = false }

    fun onStop() {
        foreground = false
        handler.removeCallbacks(periodic)
    }

    fun close() {
        closed = true
        dialog?.dismiss()
        handler.removeCallbacksAndMessages(null)
        worker.shutdownNow()
    }

    fun show() {
        if (dialog?.isShowing == true) return
        val wrapper = ScrollView(host)
        val content = LinearLayout(host).apply {
            orientation = LinearLayout.VERTICAL
            val inset = (24 * resources.displayMetrics.density).toInt()
            setPadding(inset, 0, inset, 0)
        }
        wrapper.addView(content)
        info = TextView(host).apply { setTextIsSelectable(true) }.also { content.addView(it) }
        check = Button(host).apply {
            text = "Check for updates"
            setOnClickListener { checkNow(manual = true) }
        }.also { content.addView(it) }
        install = Button(host).apply {
            setOnClickListener { installAvailable() }
        }.also { content.addView(it) }
        dialog = AlertDialog.Builder(host).setTitle("Settings").setView(wrapper)
            .setNegativeButton("Close", null)
            .setNeutralButton("Later") { _, _ ->
                available?.let { preferences.edit().putLong("deferred_version", it.code).apply() }
                render()
            }.show().also { window ->
                window.setOnDismissListener {
                    dialog = null
                    info = null
                    check = null
                    install = null
                }
            }
        render()
    }

    private fun render() {
        val release = available
        entry.text = if (release != null && preferences.getLong("deferred_version", -1) != release.code)
            "Settings · Update available" else "Settings"
        info?.text = buildString {
            append("Installed version: ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})\n\n")
            append(if (BuildConfig.DEBUG) "Automatic updates are off in development builds." else status)
            if (release != null) {
                append("\n\nVersion ${release.version}\n")
                append(release.notes.ifBlank { "No release notes provided." })
            }
        }
        check?.isEnabled = !busy && !BuildConfig.DEBUG
        install?.visibility = if (release == null) android.view.View.GONE else android.view.View.VISIBLE
        install?.isEnabled = !busy && installerFile == null
        install?.text = if (host.packageManager.canRequestPackageInstalls()) "Download and install" else "Allow installation"
        dialog?.getButton(AlertDialog.BUTTON_NEUTRAL)?.visibility =
            if (release == null || busy) android.view.View.GONE else android.view.View.VISIBLE
    }

    private fun checkNow(manual: Boolean) {
        if (busy || closed || BuildConfig.DEBUG) return
        busy = true
        if (manual) { status = "Checking for updates…"; render() }
        worker.execute {
            val result = runCatching { service.check() }
            host.runOnUiThread {
                if (closed) return@runOnUiThread
                busy = false
                result.onSuccess {
                    available = it
                    status = if (it == null) "No newer Android release found." else "An update is available."
                }.onFailure {
                    if (manual || dialog?.isShowing == true) status = "Couldn’t check for updates. Check Wi-Fi and try again."
                }
                render()
            }
        }
    }

    private fun installAvailable() {
        val release = available ?: return
        if (busy || closed || installerFile != null) return
        if (!host.packageManager.canRequestPackageInstalls()) {
            status = "Allow installs from Wonderframed in Android Settings, then return and try again."
            render()
            runCatching {
                host.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${host.packageName}")))
            }.onFailure {
                status = "Android didn’t open the install permission. This tablet may restrict installs."
                render()
            }
            return
        }
        busy = true
        status = "Downloading and verifying the update…"
        render()
        worker.execute {
            val result = runCatching { service.download(release) }
            host.runOnUiThread {
                busy = false
                val file = result.getOrNull()
                when {
                    closed -> file?.delete()
                    file == null -> status = if (result.exceptionOrNull() is GitHubApkUpdates.InvalidApk)
                        "This update does not match the installed app. Ask the prototype operator for help."
                    else "Couldn’t download or verify the update. Check Wi-Fi and try again."
                    !interactive || dialog?.isShowing != true -> {
                        file.delete()
                        status = "Installation paused. Open Settings and try again when ready."
                    }
                    else -> openInstaller(file)
                }
                if (!closed) render()
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun openInstaller(file: File) {
        runCatching {
            val uri = FileProvider.getUriForFile(host, "${host.packageName}.updates", file)
            val intent = Intent(Intent.ACTION_INSTALL_PACKAGE).apply {
                data = uri
                clipData = ClipData.newRawUri("Wonderframed update", uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                putExtra(Intent.EXTRA_RETURN_RESULT, true)
            }
            installerFile = file
            host.startActivityForResult(intent, INSTALL_REQUEST)
            status = "Follow Android’s instructions to install."
        }.onFailure {
            installerFile = null
            file.delete()
            status = "Android couldn’t start the installer. Check installation permissions and try again."
        }
    }

    fun onActivityResult(requestCode: Int, resultCode: Int) {
        if (requestCode != INSTALL_REQUEST) return
        installerFile?.delete()
        installerFile = null
        if (resultCode != Activity.RESULT_OK) {
            status = "The update wasn’t installed. You can try again in Settings."
            if (dialog?.isShowing != true) Toast.makeText(host, status, Toast.LENGTH_SHORT).show()
        }
        render()
    }

    private companion object { const val INSTALL_REQUEST = 9001 }
}
