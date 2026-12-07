const code = new URLSearchParams(window.location.hash.slice(1)).get("code");
if (code && /^[0-9A-F]{8}$/.test(code)) {
    document.querySelector("#code").value = code;
    history.replaceState(null, "", window.location.pathname);
}
for (const timestamp of document.querySelectorAll("time[datetime]")) {
    timestamp.textContent = new Date(timestamp.dateTime).toLocaleString();
}
