const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const {chromium} = require('playwright');

(async () => {
  const fixtureRun = spawnSync('python3', ['tests/hosted-apps/fixtures.py'], {encoding:'utf8'});
  assert.equal(fixtureRun.status, 0, fixtureRun.stderr);
  const fixtures = JSON.parse(fixtureRun.stdout);
  const browser = await chromium.launch({executablePath:process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true});
  try {
    const context = await browser.newContext();
    // Even with ambient API cookies, the wrapper must use credential-free fetch.
    await context.addCookies([{name:'provider_session',value:'do-not-send',domain:'api-v3.mbta.com',path:'/',secure:true,sameSite:'None'}]);
    let number=0, offline=false;
    const unexpected=[], apiRequests=[];
    await context.route('**/*', async route => {
      const request=route.request(), url=request.url();
      if(url==='https://registry.example.com/preview') return route.fulfill({status:200,contentType:'text/html',headers:{'Content-Security-Policy':"default-src 'none'; frame-src https://apps.example.com"},body:'<iframe src="https://apps.example.com/a/'+ 'a'.repeat(43) +'/"></iframe>'});
      if(url==='https://apps.example.com/a/'+ 'a'.repeat(43) +'/') return route.fulfill(fixtures.wrapper);
      if(url==='https://apps.example.com/a/'+ 'a'.repeat(43) +'/content') return route.fulfill(fixtures.content);
      if(url==='https://api-v3.mbta.com/predictions') {
        apiRequests.push(request);
        assert.equal(request.method(),'GET');
        assert.equal(request.headers().origin,'null');
        assert.equal(request.headers().cookie,undefined);
        assert.equal(request.headers().authorization,undefined);
        if(offline) return route.abort('internetdisconnected');
        return route.fulfill({status:200,contentType:'application/json',headers:{'Access-Control-Allow-Origin':'*'},body:JSON.stringify({number:++number})});
      }
      if(url==='https://api-v3.mbta.com/large') return route.fulfill({status:200,body:'x'.repeat(1048577),headers:{'Access-Control-Allow-Origin':'*'}});
      if(url==='https://api-v3.mbta.com/slow'){await new Promise(resolve=>setTimeout(resolve,150));return route.fulfill({status:200,body:'ok',headers:{'Access-Control-Allow-Origin':'*'}});}
      if(url==='https://api-v3.mbta.com/redirect') return route.fulfill({status:302,headers:{Location:'https://registry.example.com/portal','Access-Control-Allow-Origin':'*'}});
      if(process.env.LIVE_PUBLIC_API_TEST==='1'&&url.startsWith('https://api-v3.mbta.com/predictions?')) return route.continue();
      unexpected.push(url); return route.abort();
    });
    const page=await context.newPage();
    await page.goto('https://registry.example.com/preview');
    const findApp=()=>page.frames().find(frame=>frame.url().endsWith('/content'));
    await page.waitForFunction(()=>document.querySelector('iframe'));
    await page.frameLocator('iframe').frameLocator('iframe').locator('#status').waitFor();
    const app=findApp(); assert.ok(app);
    await app.waitForFunction(()=>window.probes?.done===true);
    assert.deepEqual(await app.evaluate(()=>window.probes),{storage:true,cookies:true,parent:true,constructors:true,beacon:true,portal:true,post:true,headers:true,userInfo:true,redirect:true,tampering:true,done:true});
    const wrapper=page.frames().find(frame=>frame.url()==='https://apps.example.com/a/'+'a'.repeat(43)+'/');
    await wrapper.waitForFunction(()=>JSON.parse(window.wonderframedProbe()).inner_rendered&&JSON.parse(window.wonderframedProbe()).api_fetches.length===1);
    const before=await wrapper.evaluate(()=>JSON.parse(window.wonderframedProbe()));
    assert.equal(before.api_fetches[0].origin,'https://api-v3.mbta.com');
    assert.deepEqual(Object.keys(before).sort(),['api_fetches','inner_rendered','version']);
    await app.evaluate(()=>{
      parent.postMessage({version:1,inner_rendered:false,api_fetches:[{origin:'https://evil.example.com',at:Date.now()}]},'*');
      const fake=new MessageChannel();
      window.dispatchEvent(new MessageEvent('message',{origin:'https://apps.example.com',source:parent,ports:[fake.port2]}));
      fake.port1.postMessage({version:1,inner_rendered:false,api_fetches:[]});
    });
    assert.deepEqual(await wrapper.evaluate(()=>JSON.parse(window.wonderframedProbe())),before);
    assert.equal(await app.locator('#value').textContent(),'Departure 1');
    await app.locator('#refresh').click();
    await app.waitForFunction(()=>document.getElementById('value').textContent==='Departure 2');
    offline=true;
    await app.locator('#refresh').click();
    await app.waitForFunction(()=>document.getElementById('status').textContent.startsWith('Stale'));
    assert.equal(await app.locator('#value').textContent(),'Departure 2');
    assert.equal(apiRequests.length,3);
    assert.deepEqual(unexpected,[]);
    const bounds=await app.evaluate(async()=>{let oversize=false;try{await fetch('https://api-v3.mbta.com/large');}catch(e){oversize=true;}const pending=Array.from({length:4},()=>fetch('https://api-v3.mbta.com/slow'));let concurrency=false;try{await fetch('https://api-v3.mbta.com/slow');}catch(e){concurrency=true;}await Promise.all(pending);return {oversize,concurrency};});
    assert.deepEqual(bounds,{oversize:true,concurrency:true});
    offline=false;
    const latest=await wrapper.evaluate(()=>JSON.parse(window.wonderframedProbe()).api_fetches[0].at);
    await app.evaluate(async()=>{
      const original=Array.from;
      window.restoreProbeTest=()=>{Array.from=original;};
      Array.from=()=>[{origin:'https://api-v3.mbta.com',at:Date.now()+240000}];
      await fetch('https://api-v3.mbta.com/predictions');
    });
    await wrapper.waitForFunction(last=>JSON.parse(window.wonderframedProbe()).api_fetches[0].at>last,latest);
    const measured=await wrapper.evaluate(()=>JSON.parse(window.wonderframedProbe()).api_fetches[0].at);
    assert.ok(measured<=Date.now()+1000,'App prototype changes must not forge a future API success');
    await app.evaluate(()=>window.restoreProbeTest());
    // Top-level tablet launch uses the same isolation without a portal ancestor.
    offline=false;
    await page.goto('https://apps.example.com/a/'+ 'a'.repeat(43) +'/');
    await page.frameLocator('iframe').locator('#value').waitFor();
    await findApp().waitForFunction(()=>document.getElementById('status').textContent==='Live');
    assert.deepEqual(unexpected,[]);
    if(process.env.LIVE_PUBLIC_API_TEST==='1'){
      const result=await findApp().evaluate(async()=>{const response=await fetch('https://api-v3.mbta.com/predictions?filter[route]=Orange&page[limit]=1');const data=await response.json();return {status:response.status,count:data.data.length};});
      assert.equal(result.status,200); assert.ok(result.count>=0);
    console.log('PASS: real MBTA predictions fetched from an opaque app origin without credentials.');
    }
      const oauthPage=await context.newPage();
    await oauthPage.route('https://registry.example/oauth/authorize**', route=>route.fulfill(route.request().method()==='POST'?fixtures.approval:fixtures.consent));
    await oauthPage.route('https://connector.example/callback**',route=>route.fulfill({status:200,contentType:'text/html',body:'<h1>Assistant received approval</h1>'}));
    await oauthPage.goto('https://registry.example/oauth/authorize?fixture=1');
    await oauthPage.getByRole('button',{name:'Allow tablet access'}).click();
    await oauthPage.getByRole('heading',{name:'Assistant received approval'}).waitFor();
    assert.ok(oauthPage.url().startsWith('https://connector.example/callback?'));
    console.log('PASS: OAuth approval navigates through HTTP 303 to the registered cross-origin callback under the real CSP.');

    console.log('PASS: owner preview and standalone launch; live refresh; stale-data retention; opaque storage/cookies; parent isolation; credential omission; POST/header/redirect/host/tampering/beacon/resource blocking; bounded response size and concurrency; private render/API probe and forged-message rejection.');
    await require('../starter-setup/browser.cjs')(browser);
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1);});
