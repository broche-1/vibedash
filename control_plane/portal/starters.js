for (const button of document.querySelectorAll("[data-copy]")) {
    button.hidden = false;
    button.addEventListener("click", async () => {
        const starter = button.closest("details");
        const request = starter.querySelector("textarea");
        const feedback = starter.querySelector("[data-feedback]");
        try {
            await navigator.clipboard.writeText(request.value);
            feedback.textContent = "Copied. Paste the request into your assistant’s chat.";
        } catch {
            request.focus();
            request.select();
            feedback.textContent = "Copy the selected request and paste it into your assistant’s chat.";
        }
    });
}
