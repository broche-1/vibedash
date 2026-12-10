const invitation = new URLSearchParams(location.hash.slice(1)).get('invite');
const field = document.querySelector('[data-invite]');
if (field && invitation && /^[A-Za-z0-9_-]{43}$/.test(invitation)) {
    field.value=invitation;
    document.querySelector('[data-join]').disabled=false;
    document.querySelector('[data-invite-help]').textContent='Only continue if you trust the household member who sent this invitation and want full shared access.';
}
const copy=document.querySelector('[data-copy-invite]');
if (copy) copy.addEventListener('click',async()=>{
    const link=document.querySelector('[data-invite-link]');
    const feedback=document.querySelector('[data-invite-feedback]');
    try {await navigator.clipboard.writeText(link.value);feedback.textContent='Copied. Send it privately to the household member you’re adding. Nothing has been sent automatically.';}
    catch {link.focus();link.select();feedback.textContent='Copy the selected invitation link and share it privately.';}
});
