const JSON_LIMIT = 8192;

function json(body, status) {
    return Response.json(body, {status, headers: {"Cache-Control": "no-store"}});
}

function registryPath(search, method) {
    const operation = search.get("operation");
    if (operation === "device" && method === "GET") return "/v1/agent/device";
    if (operation === "deploy" && (method === "GET" || method === "POST")) return "/v1/agent/deployments";
    if (operation === "publish" && method === "POST") return "/v1/agent/publish";
    if (operation === "rollback" && method === "POST") return "/v1/agent/rollback";
    if (operation === "launcher" && ["GET", "POST"].includes(method)) return "/v1/agent/launcher";
    if (operation === "household" && ["GET", "POST"].includes(method)) return "/v1/agent/household";
    const id = search.get("id");
    if (operation === "capabilities" && method === "GET") return "/v1/agent/capabilities";
    if (operation === "apps" && ["GET", "POST"].includes(method)) return "/v1/agent/apps";
    if (/^[a-f0-9]{32}$/.test(id ?? "")) {
        if (operation === "app" && ["GET", "DELETE"].includes(method)) return `/v1/agent/apps/${id}`;
        if (operation === "app-assign" && method === "POST") return `/v1/agent/apps/${id}/assign`;
        if (operation === "app-archive" && method === "POST") return `/v1/agent/apps/${id}/archive`;
        if (operation === "app-verify" && method === "POST") return `/v1/agent/apps/${id}/verify`;
        if (operation === "app-source" && method === "GET") return `/v1/agent/apps/${id}/source`;
    }
    if (operation === "status" && method === "GET" && /^[a-f0-9]{32}$/.test(id ?? "")) {
        return `/v1/agent/deployments/${id}`;
    }
    return null;
}

export default {
    async fetch(request) {
        const query = new URL(request.url).searchParams;
        if (query.get("operation") === "device" && ["POST", "PATCH"].includes(request.method)) {
            return Response.json({
                error: "Device is read-only. To rename, POST /v1/agent/household with action rename.",
                discover: "GET /v1/agent/capabilities",
            }, {status: 405, headers: {Allow: "GET", "Cache-Control": "no-store"}});
        }
        const path = registryPath(query, request.method);
        if (!path) return json({error: "Unknown agent route."}, 404);

        const upstream = URL.parse(process.env.VIBEDASH_AGENT_UPSTREAM ?? "");
        if (!upstream || upstream.protocol !== "https:" || upstream.port || upstream.username ||
            upstream.password || upstream.pathname !== "/" || upstream.search || upstream.hash) {
            return json({error: "Agent relay is offline."}, 503);
        }

        const authorization = request.headers.get("authorization");
        if (!/^Bearer [A-Za-z0-9_-]{43}$/i.test(authorization ?? "")) {
            return json({error: "A Wonderframed agent credential is required."}, 401);
        }

        const headers = {Authorization: authorization, Accept: "application/json"};
        let body;
        if (request.method === "POST") {
            const contentType = request.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
            if (contentType !== "application/json") return json({error: "Use application/json."}, 415);
            body = await request.arrayBuffer();
            const limit = path === "/v1/agent/apps" ? 2 * 1024 * 1024 : path === "/v1/agent/publish" ? 262_144 : JSON_LIMIT;
            if (body.byteLength > limit) return json({error: "Request body is too large."}, 413);
            headers["Content-Type"] = "application/json";
        }

        try {
            const response = await fetch(new URL(path, upstream), {
                method: request.method, headers, body,
                redirect: "error", signal: AbortSignal.timeout(5000),
            });
            if (path.endsWith("/source") && response.headers.get("content-type")?.startsWith("text/plain")) {
                return new Response(await response.text(), {status: response.status, headers: {
                    "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
                }});
            }
            if (!response.headers.get("content-type")?.startsWith("application/json")) {
                return json({error: "The registry did not return an API response."}, 502);
            }
            return json(await response.json(), response.status);
        } catch {
            return json({error: "The registry could not be reached."}, 502);
        }
    },
};
