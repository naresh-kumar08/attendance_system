(function () {
  // Theme initialization & toggle
  const savedTheme = localStorage.getItem("pf_theme") || "light";
  document.documentElement.setAttribute("data-theme", savedTheme);

  function updateThemeIcons(theme) {
    document.querySelectorAll("[data-theme-icon]").forEach((el) => {
      el.className = theme === "dark" ? "fa-solid fa-sun" : "fa-solid fa-moon";
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    updateThemeIcons(savedTheme);

    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const current = document.documentElement.getAttribute("data-theme") || "light";
        const next = current === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        localStorage.setItem("pf_theme", next);
        updateThemeIcons(next);
        window.dispatchEvent(new CustomEvent("pf:theme-changed", { detail: { theme: next } }));
      });
    });

    // Mobile sidebar toggle
    const sidebar = document.getElementById("appSidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    const toggleBtn = document.getElementById("sidebarToggleBtn");
    if (toggleBtn && sidebar && backdrop) {
      const closeSidebar = () => {
        sidebar.classList.remove("open");
        backdrop.classList.remove("open");
      };
      toggleBtn.addEventListener("click", () => {
        sidebar.classList.toggle("open");
        backdrop.classList.toggle("open");
      });
      backdrop.addEventListener("click", closeSidebar);
    }

    // Live clock widgets
    function tickClocks() {
      const now = new Date();
      document.querySelectorAll("[data-live-clock]").forEach((el) => {
        el.textContent = now.toLocaleTimeString("en-IN", {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: true,
        });
      });
      document.querySelectorAll("[data-live-date]").forEach((el) => {
        el.textContent = now.toLocaleDateString("en-IN", {
          weekday: "long",
          year: "numeric",
          month: "short",
          day: "numeric",
        });
      });
    }
    tickClocks();
    setInterval(tickClocks, 1000);

    // Initialize Django toast messages
    document.querySelectorAll(".toast[data-auto-show='true']").forEach((tEl) => {
      const toast = new bootstrap.Toast(tEl, { delay: 4500 });
      toast.show();
    });
  });

  window.PF = {
    getCsrfToken() {
      const meta = document.querySelector('meta[name="csrf-token"]');
      if (meta && meta.content) return meta.content;
      const match = document.cookie.match(/csrftoken=([^;]+)/);
      return match ? decodeURIComponent(match[1]) : "";
    },
    showToast(message, variant = "primary") {
      const container = document.getElementById("pfToastContainer");
      if (!container) return;
      const iconMap = {
        success: "fa-circle-check text-success",
        danger: "fa-circle-exclamation text-danger",
        warning: "fa-triangle-exclamation text-warning",
        primary: "fa-circle-info text-primary",
      };
      const iconCls = iconMap[variant] || iconMap.primary;
      const el = document.createElement("div");
      el.className = "toast align-items-center border-0 shadow-lg";
      el.setAttribute("role", "alert");
      el.innerHTML = `
        <div class="d-flex">
          <div class="toast-body d-flex align-items-center gap-2">
            <i class="fa-solid ${iconCls}"></i>
            <span></span>
          </div>
          <button type="button" class="btn-close me-2 m-auto" data-bs-dismiss="toast"></button>
        </div>
      `;
      el.querySelector("span").textContent = message;
      container.appendChild(el);
      const toast = new bootstrap.Toast(el, { delay: 4500 });
      toast.show();
      el.addEventListener("hidden.bs.toast", () => el.remove());
    },
  };
})();
