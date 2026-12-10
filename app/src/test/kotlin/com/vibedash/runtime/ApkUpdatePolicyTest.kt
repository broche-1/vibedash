package com.vibedash.runtime

import java.net.URI
import java.security.MessageDigest
import org.junit.Assert.*
import org.junit.Test

class ApkUpdatePolicyTest {
    private val sha = "a".repeat(64)
    private val release = ApkUpdatePolicy.release("android-v0.3.2", "android-version-code:6", 123, "sha256:$sha", "Notes")
    private val id = "com.vibedash.runtime"

    @Test fun releaseMetadataBuildsOnlyTheExpectedAssetUrl() {
        assertEquals("https://github.com/broche-1/vibedash/releases/download/android-v0.3.2/vibedash-android.apk",
            release.download.toString())
        assertEquals("0.3.2", release.version)
        assertEquals("Notes", release.notes)
    }

    @Test fun rejectsMalformedMetadata() {
        listOf(
            { ApkUpdatePolicy.release("android-v0.3.2/aar", "android-version-code:6", 123, "sha256:$sha", "") },
            { ApkUpdatePolicy.release(release.tag, "android-version-code:2147483648", 123, "sha256:$sha", "") },
            { ApkUpdatePolicy.release(release.tag, "android-version-code:6", ApkUpdatePolicy.MAX_APK + 1, "sha256:$sha", "") },
            { ApkUpdatePolicy.release(release.tag, "android-version-code:6", 123, sha, "") },
        ).forEach { validate -> assertThrows(IllegalArgumentException::class.java) { validate() } }
    }

    @Test fun rejectsUnsafeRedirects() {
        val hosts = setOf("github.com", "release-assets.githubusercontent.com")
        assertTrue(ApkUpdatePolicy.mayFetch(release.download, hosts))
        assertTrue(ApkUpdatePolicy.mayFetch(URI("https://release-assets.githubusercontent.com/path?a=1"), hosts))
        listOf("http://github.com/", "https://github.com.evil.invalid/", "https://user@github.com/",
            "https://github.com:444/", "https://github.com/#fragment").forEach {
            assertFalse(ApkUpdatePolicy.mayFetch(URI(it), hosts))
        }
    }

    @Test fun checksPayloadDigest() {
        val digest = MessageDigest.getInstance("SHA-256").digest("abc".toByteArray())
        assertTrue(ApkUpdatePolicy.matchesDigest("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", digest))
        assertFalse(ApkUpdatePolicy.matchesDigest(sha, digest))
    }

    @Test fun acceptsOnlyNewerMatchingPackageVersionAndSigner() {
        val signers = setOf("expected")
        assertTrue(ApkUpdatePolicy.mayInstall(release, 5, 6, "0.3.2", id, id, signers, signers))
        assertFalse(ApkUpdatePolicy.mayInstall(release, 6, 6, "0.3.2", id, id, signers, signers))
        assertFalse(ApkUpdatePolicy.mayInstall(release, 5, 7, "0.3.2", id, id, signers, signers))
        assertFalse(ApkUpdatePolicy.mayInstall(release, 5, 6, "0.3.3", id, id, signers, signers))
        assertFalse(ApkUpdatePolicy.mayInstall(release, 5, 6, "0.3.2", id, "other.id", signers, signers))
        assertFalse(ApkUpdatePolicy.mayInstall(release, 5, 6, "0.3.2", id, id, signers, setOf("different")))
        assertFalse(ApkUpdatePolicy.mayInstall(release, 5, 6, "0.3.2", id, id, emptySet(), emptySet()))
    }
}
