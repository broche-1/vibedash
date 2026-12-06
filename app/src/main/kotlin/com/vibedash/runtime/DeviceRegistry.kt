package com.vibedash.runtime

import android.content.Context
import android.net.Uri
import android.util.Base64
import org.json.JSONObject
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

    sealed interface State {
        data class Pairing(val code: String) : State
        data class Assigned(val url: Uri?, val deploymentId: String?) : State
    }

    data class Report(val id: String, val status: String)

    fun pairingLink(code: String): String =
        base.resolve("/portal#code=$code").toString()

    fun fetchState(): State {
        val assignment = request("/v1/device/assignment")
        if (assignment == null) {
            check(canPair)
            val pairing = requireNotNull(request("/v1/device/pairing", method = "POST"))
            // The operator may have claimed the code between the two requests.
            if (pairing.isNull("code")) return readAssignment(requireNotNull(request("/v1/device/assignment")))
            val code = pairing.getString("code")
            require(code.matches(Regex("[0-9A-F]{8}")))
            return State.Pairing(code)
        }
        return readAssignment(assignment)
    }

    private fun readAssignment(payload: JSONObject): State.Assigned {
        val value = payload.get("url")
        val url = if (value == JSONObject.NULL) null else requireNotNull(parseAppUrl(value as String))
        val id = if (payload.isNull("deployment_id")) null else payload.getString("deployment_id")
        require(id == null || (url != null && id.matches(Regex("[a-f0-9]{32}"))))
        return State.Assigned(url, id)
    }

    fun report(report: Report) {
        val body = JSONObject().put("id", report.id).put("status", report.status)
        requireNotNull(request("/v1/device/report", method = "POST", body = body))
    }

    private fun request(path: String, method: String = "GET", body: JSONObject? = null): JSONObject? {
        val connection = base.resolve(path).toURL().openConnection() as HttpsURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 5_000
            connection.readTimeout = 5_000
            connection.setRequestProperty("Authorization", "Bearer $token")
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
            // A new assignment may have superseded an in-flight report.
            if (status == 409 && path == "/v1/device/report") return JSONObject()
            check(status == 200 || status == 201)
            return connection.inputStream.bufferedReader(Charsets.UTF_8).use {
                val text = CharArray(8193)
                var count = 0
                while (count < text.size) {
                    val read = it.read(text, count, text.size - count)
                    if (read == -1) break
                    count += read
                }
                check(count in 1..8192)
                JSONObject(String(text, 0, count))
            }
        } finally {
            connection.disconnect()
        }
    }

    companion object {
        fun fromFile(context: Context): DeviceRegistry? {
            val file = context.filesDir.resolve("device.json")
            if (!file.exists()) return null
            val config = JSONObject(file.readText())
            val base = URI(config.getString("registry"))
            require(
                base.scheme == "https" && base.host != null && base.userInfo == null &&
                    base.query == null && base.fragment == null && base.path in listOf("", "/")
            )
            if (config.has("token")) {
                val token = config.getString("token")
                require(token.matches(Regex("[A-Za-z0-9_-]{43}")))
                return DeviceRegistry(base, token, canPair = false)
            }
            val prefs = context.getSharedPreferences("device_identity", Context.MODE_PRIVATE)
            val key = base.resolve("/v1/device/pairing").toString()
            val token = prefs.getString(key, null) ?: synchronized(DeviceRegistry::class.java) {
                prefs.getString(key, null) ?: run {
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
