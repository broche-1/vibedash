package com.vibedash.runtime

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TileRefreshTest {
    @Test fun ignoresMetadataChangesAndFailedReleases() {
        assertFalse(shouldRefreshTile("a", "b", "a", "dashboard", 0))
        assertFalse(shouldRefreshTile("b", "b", "a", "dashboard", 0))
        assertTrue(shouldRefreshTile("c", "b", "a", "dashboard", 0))
    }

    @Test fun activeGameWaitsUntilIdle() {
        assertFalse(shouldRefreshTile("b", "a", "a", "game", 59_999))
        assertTrue(shouldRefreshTile("b", "a", "a", "game", 60_000))
        assertTrue(shouldRefreshTile("b", "a", null, "game", 0))
    }
}
