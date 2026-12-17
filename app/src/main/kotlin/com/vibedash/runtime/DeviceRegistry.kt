package com.vibedash.runtime

import android.content.Context
import android.net.Uri
import android.util.Base64
import org.json.JSONObject
import java.io.File
import java.net.URI
import java.security.MessageDigest
import java.security.SecureRandom
import javax.net.ssl.HttpsURLConnection

internal class DeviceRegistry private constructor(
    private val base: URI,
    private val token: String,
    private val canPair: Boolean,
) {
    val cacheKey: String = MessageDigest.getInstance("SHA-256")
        .digest("${base.resolve("/v1/device/assignment")}\n$token".toByteArray())
        .joinToString("") { "%02x".format(it) }

    @Volatile var receivedSwitch: String? = null
    @Volatile var surface = "idle"
    @Volatile var launcherRevision: Int? = null

    sealed interface State {
        data class Pairing(val code: String, val qrToken: String? = null) : State
        data class Assigned(val url: Uri?, val deploymentId: String?, val launcherRevision: Int? = null, val hosted: Boolean = false) : State
        data object Unpaired : State
    }


    private class UnpairedDevice : IllegalStateException()

    fun portalLink(): String = base.resolve("/portal").toString()

    private var pairingToken: String? = null

    fun pairingLink(code: String): String =
        base.resolve("/portal#code=${pairingToken ?: code}").toString()

    fun isManagedDashboard(url: Uri): Boolean {
        val path = url.encodedPath ?: return false
        return path.matches(Regex("/v1/device/dashboard/[a-f0-9]{32}")) &&
            base.resolve(path).toString() == url.toString()
    }

    fun dashboardHeaders(url: Uri): Map<String, String>? =
        if (isManagedDashboard(url)) mapOf("Authorization" to "Bearer $token") else null

    fun mediaFileName(url: Uri): String? {
        val path = url.encodedPath ?: return null
        val match = MEDIA_PATH.matchEntire(path) ?: return null
        if (base.resolve(path).toString() != url.toString()) return null
        return match.groupValues[1]
    }

    fun appReleaseId(url: Uri): String? {
        val path = url.encodedPath ?: return null
        val match = Regex("/v1/device/apps/([a-f0-9]{32})").matchEntire(path) ?: return null
        return match.groupValues[1].takeIf { base.resolve(path).toString() == url.toString() }
    }

    fun downloadApp(url: Uri, directory: File): ManagedAppView.Package {
        val id = requireNotNull(appReleaseId(url))
        check(directory.isDirectory || directory.mkdirs())
        directory.listFiles()?.filter { it.extension == "part" }?.forEach { it.delete() }
        val target = directory.resolve("$id.json")
        if (target.isFile) {
            runCatching { ManagedAppView.read(target, id) }.getOrNull()?.let { return it }
            target.delete()
        }
        val temporary = File.createTempFile("app-", ".part", directory)
        val connection = base.resolve(url.encodedPath!!).toURL().openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10_000
            connection.readTimeout = 15_000
            connection.setRequestProperty("Accept-Encoding", "identity")
            connection.setRequestProperty("Authorization", "Bearer $token")
            check(connection.responseCode == 200)
            connection.inputStream.use { source -> temporary.outputStream().use { output ->
                BoundedDownload.copy(source, output, connection.contentLengthLong, 8L * ManagedAppView.MAX_HTML_BYTES)
            } }
            ManagedAppView.read(temporary, id)
            check(temporary.renameTo(target))
            return ManagedAppView.read(target, id)
        } finally {
            connection.disconnect()
            temporary.delete()
        }
    }

    fun isManagedContent(url: Uri): Boolean = isManagedDashboard(url) || mediaFileName(url) != null || appReleaseId(url) != null

    fun downloadMedia(url: Uri, directory: File): File {
        val name = requireNotNull(mediaFileName(url))
        check(directory.isDirectory || directory.mkdirs())
        val target = directory.resolve(name)
        if (target.isFile && target.length() in 1..MEDIA_LIMIT) return target
        val temporary = File.createTempFile("download-", ".part", directory)
        val connection = base.resolve(url.encodedPath!!).toURL().openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10_000
            connection.readTimeout = 15_000
            connection.setRequestProperty("Accept-Encoding", "identity")
            connection.setRequestProperty("Authorization", "Bearer $token")
            check(connection.responseCode == 200)
            connection.inputStream.use { source -> temporary.outputStream().use { output ->
                BoundedDownload.copy(source, output, connection.contentLengthLong, MEDIA_LIMIT)
            } }
            check(temporary.renameTo(target))
            return target
        } finally {
            connection.disconnect()
            temporary.delete()
        }
    }

    fun fetchState(displayedId: String?): State = try {
        readState(displayedId)
    } catch (_: UnpairedDevice) {
        State.Unpaired
    }

    private fun readState(displayedId: String?): State {
        val assignment = request("/v1/device/assignment", displayedId = displayedId)
        if (assignment == null) {
            check(canPair)
            val pairing = requireNotNull(request("/v1/device/pairing", method = "POST"))
            // The operator may have claimed the code between the two requests.
            if (pairing.isNull("code")) {
                return readAssignment(requireNotNull(request("/v1/device/assignment", displayedId = displayedId)))
            }
            val code = pairing.getString("code")
            require(code.matches(Regex("[0-9A-F]{8}")))
            pairingToken = pairing.optString("pairing_token").takeIf { it.matches(Regex("[A-Za-z0-9_-]{43}")) }
            return State.Pairing(code, pairingToken)
        }
        return readAssignment(assignment)
    }

    private fun readAssignment(payload: JSONObject): State.Assigned {
        val value = payload.get("url")
        val url = if (value == JSONObject.NULL) null else requireNotNull(parseAppUrl(value as String))
        val id = if (payload.isNull("deployment_id")) null else payload.getString("deployment_id")
        require(id == null || (url != null && id.matches(Regex("[a-f0-9]{32}"))))
        return State.Assigned(url, id, payload.optJSONObject("launcher")?.takeIf { it.optBoolean("enabled") }?.getInt("revision"), payload.optBoolean("hosted"))
    }

    fun fetchLauncher(): JSONObject = requireNotNull(request("/v1/device/launcher"))

    fun report(reports: List<DeviceReport>) {
        val body = JSONObject().put("reports", org.json.JSONArray(reports.map(::reportJson)))
        requireNotNull(request("/v1/device/report", method = "POST", body = body))
    }

    private fun request(
        path: String,
        method: String = "GET",
        body: JSONObject? = null,
        displayedId: String? = null,
    ): JSONObject? {
        val connection = base.resolve(path).toURL().openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 5_000
            connection.readTimeout = 5_000
            connection.setRequestProperty("Authorization", "Bearer $token")
            if (path == "/v1/device/assignment") {
                connection.setRequestProperty("X-VibeDash-Displayed-Deployment", displayedId ?: "none")
                connection.setRequestProperty("X-Wonderframed-Surface", surface)
                receivedSwitch?.let { connection.setRequestProperty("X-Wonderframed-Switch", it) }
                launcherRevision?.let { connection.setRequestProperty("X-Wonderframed-Launcher-Revision", it.toString()) }
                connection.setRequestProperty("X-VibeDash-Runtime", JSONObject()
                    .put("android_sdk", android.os.Build.VERSION.SDK_INT)
                    .put("vibedash_version", BuildConfig.VERSION_NAME)
                    .put("webview_version", android.webkit.WebView.getCurrentWebViewPackage()?.versionName ?: "unknown")
                    .put("remote_switch_v1", true).put("launcher_v1", true).put("managed_apps_v1", true)
                    .put("deployment_observations_v1", true).put("hosted_probe_v1", true).toString())
            }
            connection.requestMethod = method
            if (body != null) {
                val bytes = body.toString().toByteArray(Charsets.UTF_8)
                connection.doOutput = true
                connection.setFixedLengthStreamingMode(bytes.size)
                connection.setRequestProperty("Content-Type", "application/json")
                connection.outputStream.use { it.write(bytes) }
            }
            val status = connection.responseCode
            if (status == 401) return null
            if (status == 410) throw UnpairedDevice()
            // A new assignment may have superseded an in-flight report.
            if (status == 409 && path == "/v1/device/report") return JSONObject()
            check(status == 200 || status == 201)
            return connection.inputStream.bufferedReader(Charsets.UTF_8).use {
                val limit = if (path == "/v1/device/launcher") 256 * 1024 else 8192
                val text = CharArray(limit + 1)
                var count = 0
                while (count < text.size) {
                    val read = it.read(text, count, text.size - count)
                    if (read == -1) break
                    count += read
                }
                check(count in 1..limit)
                JSONObject(String(text, 0, count))
            }
        } finally {
            connection.disconnect()
        }
    }

    fun renewIdentity(context: Context): DeviceRegistry? =
        if (canPair) withLocalIdentity(context, base, renew = true) else null

    companion object {
        fun reportJson(report: DeviceReport): JSONObject = JSONObject()
            .put("id", report.id).put("status", report.status).put("observed_at", report.observedAt).put("event_time_ms", report.eventTimeMillis)
            .apply { report.failureReason?.let { put("failure_reason", it) }; report.apiOrigin?.let { put("api_origin", it) } }

        fun readReport(data: JSONObject): DeviceReport = DeviceReport(
            data.getString("id"), data.getString("status"),
            data.optString("failure_reason").takeIf { it.isNotEmpty() }, data.getLong("observed_at"),
            data.optString("api_origin").takeIf { it.isNotEmpty() }, data.optLong("event_time_ms", data.getLong("observed_at")*1000))

        private val MEDIA_PATH = Regex("/v1/device/media/([a-f0-9]{32}[.](?:jpg|png|webp|mp4))")
        private const val MEDIA_LIMIT = 24L * 1024 * 1024


        fun fromConfiguration(context: Context): DeviceRegistry? {
            val file = context.filesDir.resolve("device.json")
            val config = if (file.exists()) JSONObject(file.readText()) else null
            val origin = config?.getString("registry") ?: BuildConfig.REGISTRY_ORIGIN
            if (origin.isEmpty()) return null
            val base = URI(origin)
            require(
                base.scheme == "https" && base.host != null && base.userInfo == null &&
                    base.query == null && base.fragment == null && base.path in listOf("", "/")
            )
            if (config?.has("token") == true) {
                val token = config.getString("token")
                require(token.matches(Regex("[A-Za-z0-9_-]{43}")))
                return DeviceRegistry(base, token, canPair = false)
            }
            return withLocalIdentity(context, base, renew = false)
        }

        private fun withLocalIdentity(context: Context, base: URI, renew: Boolean): DeviceRegistry {
            val prefs = context.getSharedPreferences("device_identity", Context.MODE_PRIVATE)
            val key = base.resolve("/v1/device/pairing").toString()
            val token = synchronized(DeviceRegistry::class.java) {
                val existing = if (renew) null else prefs.getString(key, null)
                existing ?: run {
                    val bytes = ByteArray(32)
                    SecureRandom().nextBytes(bytes)
                    val generated = Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
                    check(prefs.edit().putString(key, generated).commit())
                    generated
                }
            }
            return DeviceRegistry(base, token, canPair = true)
        }

        fun parseAppUrl(value: String): Uri? {
            val url = runCatching { URI(value) }.getOrNull() ?: return null
            if (url.scheme != "https" || url.host == null || url.userInfo != null ||
                (url.port != -1 && url.port != 443)
            ) return null
            return Uri.parse(value)
        }
    }
}
