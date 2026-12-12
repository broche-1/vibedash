# Claude Duet connection spike

Date: December 11, 2026. Status: feasible from documentation and local code review; not verified in a real Claude or Duet account. Original investigation below; implementation has since been added locally. No production configuration or runtime changes were made during the spike.

## Recommendation

Reuse Wonderframed's remote MCP server and add Claude's hosted public OAuth client through a pinned, verified Client ID Metadata Document (CIMD). Start with a private custom connector in Claude, then verify it carries into Duet on the same account. Defer directory publication and a separate Claude plugin package until that test succeeds. No Android change or tablet re-pairing is expected.

Anthropic says Duet inherits connected apps from the user's Claude account. This supports the proposed route, but is not proof that Wonderframed works in Duet. Custom connector configuration happens in Claude, with the existing registry MCP URL: `https://vibedash-registry.onrender.com/mcp`.

## Evidence and gaps

| Area | Current evidence | Implication |
| --- | --- | --- |
| Duet | Anthropic documents shared Claude account connectors and paid-plan access | Connect in Claude first; test Duet separately |
| Transport | `control_plane/mcp_server.py` implements stateless Streamable HTTP and protocol versions 2025-03-26, 2025-06-18, 2025-11-25 | Matches documented Claude transport/version support |
| Discovery | Code implements protected-resource metadata, a 401 Bearer challenge, and authorization-server metadata advertising CIMD, public-client authentication, S256, and `tablet:manage` | Most handshake infrastructure already exists |
| Client identity | `assistant_oauth.py` automatically verifies only pinned OpenAI client documents; other clients require operator registration | Default Claude CIMD authentication will not work without adding its identity |
| Callback | Anthropic documents `https://claude.ai/api/mcp/auth_callback` for hosted clients | Pin this callback; do not add Claude Code loopback support for this scope |
| Token lifecycle | Authorization-code grant only; 30-day access tokens, no refresh tokens | Explicit reconnect is a pilot limitation; sustained unattended use needs rotating refresh tokens |
| Existing credentials | MCP requires an OAuth token bound to the exact `/mcp` resource | Portal-issued agent tokens and existing Muse tokens are not a usable MCP API-key shortcut |
| Authoring | MCP already exposes candidate upload, preview links, app source, capabilities, and assignment | Reuse current managed-app flow and stable `app_id`; no new dashboard delivery mechanism |
| Media | Custom connectors currently lack Claude's beta file transfers; existing tool surface is not a general binary-media uploader | Keep the first pilot to status reads and small HTML apps; photo/video delivery needs a separate design |
| Onboarding | `agent_connect.py` has Muse and Dots options, no Claude Duet option | Add customer-facing onboarding after the real connection test succeeds |

## Smallest implementation

1. Obtain the actual hosted Claude CIMD identity from official metadata or an observed Claude authorization request. This spike did not establish its exact URL; do not invent it. Verify document contents before adding support.
2. Generalize the existing pinned metadata verifier to include that exact Claude identity and callback, retaining bounded responses, HTTPS, no redirects, cache expiry, and no arbitrary outbound fetches. Require canonical MCP resource binding at authorization and exchange, as for OpenAI. Keep registered Muse clients working.
3. Add focused tests for valid Claude metadata, changed callbacks, malformed documents, unrecognized identities, missing/wrong resource, PKCE and replay, revocation, and tablet isolation. Verify consent-page callback CSP and display the destination hostname clearly, as Claude's auth documentation requires.
4. Deploy the server change and configure a private Claude custom connector with OAuth/CIMD. Owner signs into Wonderframed, selects the existing tablet, and approves full management access. Check `get_tablet` and `get_capabilities` in Claude and then Duet without changing content.
5. After that works, upload one small app candidate, open its preview, obtain approval for assignment, and verify the intended release and one complete task on the physical tablet. Preserve saved state and existing pairings. An active deployment alone does not prove task completion.

An operator-registered public client entered under Claude's "Your own OAuth client" could be an earlier diagnostic path, but must be configured deliberately and tested for resource binding. CIMD is the recommended customer path. DCR and confidential-client secrets add unnecessary scope for the first pilot.

## Acceptance and follow-up

- A real Claude connection returns the selected tablet's name and ID; Duet on the same account can make the same read.
- No raw credentials appear in prompts, tool arguments, results, or logs. Consent accurately states full tablet management access; it is not a read-only grant.
- A second account cannot read the household tablet without its own authorized grant. Revocation prevents further calls while retaining pairing and content.
- Expired access leads to an understandable reconnect flow. Do not advertise `offline_access` before refresh-token support exists.
- Validate managed app preview and assignment in Duet, including usable preview links, payload limits, and physical WebView behavior. Follow `public/agent-guide.md` and `docs/memory-efficiency.md` for any authored app.
- Add Claude Duet to setup only after successful verification. Custom connectors need no directory review; directory distribution is a separate project.

Suggested scope: one small authentication PR plus a real-account pilot. Add refresh-token rotation and reconnect UX before promising reliable long-running routines. Do not expand this spike into publishing, media transport, or Android work.

## Checks performed

`python3 -m unittest control_plane.test_mcp control_plane.test_assistant_oauth -q`: **19 tests passed**. These validate the existing implementation, not Claude compatibility.

Live discovery could not be verified: shell requests failed DNS resolution in the execution environment, and the web tool could not access either registry discovery URL. This does not establish that the registry is down. No owner authorization, live token exchange, or Duet tool call was performed.

## Sources

- [Get started with Claude Duet](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet): account connectors carry over.
- [Custom connectors using remote MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp): setup, public HTTPS reachability, custom-connector file-transfer limitation.
- [Build an MCP server for Claude](https://claude.com/docs/connectors/building): transport, versions, testing, and distribution.
- [Authentication for connectors](https://claude.com/docs/connectors/building/authentication): CIMD selection, exact callback, S256, scopes, refresh rotation, and endpoint latency requirements.

Sources checked December 11, 2026. Repo evidence: `control_plane/assistant_oauth.py`, `control_plane/mcp_server.py`, `control_plane/agent_connect.py`, `public/chatgpt-connection.md`, and `public/assistant-auth.md`.

## Implementation follow-through

The direct connection is implemented in `assistant_oauth.py`, with a Claude / Duet setup option and a dedicated setup page. Claude's real public metadata was fetched successfully at `https://claude.ai/oauth/mcp-oauth-client-metadata`; it declares the expected callback and the singular `token_endpoint_auth_method: "none"`. Both formats are now handled without opening arbitrary metadata fetches. See `public/claude-connection.md` for setup and remaining limitations, and `control_plane/test_claude_connection.py` for contract and security checks.

Elevated read-only networking also successfully fetched live registry discovery; the earlier DNS restriction was environmental. A real Claude/Duet account test is still pending. No marketplace submission is required for the direct custom connector.

Final implementation checks: all 94 backend tests passed, the agent relay test passed, and the mobile setup page rendered at 390px with no horizontal overflow. Live verification succeeded for both existing OpenAI documents and the Claude document through the implemented verifier. Claude rejected Python's default user agent with HTTP 403; the metadata request now identifies itself explicitly as Wonderframed, which succeeded. Deployment-host reachability still needs checking after server deployment; real-account authorization and Duet calls remain deferred.
