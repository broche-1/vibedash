for (const tablet of document.querySelectorAll('[data-tablet]')) {
    const change = tablet.querySelector('[data-change]');
    if (!change) continue;
    const full = tablet.querySelector('[data-full-request]');
    const feedback = tablet.querySelector('[data-change-feedback]');
    function message() {
        const request = change.value.trim();
        full.value = `For my Wonderframed tablet “${tablet.dataset.tablet}”: ${request}\nRead https://vibedash-phi.vercel.app/agent-guide before making changes. Use your existing device-scoped connection and confirm the tablet identity. Handle supported setup and configuration through the agent API; the portal is a fallback. Discover installed runtime capabilities. Show a preview and obtain approval before assigning new content. Keep existing experiences and protection settings unless I authorize changes. If I ask to protect a dashboard, ask for my chosen six-digit tablet PIN only if none is configured, never echo it, and use Wonderframed’s native tablet keypad for unlocking. Do not put a PIN gate in dashboard HTML. Never deploy an assistant share or preview wrapper. If you are not connected to this tablet, explain that connection is needed rather than claiming the change was made.`;
        return full.value;
    }
    change.addEventListener('input',message);
    tablet.querySelectorAll('[data-suggestion]').forEach(button => button.addEventListener('click',() => {
        change.value = button.dataset.suggestion;
        message(); change.focus();
    }));
    tablet.querySelector('[data-copy-change]').addEventListener('click',async () => {
        if (!change.value.trim()) {
            feedback.textContent = 'Describe a change or choose an example first.';
            change.focus(); return;
        }
        const text = message();
        try {
            await navigator.clipboard.writeText(text);
            feedback.textContent = 'Copied. Paste this request into your assistant’s chat. Nothing has been sent yet.';
        } catch {
            full.closest('details').open = true; full.focus(); full.select();
            feedback.textContent = 'Copy the selected request and paste it into your assistant’s chat.';
        }
    });
    message();
}
