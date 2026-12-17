const flow=document.querySelector('[data-setup-device]');
let setupTimer, setupChecking=false;
async function checkSetup(){
    if(document.hidden||setupChecking)return;
    setupChecking=true;
    try{
        const response=await fetch('/portal/setup/status?'+new URLSearchParams({device:flow.dataset.setupDevice}),{headers:{Accept:'application/json'}});
        if(!response.ok)throw Error();
        const result=await response.json();
        for(const message of document.querySelectorAll('[data-setup-status]'))message.textContent=result.status_message;
        const show=document.querySelector('[data-show-starter]');if(show)show.disabled=!result.can_show;
        const next=document.querySelector('[data-after-first]');
        if(next){const ready=result.state==='on_screen';next.hidden=!ready;document.querySelector('[data-setup-check]').textContent=ready?'✓':'◌';if(ready){clearInterval(setupTimer);next.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'nearest'});}}
    }catch{for(const message of document.querySelectorAll('[data-setup-status]'))message.textContent='Couldn’t check the tablet just now. We’ll retry when this phone reconnects.';}
    finally{setupChecking=false;}
}
function watchSetup(){clearInterval(setupTimer);if(!document.hidden&&flow&&(document.querySelector('[data-setup-status]'))){checkSetup();setupTimer=setInterval(checkSetup,3000);}}
document.addEventListener('visibilitychange',watchSetup);window.addEventListener('pagehide',()=>clearInterval(setupTimer));window.addEventListener('pageshow',watchSetup);watchSetup();
