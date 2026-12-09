package com.vibedash.runtime

import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.CancellationException

/** HTTP intermediaries may stream a valid body without preserving Content-Length. */
internal object BoundedDownload {
    fun copy(source: InputStream, target: OutputStream, declaredLength: Long, limit: Long): Long {
        require(declaredLength == -1L || declaredLength in 1..limit) { "Invalid download length" }
        val buffer = ByteArray(64 * 1024)
        var total = 0L
        while (true) {
            if (Thread.currentThread().isInterrupted) throw CancellationException()
            val count = source.read(buffer)
            if (count < 0) break
            total += count
            check(total <= limit && (declaredLength < 0 || total <= declaredLength)) { "Download exceeds limit" }
            target.write(buffer, 0, count)
        }
        check(total > 0 && (declaredLength < 0 || total == declaredLength)) { "Incomplete download" }
        return total
    }
}
