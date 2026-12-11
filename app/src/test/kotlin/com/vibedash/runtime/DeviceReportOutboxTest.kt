package com.vibedash.runtime

import org.junit.Assert.*
import org.junit.Test

class DeviceReportOutboxTest {
    @Test fun rapidTileChangesAndRecreationRetainAcknowledgements() {
        var saved = emptyList<DeviceReport>()
        val queue = DeviceReportOutbox(persist = { saved = it })
        val rendered = DeviceReport("a".repeat(32), "active", observedAt = 100)
        queue.put(rendered)
        queue.put(DeviceReport("b".repeat(32), "loading", observedAt = 101))
        val restored = DeviceReportOutbox(saved)
        assertTrue(restored.batch().contains(rendered))
        assertEquals(2, restored.batch().size)
        restored.acknowledge(restored.batch())
        assertTrue(restored.batch().isEmpty())
    }

    @Test fun acknowledgementCannotEraseNewerObservationOfSamePhase() {
        val queue = DeviceReportOutbox()
        queue.put(DeviceReport("a", "active", observedAt = 100))
        val inFlight = queue.batch()
        val newer = DeviceReport("a", "active", observedAt = 101)
        queue.put(newer)
        queue.acknowledge(inFlight)
        assertEquals(listOf(newer), queue.batch())
    }

    @Test fun offlineBacklogAndBatchesAreBounded() {
        val queue = DeviceReportOutbox()
        repeat(300) { queue.put(DeviceReport("$it", "received", observedAt = it.toLong())) }
        var count=0
        while(queue.batch().isNotEmpty()) {
            val batch=queue.batch()
            assertTrue(batch.size<=32)
            count+=batch.size
            queue.acknowledge(batch)
        }
        assertEquals(DeviceReportOutbox.LIMIT,count)
    }
}
