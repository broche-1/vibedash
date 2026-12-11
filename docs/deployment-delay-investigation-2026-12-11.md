# Deployment delay investigation — December 11, 2026

Scope: Tab A8 `084813f272d9cb5b7789427d7140883f`, Transit Board app `1f720c7f7c01454dcd07336c166908a9`. Read-only device inspection; no assignments or tablet changes.

## Reported observations

Times below are EST and supplied by Muse, rather than independently reconstructed historical events.

| Version | Deployment | Assigned | Loading | Active |
| --- | --- | --- | --- | --- |
| v1 | `216752eb25e16b0e011264d949b22799` | Dec 10 20:27 | Dec 11 17:04:42 | 17:04:45 |
| v2 | `75af5466a7293a2e3c77ef1d76115601` | Dec 11 17:55:21 | 18:09:54 | 18:09:56 |
| v3 | `a0de76946a92ad29b71bd2ac213410f4` | Dec 11 18:17:00 | 18:18:25 | 18:18:27 |

Muse reported v2 received at 17:55:37 and v3 at 18:17:29. No v1 receipt time was supplied, so its assignment-to-loading interval cannot be characterized as a measured receipt-to-loading interval.

## Confirmed behavior

The live tablet reports runtime 0.3.5, Android SDK 33, WebView 158.0.8127.92, collection enabled, and Transit Board v3 displayed with inner-render and MBTA fetch evidence. This confirms runtime observations, not visual correctness or a completed household task.

`MainActivity.pollDevice` accepts updated collection manifests but does not replace a running experience on ordinary updates. `showHome` opens the current deployment only when its tile is selected. `refreshNow` in collection mode reloads the displayed hosted assignment rather than selecting the newest tile assignment. This implements the documented next-opening policy in `public/agent-guide.md`.

`progress.acknowledge_manifest` records received when the tablet acknowledges the collection revision. Receipt means manifest delivery, not download or an attempted open. A long received-to-loading interval can therefore be time spent on Home, another tile, or an older running release. The source establishes this mechanism; it does not establish which user actions occurred in each historical interval.

## Observability limitation

`progress.record` stores one row per deployment and phase, replacing its observed time with `MAX`. Receipt is normally recorded once, but loading, active, inner-rendered, and displayed can move forward on later opens or heartbeats. These timestamps do not describe a single immutable activation attempt.

Live v3 inspection already differs from Muse's snapshot: loading is now 18:20:40.211, active 18:20:41.801, and displayed 18:22:27, while receipt remains 18:17:29. The same deployment has accumulated newer observations. Calculating original rollout latency from these mutable fields is unreliable.

Preserve latest observations for current-state/failure ordering. A future instrumentation change should add first observations and a bounded attempt history with an open trigger and attempt identifier; changing MAX to MIN would break recovery ordering. Distinguish waiting for tile open from replacement loading in agent-facing results.

## Dummy Dashboard

The live collection still lists deployment `75efd2261edf1e01a30f7de6f7e45afa` as received/awaiting-open with no render evidence. Muse's earlier report that the tile worked while status remained pending is a separate acknowledgement issue, not explained by intentional wait-to-open behavior. Current code includes batched reports for library tiles and displayed-heartbeat repair, covered by `control_plane.test_progress`; historical runtime/network logs are needed to attribute the December 10 incident. Missing observations cannot prove that the tile never opened.

## Disposition

No evidence found here of a 14-minute download or render operation. Intentional collection activation policy explains how the waiting interval arises, while mutable phase timestamps prevent reconstructing individual attempts. Do not silently change collection activation behavior or force a household screen replacement as part of this investigation. A controlled reproduction should correlate tile selection, manifest receipt, open start, device event time, and server receipt without recording private app content.


## Local follow-up implementation

Added first retained event/receipt times per deployment stage while keeping latest observations and status ordering unchanged. Existing rows migrate with `first_observation_complete: false`, since overwritten events cannot be reconstructed. New stages track independent earliest event and server receipt times. Agent guidance now explains these fields and the next-opening policy. This does not add per-attempt history or recover historical events, and it has not been deployed to the service or tablet.

Regression coverage includes repeated opens, out-of-order delivery, legacy migration, repeated initialization, and recovery from failure using the latest event while preserving the first activation.
