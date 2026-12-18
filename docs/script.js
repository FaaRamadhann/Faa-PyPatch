/* Faa PyPatch docs: mobile drawer + active section highlight. */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn, { once: true });
    } else {
      fn();
    }
  }

  ready(function () {
    var body = document.body;
    var toggle = document.getElementById("menu-toggle");
    var sidebar = document.getElementById("sidebar");
    var backdrop = document.getElementById("sidebar-backdrop");
    var tocLinks = Array.prototype.slice.call(
      document.querySelectorAll(".toc-link")
    );
    var sections = tocLinks
      .map(function (link) {
        var id = link.getAttribute("href").slice(1);
        return document.getElementById(id);
      })
      .filter(Boolean);

    function setDrawer(open) {
      body.classList.toggle("sidebar-open", open);
      if (toggle) {
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      }
      if (sidebar) {
        sidebar.setAttribute("aria-hidden", open ? "false" : "true");
      }
      if (backdrop) {
        backdrop.setAttribute("aria-hidden", open ? "false" : "true");
      }
    }

    if (toggle) {
      toggle.addEventListener("click", function () {
        setDrawer(!body.classList.contains("sidebar-open"));
      });
    }
    if (backdrop) {
      backdrop.addEventListener("click", function () {
        setDrawer(false);
      });
    }
    if (sidebar) {
      sidebar.addEventListener("click", function (event) {
        if (event.target && event.target.closest && event.target.closest("a")) {
          setDrawer(false);
        }
      });
      sidebar.setAttribute("aria-hidden", "true");
    }
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        setDrawer(false);
      }
    });

    function updateActive() {
      if (!tocLinks.length) {
        return;
      }
      var offset = 110;
      var current = tocLinks[0];
      var atBottom =
        window.innerHeight + window.scrollY >=
        document.documentElement.scrollHeight - 4;
      if (atBottom) {
        current = tocLinks[tocLinks.length - 1];
      } else {
        sections.forEach(function (section, index) {
          if (section.getBoundingClientRect().top <= offset) {
            current = tocLinks[index];
          }
        });
      }
      tocLinks.forEach(function (link) {
        var isActive = link === current;
        link.classList.toggle("is-active", isActive);
        if (isActive) {
          link.setAttribute("aria-current", "location");
        } else {
          link.removeAttribute("aria-current");
        }
      });
    }

    var ticking = false;
    function onScroll() {
      if (ticking) {
        return;
      }
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        updateActive();
      });
    }

    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    window.addEventListener("hashchange", updateActive);
    updateActive();
  });
})();
