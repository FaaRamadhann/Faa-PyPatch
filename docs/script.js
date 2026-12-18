/* Faa PyPatch docs — language toggle, drawer, search, copy, scroll spy. */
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
    var docEl = document.documentElement;
    var body = document.body;
    var locale = (docEl.lang || "id").toLowerCase().indexOf("en") === 0 ? "en" : "id";
    var reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var labels =
      locale === "en"
        ? {
            copy: "Copy",
            copied: "Copied",
            copyAria: "Copy code block",
            copiedAria: "Copied",
            openMenu: "Open table of contents",
            closeMenu: "Close table of contents"
          }
        : {
            copy: "Salin",
            copied: "Tersalin",
            copyAria: "Salin blok kode",
            copiedAria: "Tersalin",
            openMenu: "Buka daftar isi",
            closeMenu: "Tutup daftar isi"
          };

    /* Language toggle: the thumb slides to the active locale. */
    var langSwitch = document.getElementById("lang-switch");
    if (langSwitch) {
      var activeLang = langSwitch.querySelector(".lang-link.is-active");
      if (activeLang) {
        langSwitch.setAttribute("data-active-lang", activeLang.getAttribute("lang") || locale);
      }
    }

    /* Mobile sidebar drawer */
    var toggle = document.getElementById("menu-toggle");
    var sidebar = document.getElementById("sidebar");
    var backdrop = document.getElementById("sidebar-backdrop");
    var sidebarClose = document.getElementById("sidebar-close");
    var mobileQuery =
      typeof window.matchMedia === "function"
        ? window.matchMedia("(max-width: 960px)")
        : { matches: false };
    var drawerOpen = false;
    var lastFocused = null;

    function setDrawer(open, restoreFocus) {
      var isMobile = Boolean(mobileQuery.matches);
      var shouldOpen = Boolean(open) && isMobile;
      drawerOpen = shouldOpen;
      body.classList.toggle("sidebar-open", shouldOpen);
      if (toggle) {
        toggle.setAttribute("aria-expanded", shouldOpen ? "true" : "false");
        toggle.setAttribute("aria-label", shouldOpen ? labels.closeMenu : labels.openMenu);
      }
      if (sidebar) {
        if (isMobile) {
          if (shouldOpen) {
            sidebar.removeAttribute("aria-hidden");
          } else {
            sidebar.setAttribute("aria-hidden", "true");
          }
        } else {
          sidebar.removeAttribute("aria-hidden");
        }
      }
      if (backdrop) {
        backdrop.setAttribute("aria-hidden", shouldOpen ? "false" : "true");
      }
      if (shouldOpen) {
        lastFocused = document.activeElement;
        if (sidebarClose) {
          sidebarClose.focus();
        }
      } else if (restoreFocus && lastFocused && lastFocused.focus) {
        lastFocused.focus();
        lastFocused = null;
      }
    }

    if (toggle) {
      toggle.addEventListener("click", function () {
        setDrawer(!drawerOpen, false);
      });
    }
    if (sidebarClose) {
      sidebarClose.addEventListener("click", function () {
        setDrawer(false, true);
      });
    }
    if (backdrop) {
      backdrop.addEventListener("click", function () {
        setDrawer(false, true);
      });
    }
    if (sidebar) {
      sidebar.addEventListener("click", function (event) {
        var target = event.target;
        if (target && target.closest && target.closest("a")) {
          setDrawer(false, false);
        }
      });
    }
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && drawerOpen) {
        setDrawer(false, true);
      }
      if (event.key === "Tab" && drawerOpen && sidebar) {
        var focusables = Array.prototype.slice.call(
          sidebar.querySelectorAll('a[href], button:not([disabled]), input:not([disabled])')
        ).filter(function (element) {
          return element.offsetParent !== null;
        });
        if (!focusables.length) {
          return;
        }
        var first = focusables[0];
        var last = focusables[focusables.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });

    function syncDrawerMode() {
      setDrawer(false, false);
    }
    if (mobileQuery.addEventListener) {
      mobileQuery.addEventListener("change", syncDrawerMode);
    } else if (mobileQuery.addListener) {
      mobileQuery.addListener(syncDrawerMode);
    }
    syncDrawerMode();

    /* Table of contents links, groups, filtering and scroll spy */
    var tocLinks = Array.prototype.slice.call(document.querySelectorAll(".toc-link"));
    var tocNav = document.getElementById("toc-nav");
    var searchInput = document.getElementById("toc-search-input");
    var tocEmpty = document.getElementById("toc-empty");
    var sections = tocLinks
      .map(function (link) {
        var id = (link.getAttribute("href") || "").slice(1);
        return document.getElementById(id);
      })
      .filter(Boolean);

    function applyFilter() {
      if (!tocNav || !searchInput) {
        return;
      }
      var query = searchInput.value.trim().toLowerCase();
      var nodes = Array.prototype.slice.call(tocNav.children);
      var groups = [];
      var current = null;
      nodes.forEach(function (node) {
        if (node.classList.contains("toc-group-label")) {
          current = { label: node, links: [] };
          groups.push(current);
        } else if (node.classList.contains("toc-link")) {
          if (!current) {
            current = { label: null, links: [] };
            groups.push(current);
          }
          current.links.push(node);
        }
      });
      var anyVisible = false;
      groups.forEach(function (group) {
        var matched = false;
        group.links.forEach(function (link) {
          var visible = !query || link.textContent.toLowerCase().indexOf(query) !== -1;
          link.classList.toggle("is-filtered-out", !visible);
          if (visible) {
            matched = true;
          }
        });
        if (group.label) {
          group.label.classList.toggle("is-filtered-out", !matched);
        }
        if (matched) {
          anyVisible = true;
        }
      });
      if (tocEmpty) {
        tocEmpty.hidden = anyVisible;
      }
    }

    if (searchInput) {
      searchInput.addEventListener("input", applyFilter);
      searchInput.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
          searchInput.value = "";
          applyFilter();
          searchInput.blur();
        }
      });
      document.addEventListener("keydown", function (event) {
        if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) {
          return;
        }
        var target = event.target;
        if (
          target &&
          (target.tagName === "INPUT" ||
            target.tagName === "TEXTAREA" ||
            target.isContentEditable)
        ) {
          return;
        }
        event.preventDefault();
        if (mobileQuery.matches) {
          setDrawer(true, false);
        }
        searchInput.focus();
      });
    }

    function updateActive() {
      if (!tocLinks.length) {
        return;
      }
      var offset = 118;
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

    var header = document.querySelector(".site-header");
    var progressBar = document.getElementById("scroll-progress-bar");
    var readingFill = document.getElementById("reading-progress-fill");
    var readingLabel = document.getElementById("reading-progress-label");
    var backToTop = document.getElementById("back-to-top");

    function updateScrollUi() {
      if (header) {
        header.classList.toggle("is-scrolled", window.scrollY > 12);
      }
      var maxScroll = document.documentElement.scrollHeight - window.innerHeight;
      var percent =
        maxScroll > 0 ? Math.max(0, Math.min(100, Math.round((window.scrollY / maxScroll) * 100))) : 100;
      if (progressBar) {
        progressBar.style.width = percent + "%";
      }
      if (readingFill) {
        readingFill.style.width = percent + "%";
      }
      if (readingLabel) {
        readingLabel.textContent = percent + "%";
      }
      if (backToTop) {
        backToTop.classList.toggle("is-visible", window.scrollY > 480);
      }
    }

    var ticking = false;
    function onScroll() {
      if (ticking) {
        return;
      }
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        updateScrollUi();
        updateActive();
      });
    }

    if (backToTop) {
      backToTop.addEventListener("click", function () {
        window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
      });
    }

    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    window.addEventListener("hashchange", updateActive);
    updateScrollUi();
    updateActive();

    /* Copy buttons: terminal example and every documentation code block. */
    function legacyCopy(text) {
      var textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (error) {
        ok = false;
      }
      document.body.removeChild(textarea);
      return ok;
    }

    function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text).catch(function () {
          legacyCopy(text);
        });
      }
      legacyCopy(text);
      return Promise.resolve();
    }

    function flashCopyState(button, onDone) {
      button.classList.add("is-copied");
      onDone();
      window.setTimeout(function () {
        button.classList.remove("is-copied");
        onDone(true);
      }, 1600);
    }

    Array.prototype.forEach.call(
      document.querySelectorAll(".copy-button[data-copy-target]"),
      function (button) {
        var target = document.getElementById(button.getAttribute("data-copy-target"));
        if (!target) {
          return;
        }
        var originalLabel = button.getAttribute("aria-label") || labels.copyAria;
        button.addEventListener("click", function () {
          var text = target.innerText || target.textContent || "";
          copyText(text).then(function () {
            flashCopyState(button, function (restore) {
              button.setAttribute("aria-label", restore ? originalLabel : labels.copiedAria);
            });
          });
        });
      }
    );

    Array.prototype.forEach.call(document.querySelectorAll(".section pre"), function (pre) {
      if (pre.closest(".terminal-card") || pre.querySelector(".code-copy")) {
        return;
      }
      var button = document.createElement("button");
      button.type = "button";
      button.className = "copy-button code-copy";
      button.textContent = labels.copy;
      button.setAttribute("aria-label", labels.copyAria);
      button.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        var code = pre.querySelector("code") || pre;
        var text = code.innerText || code.textContent || "";
        copyText(text).then(function () {
          flashCopyState(button, function (restore) {
            button.textContent = restore ? labels.copy : labels.copied;
            button.setAttribute("aria-label", restore ? labels.copyAria : labels.copiedAria);
          });
        });
      });
      pre.appendChild(button);
    });
  });
})();
