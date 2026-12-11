# Isolated Android reporting regression

Use `FeedbackRuntimeTest.java` and `serve_fixture.py` only with a separate emulator, temporary database, and application ID `com.vibedash.runtime.feedbacksmoke`. Never use the household APK identity, database, PIN, tokens, or tablet.

Copy the Android source into a temporary project. Keep the namespace, set the isolated application ID and `android.test.InstrumentationTestRunner`, add Android test runner/base libraries, and place the Java fixture under `app/src/androidTest/java/com/vibedash/runtime/`. Generate a fresh localhost test certificate and trust it in that temporary **debug** build only. Keep certificate keys and provisioned device files outside Git and logs; do not modify production trust or disable certificate verification.

Start the fixture with `PYTHONPATH=<checkout> python3 tests/agent-feedback/serve_fixture.py <temporary-fixture-directory>`. It expects `cert.pem` and `key.pem` in that directory, listens on loopback HTTPS 9443, and writes a synthetic `device.json` for the test app. Map the emulator's port 443 with `adb reverse tcp:443 tcp:9443`, provision the file into the isolated app's private files directory, and install the test APK. The fixture intentionally rejects device reports with 503 until the instrumentation enables them. Its test routes must never be deployed to production.

Run `adb -s <test-emulator> shell am instrument -w -e class com.vibedash.runtime.FeedbackRuntimeTest com.vibedash.runtime.feedbacksmoke.test/android.test.InstrumentationTestRunner`.

The test opens a managed app, saves a counter, returns Home before a normal polling cycle, restarts the activity, verifies that the active acknowledgement is still queued, enables report delivery, and checks that the registry becomes active while the surface remains Home. It then reopens the board and checks the saved counter. This reproduces the formerly lost-acknowledgement path; it does not attest a household task or physical-device performance.

Verified Dec 11, 2026 on an isolated Android 35 emulator with WebView 124.0.6367.219. Production debug/release builds, Android lint, outbox unit tests, backend regressions, and hosted probe/OAuth browser tests are separate checks. This is not a physical Tab A8 or 2GB qualification.

After testing, remove only the test reverse mapping, stop the fixture, and shut down the test emulator. Keep test-trust configuration out of production artifacts.
