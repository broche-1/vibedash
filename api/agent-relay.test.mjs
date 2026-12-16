import test from 'node:test';
import assert from 'node:assert/strict';
import relay from './agent-relay.mjs';

test('managed app relay preserves scope, methods, content type, and upload limits', async () => {
  const oldFetch = globalThis.fetch;
  const oldOrigin = process.env.VIBEDASH_AGENT_UPSTREAM;
  process.env.VIBEDASH_AGENT_UPSTREAM = 'https://registry.example.com';
  const seen = [];
  globalThis.fetch = async (url, options) => {
    seen.push({url: String(url), ...options});
    return String(url).endsWith('/source')
      ? new Response('<body>private app source</body>', {headers: {'Content-Type': 'text/plain'}})
      : Response.json({ok: true});
  };
  const id = 'a'.repeat(32);
  const request = (operation, method='GET', body, identifier=id) => relay.fetch(new Request(
    `https://relay.example.com/?operation=${operation}&id=${identifier}`, {
      method, headers: {Authorization: `Bearer ${'x'.repeat(43)}`, 'Content-Type': 'application/json'}, body,
    }));
  try {
    for (const [operation, method, target] of [
      ['household','GET','/v1/agent/household'], ['household','POST','/v1/agent/household'], ['launcher','GET','/v1/agent/launcher'], ['launcher','POST','/v1/agent/launcher'], ['capabilities','GET','/v1/agent/capabilities'], ['apps','POST','/v1/agent/apps'],
      ['app','DELETE',`/v1/agent/apps/${id}`], ['app-assign','POST',`/v1/agent/apps/${id}/assign`],
      ['app-archive','POST',`/v1/agent/apps/${id}/archive`], ['app-verify','POST',`/v1/agent/apps/${id}/verify`],
    ]) {
      const response = await request(operation, method, method==='POST'?'{}':undefined);
      assert.equal(response.status, 200);
      assert.equal(seen.at(-1).url, `https://registry.example.com${target}`);
      assert.equal(seen.at(-1).headers.Authorization, `Bearer ${'x'.repeat(43)}`);
      assert.equal(seen.at(-1).redirect, 'error');
    }
    const source = await request('app-source');
    assert.match(source.headers.get('content-type'), /^text\/plain/);
    assert.match(source.headers.get('content-security-policy'), /sandbox/);
    assert.equal(await source.text(), '<body>private app source</body>');
    const calls = seen.length;
    assert.equal((await request('apps','POST','x'.repeat(2*1024*1024+1))).status, 413);
    assert.equal((await request('app','GET',undefined,'../device')).status, 404);
    assert.equal((await request('app-assign','DELETE')).status, 404);
    assert.equal(seen.length, calls);
    const unauthorized = await relay.fetch(new Request('https://relay.example.com/?operation=apps'));
    assert.equal(unauthorized.status, 401);
  } finally {
    globalThis.fetch = oldFetch;
    if (oldOrigin === undefined) delete process.env.VIBEDASH_AGENT_UPSTREAM;
    else process.env.VIBEDASH_AGENT_UPSTREAM = oldOrigin;
  }
});

test('guessed tablet writes point to the supported rename action', async () => {
  for (const method of ['PATCH', 'POST']) {
    const response = await relay.fetch(new Request('https://relay.example.com/?operation=device', {method}));
    assert.equal(response.status, 405);
    assert.equal(response.headers.get('allow'), 'GET');
    assert.match((await response.json()).error, /POST \/v1\/agent\/household with action rename/);
  }
});
