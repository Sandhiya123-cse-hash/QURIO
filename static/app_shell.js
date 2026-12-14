"use strict";

(() => {
    const toggle = document.getElementById("menuToggle");
    const sidebar = document.getElementById("appSidebar");
    if (!toggle || !sidebar) return;
    toggle.addEventListener("click", () => {
        const open = sidebar.classList.toggle("sidebar-open");
        toggle.setAttribute("aria-expanded", String(open));
    });
    document.addEventListener("click", event => {
        if (window.innerWidth <= 760 &&
            sidebar.classList.contains("sidebar-open") &&
            !sidebar.contains(event.target) &&
            !toggle.contains(event.target)) {
            sidebar.classList.remove("sidebar-open");
            toggle.setAttribute("aria-expanded", "false");
        }
    });
})();
