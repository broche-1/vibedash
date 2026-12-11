package com.vibedash.runtime

/** Bounded metadata only. A report stays queued across Home, retries, and activity recreation. */
internal data class DeviceReport(
    val id: String, val status: String, val failureReason: String? = null,
    val observedAt: Long = System.currentTimeMillis() / 1000, val apiOrigin: String? = null,
    val eventTimeMillis: Long = System.currentTimeMillis(),
) {
    val key: String get() = "$id:$status:${apiOrigin.orEmpty()}"
}

internal class DeviceReportOutbox(
    initial: List<DeviceReport> = emptyList(),
    private val persist: (List<DeviceReport>) -> Unit = {},
) {
    private val reports = linkedMapOf<String, DeviceReport>()
    init { initial.takeLast(LIMIT).forEach { reports[it.key] = it } }

    @Synchronized fun put(report: DeviceReport) {
        reports.remove(report.key)
        reports[report.key] = report
        while (reports.size > LIMIT) reports.remove(reports.keys.first())
        persist(reports.values.toList())
    }

    @Synchronized fun batch(): List<DeviceReport> = reports.values.take(32)

    @Synchronized fun acknowledge(batch: List<DeviceReport>) {
        batch.forEach { if (reports[it.key] == it) reports.remove(it.key) }
        persist(reports.values.toList())
    }

    @Synchronized fun clear() { reports.clear(); persist(emptyList()) }
    companion object { const val LIMIT = 256 }
}
