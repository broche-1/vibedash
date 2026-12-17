const assert=require('node:assert/strict');
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
module.exports=async function checkStarters(browser){
  const generated=spawnSync('python3',['tests/starter-setup/fixtures.py'],{encoding:'utf8'});
  assert.equal(generated.status,0,generated.stderr);
  const data=JSON.parse(generated.stdout), unexpected=[], errors=[];
  const context=await browser.newContext({viewport:{width:1280,height:800},locale:'en-US'});
  await context.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    if(url.origin!=='https://registry.example'){unexpected.push(request.url());return route.abort();}
    const page=body=>route.fulfill({status:200,contentType:'text/html',headers:{'Content-Security-Policy':data.policy},body});
    if(url.pathname==='/icons/favicon.ico')return route.fulfill({status:200,contentType:'image/x-icon',body:fs.readFileSync('public/icons/favicon.ico')});
    if(url.pathname==='/portal/setup'&&request.method()==='GET')return page(data.gallery);
    if(url.pathname==='/portal/setup/preview'&&request.method()==='POST')return page(data.previews[new URLSearchParams(request.postData()).get('starter')]);
    if(url.pathname==='/portal/setup/status')return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data.status)});
    if(data.content[url.pathname+url.search])return route.fulfill(data.content[url.pathname+url.search]);
    if(['/portal/setup.js','/portal/home.css'].includes(url.pathname))return route.fulfill({status:200,contentType:url.pathname.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync('control_plane'+url.pathname,'utf8')});
    unexpected.push(request.url());return route.abort();
  });
  try{
    const page=await context.newPage();page.on('pageerror',error=>errors.push(error.message));
    await page.goto('https://registry.example/portal/setup?device=living');
    await page.getByRole('button',{name:'Try Dinosaur Breakfast',exact:true}).click();
    let app=page.frameLocator('iframe[title="Starter preview"]');
    await app.getByRole('button',{name:'Start breakfast',exact:true}).click();
    for(const [i,shape] of ['Circle','Triangle','Square'].entries()){
      await app.getByRole('button',{name:shape,exact:true}).click();
      if(i<2)await app.getByRole('button',{name:'Next shape',exact:true}).click();
    }
    await app.getByText('Breakfast complete',{exact:true}).waitFor();
    await app.getByText('Changes aren’t saved here. Your tablet can save progress after download.',{exact:true}).waitFor();
    await page.getByRole('link',{name:'Choose a different starter'}).click();
    await page.getByRole('button',{name:'Try Counting Garden',exact:true}).click();
    app=page.frameLocator('iframe[title="Starter preview"]');
    for(const count of [3,5,4,7,6]){
      await app.getByRole('button',{name:String(count),exact:true}).click();
      await app.getByRole('button',{name:'Next garden',exact:true}).click();
    }
    await app.getByRole('heading',{name:'Look how much you counted!',exact:true}).waitFor();
    await page.getByRole('link',{name:'Choose a different starter'}).click();
    await page.getByRole('button',{name:'Try Calm Art',exact:true}).click();
    app=page.frameLocator('iframe[title="Starter preview"]');
    const before=await app.locator('#sky-top').getAttribute('stop-color');
    await app.getByRole('button',{name:'Blue hour',exact:true}).click();
    assert.equal(await app.getByRole('button',{name:'Blue hour',exact:true}).getAttribute('aria-pressed'),'true');
    assert.notEqual(await app.locator('#sky-top').getAttribute('stop-color'),before);
    await page.getByRole('link',{name:'Choose a different starter'}).click();
    await page.getByRole('button',{name:'Try Today Board',exact:true}).click();
    app=page.frameLocator('iframe[title="Starter preview"]');
    await app.getByRole('textbox',{name:'Today’s focus',exact:true}).fill('Read together');
    await app.getByRole('button',{name:'Take a real break',exact:true}).click();
    assert.equal(await app.locator('[data-task="0"]').getAttribute('aria-pressed'),'true');
    assert.equal(await app.getByRole('textbox',{name:'Today’s focus',exact:true}).inputValue(),'Read together');
    assert.equal(await page.getByRole('button',{name:'Show on Living room',exact:true}).isEnabled(),true);
    assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
    await page.setViewportSize({width:390,height:844});
    await page.getByRole('link',{name:'Choose a different starter'}).click();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
    console.log('PASS: all four real managed starter previews; complete game tasks; art and board interaction; preview save failure handled; ready-to-show button; mobile gallery; no network dependencies or script errors.');
  }finally{await context.close();}
};
