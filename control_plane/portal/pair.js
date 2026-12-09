const invitation = new URLSearchParams(window.location.hash.slice(1)).get("invite");
if (invitation && /^[A-Za-z0-9_-]{43}$/.test(invitation)) {
    const login = document.querySelector('form[action="/portal/login"]');
    if (login) {
        const field = document.createElement('input');
        field.type = 'hidden'; field.name = 'invite'; field.value = invitation;
        login.append(field);
    }
}
const code = new URLSearchParams(window.location.hash.slice(1)).get("code");
if (code && /^[0-9A-F]{8}$/.test(code)) {
    const input = document.querySelector("#code");
    if (input) {
        input.value = code;
        document.querySelector("#pairing").hidden = false;
        document.querySelector("#tablets").hidden = true;
        const field = document.querySelector("#pairing-code-field");
        const ready = document.querySelector("#pairing-code-ready");
        if (field && ready) {
            field.hidden = true;
            ready.hidden = false;
        }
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
const share = document.querySelector("#share-setup");
if (share && navigator.share) {
    share.hidden = false;
    share.addEventListener("click", async () => {
        try {
            await navigator.share({text: setup.value});
        } catch (error) {
            if (error.name !== "AbortError") feedback.textContent = "You can copy and send the setup message instead.";
        }
    });
}
