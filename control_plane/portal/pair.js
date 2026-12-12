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
if (code && /^[0-9A-F]{8}$/.test(code)) {
    for (const input of document.querySelectorAll('input[name="code"]')) input.value = code;
    const pairing = document.querySelector("#pairing");
    if (pairing) {
        pairing.hidden = false;
        document.querySelector("#tablets").hidden = true;
        const field = document.querySelector("#pairing-code-field");
        const ready = document.querySelector("#pairing-code-ready");
        if (field && ready) { field.hidden = true; ready.hidden = false; }
        history.replaceState(null, "", window.location.pathname);
    }
}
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
