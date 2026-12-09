# Native family launcher verification

`LauncherRuntimeTest.java` uses the Android instrumentation runner against an isolated app ID and local HTTPS registry. Never run the fixture against a household device or use a household PIN.

Prepare one managed app tile named `Protected breakfast`, with `requires_pin: true` and the synthetic PIN `617392`. The app should load a visible HTML page. Install the isolated build and instrumentation APK, provision its private registry config, and run:

```sh
adb shell am instrument -w -e class com.vibedash.runtime.LauncherRuntimeTest com.vibedash.runtime.managedsmoke.test/android.test.InstrumentationTestRunner
```

The test verifies Home on launch, no WebView before unlock, wrong PIN rejection, correct PIN opening, Home relocking, relocking after activity recreation, and a cooldown after five incorrect PINs that survives recreation. Run again with the fixture registry stopped to verify cached Home, offline PIN verification, and cached managed app reopening. The test does not attest gameplay or physical-device behavior.

Backend checks: `python3 -m unittest control_plane.test_registry control_plane.test_interactive control_plane.test_launcher -q`. Relay: `node --test api/agent-relay.test.mjs`. Native: `gradle :app:testDebugUnitTest :app:assembleDebug :app:lintDebug`.
