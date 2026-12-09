# VibeDash

When asked to build or update a household dashboard, read the [agent guide](public/agent-guide.md) before choosing the dashboard or attempting deployment. The [README](README.md#deploy-from-an-agent) documents the current deployment API and test setup.

For self-contained interactive apps, prefer the managed app candidate/preview/assign API described in the guide. Discover capabilities before building and keep the same app_id for updates. VibeDash provides private delivery and offline reopening after a verified download. For interactive apps requiring external hosting, deploy a standalone HTTPS app URL, not an assistant share/preview/editor page. Check the actual Android WebView version and test rendering, touch, and a complete task on the target device; deployment status active only confirms the outer page opened. Read the runtime compatibility section of the VibeDash agent guide before publishing.

Keep setup and configuration agent-first; use the portal only when the supported agent interface cannot complete the task. For requested tile protection, ask for a parent-chosen six-digit PIN only if none is configured, never echo it, and never change an existing PIN without explicit authorization. Unlocking belongs in VibeDash’s native tablet keypad when the protected tile is selected, never in dashboard HTML. Discover installed runtime capabilities before promising support. See the configuration guidance in the agent guide.

For a second parent, use the shared-household invitation API after explicit approval of full tablet access. Do not unpair the existing tablet or reuse its initial pairing code. Share the private, single-use invitation with the requesting parent; do not send it to anyone else without explicit instructions.
