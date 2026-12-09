# VibeDash

When asked to build or update a household dashboard, read the [agent guide](public/agent-guide.md) before choosing the dashboard or attempting deployment. The [README](README.md#deploy-from-an-agent) documents the current deployment API and test setup.

For self-contained interactive apps, prefer the managed app candidate/preview/assign API described in the guide. Discover capabilities before building and keep the same app_id for updates. VibeDash provides private delivery and offline reopening after a verified download. For interactive apps requiring external hosting, deploy a standalone HTTPS app URL, not an assistant share/preview/editor page. Check the actual Android WebView version and test rendering, touch, and a complete task on the target device; deployment status active only confirms the outer page opened. Read the runtime compatibility section of the VibeDash agent guide before publishing.
