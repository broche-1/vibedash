function applyPairingContext() {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const invitation = params.get("invite");
    if (invitation && /^[A-Za-z0-9_-]{43}$/.test(invitation)) {
        for (const form of document.querySelectorAll('form[action="/portal/login"], form[action="/portal/signup"], form[action="/portal/password-login"]')) {
            let field = form.querySelector('[name="invite"]');
            if (!field) { field = document.createElement('input'); field.type = 'hidden'; field.name = 'invite'; form.append(field); }
            field.value = invitation;
        }
    }
    const code = params.get("code");
    if (code && /^(?:[0-9A-Fa-f]{8}|[A-Za-z0-9_-]{43})$/.test(code)) {
        for (const input of document.querySelectorAll('input[name="code"]')) input.value = code;
        // A fresh QR replaces any invitation/OAuth return left in a restored sign-in form.
        for (const input of document.querySelectorAll('input[name="invite"], input[name="oauth_return"]')) input.value = '';
        if (code.length === 43) {
            // Fragments never enter request URLs or server access logs.
            fetch('/v1/onboarding/scan', {method: 'POST', body: new URLSearchParams({code})})
                .then(async response => {
                    if (!response.ok) {
                        const result = await response.json();
                        const notice = document.querySelector('#pairing-code-ready');
                        if (notice && new URLSearchParams(location.hash.slice(1)).get('code') === code) {
                            notice.classList.add('scan-error');
                            notice.querySelector('.scan-icon').textContent = '!';
                            notice.querySelector('[data-scan-title]').textContent = 'Scan the current QR again';
                            notice.querySelector('[data-scan-detail]').textContent = result.error;
                        }
                    }
                }).catch(() => {});
        }
        const pairing = document.querySelector("#pairing");
        if (pairing) {
            pairing.hidden = false;
            document.querySelector("#tablets").hidden = true;
            const field = document.querySelector("#pairing-code-field");
            const ready = document.querySelector("#pairing-code-ready");
            if (field && ready) {
                field.hidden = true; ready.hidden = false;
                ready.classList.remove('scan-error');
                ready.querySelector('.scan-icon').textContent = '✓';
                ready.querySelector('[data-scan-title]').textContent = 'Code received';
                ready.querySelector('[data-scan-detail]').textContent = 'Your tablet is ready to pair.';
                const intro = document.querySelector('#pairing-intro');
                if (intro) intro.textContent = 'Just two quick steps to make it yours.';
            }
        }
    }
}
applyPairingContext();
window.addEventListener("hashchange", applyPairingContext);
window.addEventListener("pageshow", applyPairingContext);
for (const timestamp of document.querySelectorAll("time[datetime]")) {
    timestamp.textContent = new Date(timestamp.dateTime).toLocaleString();
}
const setup = document.querySelector("#setup-message");
const feedback = document.querySelector("#share-feedback");
const copy = document.querySelector("#copy-setup");
if (copy) {
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(setup.value);
            feedback.textContent = "Copied. Paste the setup message into your assistant’s chat.";
        } catch {
            setup.closest("details").open = true;
            setup.focus();
            setup.select();
            feedback.textContent = "Copy the selected message and send it to your assistant.";
        }
    });
}

const claimForm = document.querySelector('form[action="/portal/claim"]');
if (claimForm) {
    const zone = claimForm.querySelector('[name="timezone"]');
    zone.value = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    const name = claimForm.querySelector('[name="device"]');
    const next = claimForm.querySelector('[data-pair-next]');
    const editor = claimForm.querySelector('[data-name-editor]');
    next.hidden = !name.value;
    editor.open = false;
    function showPairStep(custom = false) {
        next.hidden = false;
        claimForm.querySelector('[data-pair-step]').textContent = 'Step 2 of 2 · Pair your tablet';
        claimForm.querySelector('[data-chosen-name]').textContent = name.value || 'your tablet';
        editor.open = custom;
        const button = next.querySelector('button[type="submit"]');
        button.classList.add('is-next');
        next.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center'});
        (custom ? name : button).focus({preventScroll: true});
    }
    name.addEventListener('invalid', () => { editor.open = true; name.focus(); });
    name.addEventListener('input', () => { claimForm.querySelector('[data-chosen-name]').textContent = name.value || 'your tablet'; });
    for (const room of claimForm.querySelectorAll('[data-room]')) {
        room.addEventListener('click', () => {
            name.value = room.dataset.room;
            for (const button of claimForm.querySelectorAll('[data-room]')) button.setAttribute('aria-pressed', String(button === room));
            showPairStep();
        });
    }
    claimForm.querySelector('[data-custom-room]').addEventListener('click', () => {
        name.value = ''; showPairStep(true);
        for (const button of claimForm.querySelectorAll('[data-room]')) button.setAttribute('aria-pressed', 'false');
    });
    const locationStatus = claimForm.querySelector('[data-location-status]');
    claimForm.querySelector('[data-location]').addEventListener('click', () => {
        if (!navigator.geolocation) { locationStatus.textContent = 'Location unavailable. You can continue without it.'; return; }
        locationStatus.textContent = 'Waiting for your phone’s location permission…';
        navigator.geolocation.getCurrentPosition(position => {
            claimForm.querySelector('[name="latitude"]').value = position.coords.latitude.toFixed(1);
            claimForm.querySelector('[name="longitude"]').value = position.coords.longitude.toFixed(1);
            locationStatus.textContent = 'Approximate location added. You can remove it below.';
        }, () => { locationStatus.textContent = 'Location wasn’t shared. You can continue without it.'; }, {enableHighAccuracy:false, timeout:10000, maximumAge:300000});
    });
    claimForm.querySelector('[data-clear-location]').addEventListener('click', () => {
        for (const field of claimForm.querySelectorAll('[name="latitude"], [name="longitude"]')) field.value = '';
        locationStatus.textContent = 'Location removed. You can continue without it.';
    });
}
