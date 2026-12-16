package com.vibedash.runtime

internal fun shouldRefreshTile(
    desired: String, attempted: String?, displayed: String?, kind: String, idleMillis: Long,
): Boolean {
    if (desired == attempted || desired == displayed) return false
    return displayed == null || kind != "game" || idleMillis >= 60_000L
}
