package com.vibedash.runtime

import java.net.URI
import java.security.MessageDigest

internal object ApkUpdatePolicy {
    const val REPO = "broche-1/vibedash"
    const val APK = "vibedash-android.apk"
    const val MAX_APK = 64L * 1024 * 1024
    private val tagPattern = Regex("android-v[0-9]{1,5}\\.[0-9]{1,5}\\.[0-9]{1,5}")
    private val hashPattern = Regex("[0-9a-f]{64}")
    private val labelPattern = Regex("android-version-code:([1-9][0-9]{0,9})")

    data class Release(val tag: String, val code: Long, val size: Long, val sha: String, val notes: String) {
        val version: String get() = tag.removePrefix("android-v")
        val download: URI get() = URI("https://github.com/$REPO/releases/download/$tag/$APK")
    }

    fun isAndroidRelease(tag: String) = tagPattern.matches(tag)

    fun release(tag: String, label: String, size: Long, digest: String, notes: String): Release {
        require(isAndroidRelease(tag))
        val code = requireNotNull(labelPattern.matchEntire(label)).groupValues[1].toLong()
        require(code in 1..2_100_000_000L)
        require(size in 1..MAX_APK)
        require(digest.startsWith("sha256:"))
        val sha = digest.removePrefix("sha256:")
        require(hashPattern.matches(sha))
        return Release(tag, code, size, sha, notes.take(8_000))
    }

    fun mayFetch(uri: URI, hosts: Set<String>): Boolean =
        uri.scheme == "https" && uri.host in hosts && uri.userInfo == null &&
            uri.port in listOf(-1, 443) && uri.fragment == null

    fun matchesDigest(expected: String, actual: ByteArray): Boolean {
        if (!hashPattern.matches(expected)) return false
        val expectedBytes = expected.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
        return MessageDigest.isEqual(expectedBytes, actual)
    }

    fun mayInstall(
        release: Release, installedCode: Long, archiveCode: Long, archiveVersion: String?,
        installedId: String, archiveId: String?, installedSigners: Set<String>, archiveSigners: Set<String>,
    ): Boolean =
        archiveId == installedId && archiveCode == release.code && archiveCode > installedCode &&
            archiveVersion == release.version && installedSigners.isNotEmpty() && archiveSigners == installedSigners
}
