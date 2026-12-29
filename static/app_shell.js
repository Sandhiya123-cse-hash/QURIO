"use strict";

(() => {
    const toggle = document.getElementById("menuToggle");
    const sidebar = document.getElementById("appSidebar");
    if (!toggle || !sidebar) return;

    const backdrop = document.getElementById("sidebarBackdrop");
    const compactNavigation = window.matchMedia("(max-width: 1024px)");

    function setSidebarOpen(open, restoreFocus = false) {
        const isOpen = open && compactNavigation.matches;
        sidebar.classList.toggle("sidebar-open", isOpen);
        toggle.setAttribute("aria-expanded", String(isOpen));
        toggle.setAttribute(
            "aria-label",
            isOpen ? "Close navigation" : "Open navigation"
        );
        sidebar.setAttribute(
            "aria-hidden",
            String(compactNavigation.matches && !isOpen)
        );
        document.body.classList.toggle("sidebar-visible", isOpen);
        if (backdrop) backdrop.hidden = !isOpen;

        if (isOpen && document.activeElement === toggle) {
            const firstLink = sidebar.querySelector(".side-link");
            if (firstLink) firstLink.focus();
        }

        if (restoreFocus) toggle.focus();
    }

    toggle.addEventListener("click", () => {
        setSidebarOpen(!sidebar.classList.contains("sidebar-open"));
    });

    if (backdrop) {
        backdrop.addEventListener("click", () => setSidebarOpen(false, true));
    }

    document.addEventListener("click", event => {
        if (compactNavigation.matches &&
            sidebar.classList.contains("sidebar-open") &&
            !sidebar.contains(event.target) &&
            !toggle.contains(event.target) &&
            (!backdrop || !backdrop.contains(event.target))) {
            setSidebarOpen(false);
        }
    });

    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && sidebar.classList.contains("sidebar-open")) {
            setSidebarOpen(false, true);
        }
    });

    const closeOnResize = () => setSidebarOpen(false);
    if (compactNavigation.addEventListener) {
        compactNavigation.addEventListener("change", closeOnResize);
    } else {
        compactNavigation.addListener(closeOnResize);
    }
    setSidebarOpen(false);
})();
