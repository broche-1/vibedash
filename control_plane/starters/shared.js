const CONFIG=__CONFIG__;
function load(fallback){try{const raw=localStorage.getItem('wonderframed-starter-v1');if(raw&&raw.length<16000){const value=JSON.parse(raw);if(value&&typeof value==='object'&&!Array.isArray(value))return {...fallback,...value};}}catch{}return {...fallback};}
function persist(value){const feedback=document.querySelector('[data-save]');try{const raw=JSON.stringify(value);if(raw.length>16000)throw Error();localStorage.setItem('wonderframed-starter-v1',raw);if(feedback)feedback.textContent='Saved on this tablet';}catch{if(feedback)feedback.textContent='Changes aren’t saved here. Your tablet can save progress after download.';}}
function clock(){const date=new Date();const options=CONFIG.timezone?{timeZone:CONFIG.timezone}:{};const time=document.querySelector('[data-clock]');const day=document.querySelector('[data-date]');if(time)time.textContent=date.toLocaleTimeString([], {...options,hour:'numeric',minute:'2-digit'});if(day)day.textContent=date.toLocaleDateString([], {...options,weekday:'long',month:'long',day:'numeric'});}
let clockTimer;
function runClock(){clearInterval(clockTimer);if(!document.hidden){clock();clockTimer=setInterval(clock,30000);}}
document.addEventListener('visibilitychange',runClock);runClock();
