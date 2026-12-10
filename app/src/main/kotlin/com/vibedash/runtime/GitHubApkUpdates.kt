package com.vibedash.runtime

import android.content.Context
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.URI
import java.security.DigestOutputStream
import java.security.MessageDigest
import javax.net.ssl.HttpsURLConnection

@Suppress("DEPRECATION")
internal class GitHubApkUpdates(private val context: Context) {
    private val packages get() = context.packageManager
    private val packageId get() = context.packageName
    private val staging get() = context.cacheDir.resolve("apk-updates")

    fun check(): ApkUpdatePolicy.Release? {
        val bytes = ByteArrayOutputStream()
        val endpoint = URI("https://api.github.com/repos/${ApkUpdatePolicy.REPO}/releases/latest")
        fetch(endpoint, setOf("api.github.com"), accept = "application/vnd.github+json") { connection ->
            if (connection.responseCode == 404) return null
            requireOk(connection)
            connection.inputStream.use {
                BoundedDownload.copy(it, bytes, connection.contentLengthLong, 512L * 1024)
            }
        }
        val json = JSONObject(bytes.toString(Charsets.UTF_8.name()))
        val tag = json.getString("tag_name")
        if (json.optBoolean("draft") || json.optBoolean("prerelease") || !ApkUpdatePolicy.isAndroidRelease(tag)) return null
        val assets = json.getJSONArray("assets")
        val apk = (0 until assets.length()).map { assets.getJSONObject(it) }
            .singleOrNull { it.optString("name") == ApkUpdatePolicy.APK && it.optString("state") == "uploaded" }
            ?: throw IOException("Missing Android release asset")
        val release = ApkUpdatePolicy.release(
            tag, apk.getString("label"), apk.getLong("size"), apk.getString("digest"), json.optString("body"),
        )
        return release.takeIf { it.code > BuildConfig.VERSION_CODE }
    }

    fun download(release: ApkUpdatePolicy.Release): File {
        check(staging.isDirectory || staging.mkdirs()) { "Could not create update staging directory" }
        staging.listFiles()?.filter { System.currentTimeMillis() - it.lastModified() > 86_400_000L }
            ?.forEach { it.delete() }
        val file = File.createTempFile("vibedash-", ".apk", staging)
        var verified = false
        try {
            val digest = MessageDigest.getInstance("SHA-256")
            val hosts = setOf("github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com")
            fetch(release.download, hosts) { connection ->
                requireOk(connection)
                val declared = connection.contentLengthLong
                check(declared == -1L || declared == release.size)
                DigestOutputStream(file.outputStream().buffered(), digest).use { output ->
                    connection.inputStream.use {
                        check(BoundedDownload.copy(it, output, declared, release.size) == release.size)
                    }
                }
            }
            check(ApkUpdatePolicy.matchesDigest(release.sha, digest.digest())) { "Update digest mismatch" }

            val installed = packages.getPackageInfo(packageId, PackageManager.GET_SIGNING_CERTIFICATES)
            val archive = checkNotNull(packages.getPackageArchiveInfo(file.absolutePath, PackageManager.GET_SIGNING_CERTIFICATES))
            if ((archive.applicationInfo?.minSdkVersion ?: Int.MAX_VALUE) > android.os.Build.VERSION.SDK_INT ||
                !ApkUpdatePolicy.mayInstall(release, installed.longVersionCode, archive.longVersionCode,
                    archive.versionName, packageId, archive.packageName, signers(installed), signers(archive))) {
                throw InvalidApk()
            }
            verified = true
            return file
        } finally {
            if (!verified) file.delete()
        }
    }

    class InvalidApk : IOException("Update is not compatible with this installation")

    private fun signers(info: PackageInfo): Set<String> = info.signingInfo?.apkContentsSigners.orEmpty()
        .map { android.util.Base64.encodeToString(it.toByteArray(), android.util.Base64.NO_WRAP) }.toSet()

    private fun requireOk(connection: HttpsURLConnection) {
        if (connection.responseCode != 200) throw IOException("Update server unavailable")
    }

    private inline fun <T> fetch(
        initial: URI, hosts: Set<String>, accept: String = "application/octet-stream",
        read: (HttpsURLConnection) -> T,
    ): T {
        var uri = initial
        repeat(5) {
            require(ApkUpdatePolicy.mayFetch(uri, hosts))
            val connection = uri.toURL().openConnection() as HttpsURLConnection
            try {
                connection.instanceFollowRedirects = false
                connection.connectTimeout = 10_000
                connection.readTimeout = 15_000
                connection.setRequestProperty("Accept", accept)
                connection.setRequestProperty("Accept-Encoding", "identity")
                connection.setRequestProperty("User-Agent", "Wonderframed-Android")
                if (connection.responseCode !in setOf(301, 302, 303, 307, 308)) return read(connection)
                uri = uri.resolve(connection.getHeaderField("Location") ?: throw IOException("Missing redirect"))
            } finally {
                connection.disconnect()
            }
        }
        throw IOException("Too many redirects")
    }
}
