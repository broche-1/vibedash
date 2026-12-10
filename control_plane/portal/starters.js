const briefOrigin = "https://vibedash-phi.vercel.app/starter-briefs/";
const starters = {family: "Family Dashboard", fitness: "Fitness Dashboard", portrait: "Living Portrait", arcade: "Family Arcade", loon: "Loon Mountain Trail Report"};

function starterMessage(button) {
    const idea = button.dataset.idea;
    const tablet = button.closest("[data-tablet]").dataset.tablet;
    return `Help me set up the ${starters[idea]} for my Wonderframed tablet “${tablet}”. Read this starter brief for the design and publishing steps: ${briefOrigin}${idea}.md
 For self-contained interactive apps, prefer Wonderframed managed app publishing: discover capabilities, upload a candidate, show the private preview, then assign the approved version. No separate hosting login is needed. Use standalone HTTPS hosting for apps needing network access. Never deploy an assistant share or preview wrapper. Follow the guide’s runtime compatibility checks, verify the target Android WebView, and test the real task inside Wonderframed; active status alone is not proof it works.`;
}

for (const button of document.querySelectorAll("[data-copy]")) {
    button.addEventListener("click", async () => {
        const request = starterMessage(button);
        try {
            await navigator.clipboard.writeText(request);
            button.closest(".starter").querySelector("[data-feedback]").textContent =
                "Copied. Paste the short request into your assistant’s chat.";
        } catch {
            const dialog = button.closest(".ideas").querySelector("[data-copy-fallback]");
            const field = dialog.querySelector("textarea");
            field.value = request;
            dialog.showModal();
            field.focus();
            field.select();
        }
    });
}

for (const button of document.querySelectorAll("[data-share]")) {
    if (!navigator.share) continue;
    button.hidden = false;
    button.addEventListener("click", async () => {
        try {
            await navigator.share({text: starterMessage(button)});
        } catch (error) {
            if (error.name !== "AbortError") {
                button.closest(".starter").querySelector("[data-feedback]").textContent =
                    "Sharing is unavailable. Use Copy request instead.";
            }
        }
    });
}
