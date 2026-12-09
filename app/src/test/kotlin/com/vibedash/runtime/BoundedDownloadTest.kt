package com.vibedash.runtime

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream

class BoundedDownloadTest {
    @Test fun chunkedBodyWithoutContentLengthIsAccepted() {
        val bytes = ByteArray(150_003) { (it % 251).toByte() }
        val output = ByteArrayOutputStream()
        assertEquals(bytes.size.toLong(), BoundedDownload.copy(ByteArrayInputStream(bytes), output, -1, 200_000))
        assertArrayEquals(bytes, output.toByteArray())
    }

    @Test fun declaredLengthsAreCheckedAndUnknownLengthsStayBounded() {
        val bytes = byteArrayOf(1, 2, 3)
        assertEquals(3L, BoundedDownload.copy(ByteArrayInputStream(bytes), ByteArrayOutputStream(), 3, 10))
        for (declared in listOf(-1L, 2L, 4L)) {
            val limit = if (declared == -1L) 2L else 10L
            assertThrows(IllegalStateException::class.java) {
                BoundedDownload.copy(ByteArrayInputStream(bytes), ByteArrayOutputStream(), declared, limit)
            }
        }
        assertThrows(IllegalStateException::class.java) {
            BoundedDownload.copy(ByteArrayInputStream(ByteArray(0)), ByteArrayOutputStream(), -1, 10)
        }
        assertThrows(IllegalArgumentException::class.java) {
            BoundedDownload.copy(ByteArrayInputStream(bytes), ByteArrayOutputStream(), 11, 10)
        }
    }
}
