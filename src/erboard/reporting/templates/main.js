/* ERBoard - Interactive Dashboard Engine (Offline, Zero CDN) */
(() => {
  const DEFECT_REVIEW_HERO_TITLE = "Engineering Defect Review";
  const DEFECT_REVIEW_HERO_SUBTITLE =
    "Evidence-grounded architecture, security, reliability, and code quality review across repository disciplines.";

  let currentReportData = null;
  let currentReportFilename = "";
  let allFindings = [];
  let cachedManifest = null;

  const DEFAULT_ARCHETYPES = {
    service: {
      project_type: "service",
      title: "Backend Service & API Architecture View",
      subtitle: "High-throughput service architecture, reliability, and API contract review",
      primary_color: "#6366f1",
      primary_hover: "#4f46e5",
      accent_color: "#06b6d4",
      focus_categories: ["API Design", "Reliability", "Scalability", "Observability", "Security", "Data Architecture"]
    },
    cli: {
      project_type: "cli",
      title: "CLI & Developer Tooling View",
      subtitle: "Command-line ergonomics, speed, reliability, and developer experience review",
      primary_color: "#10b981",
      primary_hover: "#059669",
      accent_color: "#f59e0b",
      focus_categories: ["Developer Experience", "Reliability", "Performance", "Code Quality", "Product Engineering"]
    },
    worker: {
      project_type: "worker",
      title: "Asynchronous Worker & Event Pipeline View",
      subtitle: "Background queues, event stream pipelines, and distributed processing review",
      primary_color: "#8b5cf6",
      primary_hover: "#7c3aed",
      accent_color: "#d946ef",
      focus_categories: ["Event-Driven Systems", "Distributed Systems", "Reliability", "Concurrency/Scalability"]
    },
    frontend: {
      project_type: "frontend",
      title: "Frontend & UI Engineering View",
      subtitle: "Client-side application performance, component architecture, and accessibility review",
      primary_color: "#0284c7",
      primary_hover: "#0369a1",
      accent_color: "#f43f5e",
      focus_categories: ["Frontend Engineering", "Rendering Performance", "Caching", "Maintainability"]
    },
    library: {
      project_type: "library",
      title: "SDK & Library Package View",
      subtitle: "Reusable library public API surface, backward compatibility, and typing review",
      primary_color: "#2563eb",
      primary_hover: "#1d4ed8",
      accent_color: "#6366f1",
      focus_categories: ["API Design", "Code Quality", "Security", "Documentation", "Maintainability"]
    },
    tooling: {
      project_type: "tooling",
      title: "Developer Tooling & Infrastructure View",
      subtitle: "Build speed, developer workflow velocity, and configuration health review",
      primary_color: "#0d9488",
      primary_hover: "#0f766e",
      accent_color: "#14b8a6",
      focus_categories: ["Developer Experience", "Code Quality", "Reliability", "Performance"]
    },
    unknown: {
      project_type: "unknown",
      title: "General Software Engineering Review",
      subtitle: "Comprehensive codebase health, security posture, and architectural integrity review",
      primary_color: "#6366f1",
      primary_hover: "#4f46e5",
      accent_color: "#06b6d4",
      focus_categories: ["Code Quality", "Security", "Reliability", "Maintainability", "Performance"]
    }
  };

  function resolveArchetype(data, manifest) {
    if (data && data.archetype && data.archetype.title) {
      return data.archetype;
    }
    if (manifest && manifest.archetype && manifest.archetype.title) {
      return manifest.archetype;
    }
    const types = (data && (data.project_types || data.detected_project_types)) ||
      (manifest && manifest.project_types) || [];
    for (const t of types) {
      const lower = String(t).toLowerCase();
      if (DEFAULT_ARCHETYPES[lower]) {
        return DEFAULT_ARCHETYPES[lower];
      }
    }
    return DEFAULT_ARCHETYPES.unknown;
  }

  // DOM Elements
  const themeToggle = document.getElementById("theme-toggle");
  const exportPdfBtn = document.getElementById("export-pdf-btn");
  const reportSelect = document.getElementById("report-selector") || document.getElementById("report-select");
  const compareReportSelect = document.getElementById("compare-report-selector") || document.getElementById("compare-report-select");
  const qualityGateBadge = document.getElementById("quality-gate-badge");
  const projectNameEl = document.getElementById("project-name");
  const heroReviewTitle = document.getElementById("hero-review-title");
  const heroReviewSubtitle = document.getElementById("hero-review-subtitle");
  const projectTypesContainer = document.getElementById("project-type-pills") || document.getElementById("project-types-container");
  const archetypeBadge = document.getElementById("archetype-badge");
  const archetypeBannerTitle = document.getElementById("archetype-banner-title");
  const archetypeBannerSubtitle = document.getElementById("archetype-banner-subtitle");
  const focusBadgesContainer = document.getElementById("focus-badges-container");
  const heroTechStackSection = document.getElementById("hero-tech-stack-section");
  const heroTechStackGrid = document.getElementById("hero-tech-stack-grid");

  const statConsolidated = document.getElementById("stat-consolidated");
  const statRaw = document.getElementById("stat-raw");
  const statThemes = document.getElementById("stat-themes");
  const statNoiseFiltered = document.getElementById("stat-noise-filtered");
  const statConfidence = document.getElementById("stat-confidence");
  const statDomains = document.getElementById("stat-domains");
  const statActionable = document.getElementById("stat-actionable");
  const statAgents = document.getElementById("stat-agents");
  const statDuration = document.getElementById("stat-duration");
  const statTokens = document.getElementById("stat-tokens");
  const statTokensIn = document.getElementById("stat-tokens-in");
  const statTokensOut = document.getElementById("stat-tokens-out");
  const statProviderLabel = document.getElementById("stat-provider-label");
  const statProvider = document.getElementById("stat-provider");
  const statModelLabel = document.getElementById("stat-model-label");
  const statModel = document.getElementById("stat-model");
  const statProfile = document.getElementById("stat-profile");
  const statSpeed = document.getElementById("stat-speed");

  const sevBarCritical = document.getElementById("sev-bar-critical");
  const sevBarHigh = document.getElementById("sev-bar-high");
  const sevBarMedium = document.getElementById("sev-bar-medium");
  const sevBarLow = document.getElementById("sev-bar-low");
  const sevBarInfo = document.getElementById("sev-bar-info");

  const countCritical = document.getElementById("count-critical");
  const countHigh = document.getElementById("count-high");
  const countMedium = document.getElementById("count-medium");
  const countLow = document.getElementById("count-low");
  const countInfo = document.getElementById("count-info");

  const countP0 = document.getElementById("count-p0");
  const countP1 = document.getElementById("count-p1");
  const countP2 = document.getElementById("count-p2");
  const countP3 = document.getElementById("count-p3");

  const executiveSummaryText = document.getElementById("executive-summary-text");
  const themesGrid = document.getElementById("themes-grid");
  const themesSection = document.getElementById("themes-section");

  const repoFingerprintBar = document.getElementById("hero-tech-stack-section") || document.getElementById("repo-fingerprint-bar");
  const fingerprintGitBranchCommit = document.getElementById("fingerprint-git-branch-commit");
  const fingerprintGitDirty = document.getElementById("fingerprint-git-dirty");
  const fingerprintGitClean = document.getElementById("fingerprint-git-clean");
  const fingerprintTechStack = document.getElementById("fingerprint-tech-stack");
  const fingerprintLockfileBadge = document.getElementById("fingerprint-lockfile-badge");
  const fingerprintFilesStat = document.getElementById("fingerprint-files-stat");
  const fingerprintLinesStat = document.getElementById("fingerprint-lines-stat");
  const fingerprintTestsStat = document.getElementById("fingerprint-tests-stat");
  const fingerprintCiStat = document.getElementById("fingerprint-ci-stat");

  const disciplineScorecardSection = document.getElementById("discipline-scorecard-section");
  const scorecardTotalBadge = document.getElementById("scorecard-total-badge");
  const scorecardCountAll = document.getElementById("scorecard-count-all");
  const scorecardCountClean = document.getElementById("scorecard-count-clean");
  const scorecardCountFindings = document.getElementById("scorecard-count-findings");
  const scorecardCountSkipped = document.getElementById("scorecard-count-skipped");
  const disciplineGrid = document.getElementById("discipline-grid");

  const telemetryPanelSection = document.getElementById("execution-telemetry-section") || document.getElementById("telemetry-panel-section");
  const toggleTelemetryBtn = document.getElementById("toggle-telemetry-btn");
  const telemetryTableWrapper = document.getElementById("telemetry-table-wrapper");
  const telemetryTableBody = document.getElementById("telemetry-table-body");
  const telemetryTableFoot = document.getElementById("telemetry-table-foot");

  let activeScorecardFilter = "ALL";

  // Phase 4: Run-over-Run Delta & Developer Triage DOM Elements
  const partialReviewBanner = document.getElementById("partial-review-banner");
  const partialReviewSummary = document.getElementById("partial-review-summary");
  const partialReviewCommand = document.getElementById("partial-review-command");
  const partialReviewHintNote = document.getElementById("partial-review-hint-note");
  const copyRecoveryCmdBtn = document.getElementById("copy-recovery-cmd-btn");
  const runComparisonBanner = document.getElementById("run-comparison-banner");
  const deltaBaselineLabel = document.getElementById("delta-baseline-label");
  const deltaActiveLabel = document.getElementById("delta-active-label");
  const deltaGitInfo = document.getElementById("delta-git-info");
  const deltaKpiTotal = document.getElementById("delta-kpi-total");
  const deltaKpiCritHigh = document.getElementById("delta-kpi-crithigh");
  const deltaKpiDuration = document.getElementById("delta-kpi-duration");
  const deltaKpiTokens = document.getElementById("delta-kpi-tokens");
  const deltaCountActive = document.getElementById("delta-count-active");
  const deltaCountNew = document.getElementById("delta-count-new");
  const deltaCountUnchanged = document.getElementById("delta-count-unchanged");
  const deltaCountResolved = document.getElementById("delta-count-resolved");

  const viewModeSwitcher = document.getElementById("view-mode-switcher");
  const toggleAllEvidenceBtn = document.getElementById("toggle-all-evidence-btn");
  const triageFilter = document.getElementById("triage-filter");

  let baselineReportData = null;
  let baselineReportFilename = "";
  let activeDeltaFilter = "ALL_ACTIVE";
  let activeViewMode = "card";
  let allEvidenceExpanded = false;
  let resolvedFindings = [];

  function updateToggleAllEvidenceBtnUI() {
    if (!toggleAllEvidenceBtn) return;
    toggleAllEvidenceBtn.setAttribute("aria-expanded", allEvidenceExpanded ? "true" : "false");
    const iconSpan = toggleAllEvidenceBtn.querySelector(".collapse-toggle-icon");
    const labelSpan = toggleAllEvidenceBtn.querySelector(".collapse-toggle-label");
    if (iconSpan) {
      iconSpan.textContent = allEvidenceExpanded ? "▴" : "▾";
    }
    if (labelSpan) {
      labelSpan.textContent = allEvidenceExpanded ? "Collapse All Evidence" : "Expand All Evidence";
    }
  }

  const searchInput = document.getElementById("search-filter") || document.getElementById("search-input");
  const severityFilter = document.getElementById("severity-filter");
  const priorityFilter = document.getElementById("priority-filter");
  const categoryFilter = document.getElementById("category-filter");
  const contributorFilter = document.getElementById("contributor-filter");
  const contributorFilterContainer = document.getElementById("contributor-filter-container");
  const contributorDropdownBtn = document.getElementById("contributor-dropdown-btn");
  const contributorDropdownLabel = document.getElementById("contributor-dropdown-label");
  const contributorDropdownClearBtn = document.getElementById("contributor-dropdown-clear-btn");
  const contributorDropdownMenu = document.getElementById("contributor-dropdown-menu");
  const contributorSearchInput = document.getElementById("contributor-search-input");
  const contributorSelectAllBtn = document.getElementById("contributor-select-all-btn");
  const contributorClearBtn = document.getElementById("contributor-clear-btn");
  const contributorSelectedCount = document.getElementById("contributor-selected-count");
  const contributorOptionsList = document.getElementById("contributor-options-list");
  const activeContributorBanner = document.getElementById("active-contributor-banner");
  const activeContributorName = document.getElementById("active-contributor-name");
  const activeContributorCount = document.getElementById("active-contributor-count");
  const activeContributorChips = document.getElementById("active-contributor-chips");
  const activeContributorBreakdown = document.getElementById("active-contributor-breakdown");
  const clearContributorFilterBtn = document.getElementById("clear-contributor-filter-btn");

  // Contributors Modal DOM Elements
  const contributorsModal = document.getElementById("contributors-modal");
  const contributorsModalTitle = document.getElementById("contributors-modal-title");
  const contributorsModalCloseBtn = document.getElementById("contributors-modal-close-btn");
  const contributorsModalBody = document.getElementById("contributors-modal-body");

  // Multi-select state
  let selectedContributors = new Set();
  const sortFilter = document.getElementById("sort-filter");
  const resetFiltersBtn = document.getElementById("reset-filters-btn");
  const findingsContainer = document.getElementById("findings-container");
  const filteredCountEl = document.getElementById("filtered-count");
  const totalCountEl = document.getElementById("total-count");
  const footerReportInfo = document.getElementById("footer-report-info");

  const activeThemeBanner = document.getElementById("active-theme-banner");
  const activeThemeName = document.getElementById("active-theme-name");
  const activeThemeCount = document.getElementById("active-theme-count");
  const clearThemeFilterBtn = document.getElementById("clear-theme-filter-btn");

  let activeThemeFilter = null;

  let allThemes = [];

  // PDF Export Dropdown DOM Elements
  const exportPdfMenuBtn = document.getElementById("export-pdf-menu-btn");
  const exportPdfDropdown = document.getElementById("export-pdf-dropdown");
  const exportPdfStandardBtn = document.getElementById("export-pdf-standard-btn");
  const exportPdfWithTelemetryBtn = document.getElementById("export-pdf-with-telemetry-btn");

  // Theme Management
  function initTheme() {
    const savedTheme = localStorage.getItem("erboard-theme");
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    if (savedTheme === "dark" || (!savedTheme && prefersDark)) {
      document.documentElement.classList.add("dark");
    } else {
      document.documentElement.classList.remove("dark");
    }
  }

  function toggleTheme() {
    const isDark = document.documentElement.classList.toggle("dark");
    localStorage.setItem("erboard-theme", isDark ? "dark" : "light");
  }

  // Toast Notification
  function showToast(message, variant = "success") {
    const existing = document.querySelector(".toast-notice");
    if (existing) existing.remove();

    const isError = variant === "error" || variant === "warning";
    const cleanMessage = String(message || "").replace(/^\s*✓\s*/u, "");
    const toast = document.createElement("div");
    toast.className = isError ? "toast-notice toast-error no-print" : "toast-notice toast-success no-print";
    const iconHtml = isError
      ? `<svg class="w-4 h-4 toast-error-icon shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
          <rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect>
          <path stroke-linecap="round" stroke-linejoin="round" d="M7 11V7a5 5 0 0110 0v4"></path>
        </svg>`
      : `<svg class="w-4 h-4 toast-success-icon shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
          <path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7" />
        </svg>`;
    toast.innerHTML = `
      ${iconHtml}
      <span>${escapeHtml(cleanMessage)}</span>
    `;
    document.body.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 0.3s ease";
      setTimeout(() => toast.remove(), 300);
    }, isError ? 3200 : 2500);
  }

  // PDF Export Flow (Direct Headless Download with Print Fallback)
  async function exportAsPdf({ includeTelemetry = false } = {}) {
    closeDocModal();
    closeStatusModal();
    if (exportPdfDropdown) {
      exportPdfDropdown.classList.add("hidden");
      if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
    }

    const exportTitle = currentReportFilename
      ? currentReportFilename.replace(/\.json$/i, "")
      : `${currentReportData?.repository || "engineering-review-board"}_report`;

    const originalBtnHtml = exportPdfMenuBtn ? exportPdfMenuBtn.innerHTML : "";
    if (exportPdfMenuBtn) {
      exportPdfMenuBtn.innerHTML = `
        <span class="inline-flex items-center gap-1.5">
          <svg class="w-4 h-4 animate-spin shrink-0" fill="none" viewBox="0 0 24 24">
            <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
            <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path>
          </svg>
          <span>Generating PDF...</span>
        </span>
      `;
      exportPdfMenuBtn.disabled = true;
    }

    // Preserve exact live UI state for telemetry section (collapsed or excluded -> hidden in PDF)
    const isTelemetrySectionHidden = Boolean(
      telemetryPanelSection &&
      (telemetryPanelSection.classList.contains("hidden") || telemetryPanelSection.hasAttribute("hidden"))
    );
    const isTelemetryCollapsed = Boolean(
      telemetryTableWrapper &&
      (telemetryTableWrapper.classList.contains("hidden") ||
        telemetryTableWrapper.classList.contains("is-collapsed") ||
        telemetryTableWrapper.hasAttribute("hidden"))
    );
    const shouldIncludeTelemetry = Boolean(includeTelemetry) && !isTelemetrySectionHidden && !isTelemetryCollapsed;

    let downloadSuccess = false;

    // Try direct headless PDF download via local backend
    try {
      const clone = document.documentElement.cloneNode(true);
      clone.setAttribute("data-theme", "light");
      clone.classList.remove("dark");
      clone.classList.add("light-print-mode");
      const cloneBody = clone.querySelector("body");
      if (cloneBody) {
        cloneBody.setAttribute("data-theme", "light");
        cloneBody.classList.remove("dark");
        cloneBody.classList.add("light-print-mode");
        if (shouldIncludeTelemetry) {
          cloneBody.classList.add("print-include-telemetry");
        } else {
          cloneBody.classList.remove("print-include-telemetry");
        }
      }

      // Sync all <details> elements 1-to-1 with live DOM before stripping chrome
      const liveDetails = document.querySelectorAll("details");
      const cloneDetails = clone.querySelectorAll("details");
      liveDetails.forEach((liveEl, idx) => {
        const cloneEl = cloneDetails[idx];
        if (!cloneEl) return;
        if (liveEl.open) {
          cloneEl.setAttribute("open", "");
        } else {
          cloneEl.removeAttribute("open");
        }
      });

      // Sync Table view detail rows (tr.table-detail-row) 1-to-1 with live DOM
      const liveDetailRows = document.querySelectorAll("tr.table-detail-row");
      const cloneDetailRows = clone.querySelectorAll("tr.table-detail-row");
      liveDetailRows.forEach((liveRow, idx) => {
        const cloneRow = cloneDetailRows[idx];
        if (!cloneRow) return;
        const isExpanded =
          liveRow.classList.contains("expanded") ||
          (!liveRow.classList.contains("hidden") &&
            !liveRow.hasAttribute("hidden") &&
            liveRow.style.display !== "none");
        if (isExpanded) {
          cloneRow.classList.add("expanded");
          cloneRow.classList.remove("hidden");
          cloneRow.hidden = false;
          cloneRow.removeAttribute("hidden");
          cloneRow.style.display = "";
        } else {
          cloneRow.classList.remove("expanded");
          cloneRow.classList.add("hidden");
          cloneRow.setAttribute("hidden", "");
          cloneRow.style.display = "none";
        }
      });

      // Sync collapsible finding cards and group wrappers (Cards, By File, By Contributor)
      const liveCards = document.querySelectorAll(".finding-card");
      const cloneCards = clone.querySelectorAll(".finding-card");
      liveCards.forEach((liveCard, idx) => {
        const cloneCard = cloneCards[idx];
        if (!cloneCard) return;
        const isCardCollapsed = liveCard.classList.contains("collapsed");
        cloneCard.classList.toggle("collapsed", isCardCollapsed);
      });

      [
        ".finding-card-details",
        ".file-group-body",
        ".contributor-group-body",
        "#telemetry-table-wrapper",
      ].forEach((selector) => {
        const liveEls = document.querySelectorAll(selector);
        const cloneEls = clone.querySelectorAll(selector);
        liveEls.forEach((liveEl, idx) => {
          const cloneEl = cloneEls[idx];
          if (!cloneEl) return;
          const isCollapsed =
            liveEl.classList.contains("hidden") ||
            liveEl.classList.contains("is-collapsed") ||
            liveEl.hasAttribute("hidden") ||
            liveEl.style.display === "none";
          if (isCollapsed) {
            cloneEl.classList.add("hidden");
            cloneEl.classList.add("is-collapsed");
            cloneEl.setAttribute("hidden", "");
            cloneEl.style.display = "none";
          } else {
            cloneEl.classList.remove("hidden");
            cloneEl.classList.remove("is-collapsed");
            cloneEl.hidden = false;
            cloneEl.removeAttribute("hidden");
            cloneEl.style.display = "";
          }
        });
      });

      [".file-group-card", ".contributor-group-card"].forEach((selector) => {
        const liveGroups = document.querySelectorAll(selector);
        const cloneGroups = clone.querySelectorAll(selector);
        liveGroups.forEach((liveGroup, idx) => {
          const cloneGroup = cloneGroups[idx];
          if (!cloneGroup) return;
          cloneGroup.classList.toggle("collapsed", liveGroup.classList.contains("collapsed"));
          cloneGroup.classList.toggle("hidden", liveGroup.classList.contains("hidden"));
        });
      });

      const liveTelemetrySec = document.getElementById("execution-telemetry-section") || document.getElementById("telemetry-panel-section");
      const cloneTelemetrySec = clone.querySelector("#execution-telemetry-section") || clone.querySelector("#telemetry-panel-section");
      if (liveTelemetrySec && cloneTelemetrySec) {
        const secCollapsed =
          liveTelemetrySec.classList.contains("is-collapsed") ||
          liveTelemetrySec.classList.contains("hidden") ||
          isTelemetryCollapsed;
        cloneTelemetrySec.classList.toggle("is-collapsed", secCollapsed || !shouldIncludeTelemetry);
        if (liveTelemetrySec.classList.contains("hidden")) {
          cloneTelemetrySec.classList.add("hidden");
        }
      }

      // Strip all script tags and non-print interactive chrome so static snapshot does not re-initialize JS
      clone.querySelectorAll("script").forEach(s => s.remove());
      clone.querySelectorAll(
        "header, .header-bar, .top-header, #report-controls-bar, .header-controls, " +
        "#section-doc-modal, .doc-modal-backdrop, #status-message-modal, .status-modal-backdrop, " +
        "#contributors-modal, .contributors-modal-backdrop, #discipline-scorecard-section, " +
        ".discipline-scorecard-section, .findings-toolbar-row1, .findings-toolbar-row2, " +
        ".filter-secondary-row, #toggle-all-evidence-btn, .toast-notice, footer"
      ).forEach(el => el.remove());

      const htmlSnapshot = "<!DOCTYPE html>\n" + clone.outerHTML;

      const response = await fetch("/api/export-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          html: htmlSnapshot,
          filename: `${exportTitle}.pdf`,
          footer_label: "Defect Review • Generated by ERBoard",
        }),
      });

      if (response.ok && response.status === 200) {
        const blob = await response.blob();
        const blobUrl = URL.createObjectURL(blob);
        const downloadLink = document.createElement("a");
        downloadLink.href = blobUrl;
        downloadLink.download = `${exportTitle}.pdf`;
        document.body.appendChild(downloadLink);
        downloadLink.click();
        downloadLink.remove();
        setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);
        downloadSuccess = true;
      }
    } catch (err) {
      console.warn("Headless PDF export unavailable, falling back to window.print():", err);
    }

    const cleanup = () => {
      if (exportPdfMenuBtn) {
        exportPdfMenuBtn.innerHTML = originalBtnHtml;
        exportPdfMenuBtn.disabled = false;
      }
    };

    if (downloadSuccess) {
      if (exportPdfMenuBtn) {
        exportPdfMenuBtn.innerHTML = `
          <span class="inline-flex items-center gap-1.5 text-emerald-400">
            <svg class="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.5">
              <path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7" />
            </svg>
            <span>PDF Downloaded</span>
          </span>
        `;
        setTimeout(cleanup, 2000);
      } else {
        cleanup();
      }
      showToast(`Exported ${exportTitle}.pdf successfully`);
    } else {
      // Fallback to browser print dialog
      if (exportPdfMenuBtn) {
        exportPdfMenuBtn.innerHTML = originalBtnHtml;
        exportPdfMenuBtn.disabled = false;
      }
      const wasDark = document.documentElement.classList.contains("dark");
      const prevTheme = document.documentElement.getAttribute("data-theme");
      const prevIncludeTelemetry = document.body ? document.body.classList.contains("print-include-telemetry") : false;
      document.documentElement.classList.remove("dark");
      document.documentElement.setAttribute("data-theme", "light");
      document.documentElement.classList.add("light-print-mode");
      if (document.body) {
        document.body.classList.remove("dark");
        document.body.setAttribute("data-theme", "light");
        document.body.classList.add("light-print-mode");
        document.body.classList.toggle("print-include-telemetry", shouldIncludeTelemetry);
      }
      const previousTitle = document.title;
      document.title = exportTitle;
      window.print();
      const printCleanup = () => {
        document.title = previousTitle;
        if (wasDark) {
          document.documentElement.classList.add("dark");
        } else {
          document.documentElement.classList.remove("dark");
        }
        if (prevTheme) {
          document.documentElement.setAttribute("data-theme", prevTheme);
        } else {
          document.documentElement.removeAttribute("data-theme");
        }
        document.documentElement.classList.remove("light-print-mode");
        if (document.body) {
          if (wasDark) document.body.classList.add("dark");
          else document.body.classList.remove("dark");
          if (prevTheme) document.body.setAttribute("data-theme", prevTheme);
          else document.body.removeAttribute("data-theme");
          document.body.classList.remove("light-print-mode");
          document.body.classList.toggle("print-include-telemetry", prevIncludeTelemetry);
        }
        cleanup();
        window.removeEventListener("afterprint", printCleanup);
      };
      window.addEventListener("afterprint", printCleanup);
      setTimeout(printCleanup, 1500);
    }
  }

  // Deterministic Client-Side Finding Fingerprinting (Phase 4)
  function computeFindingFingerprint(finding) {
    if (!finding) return "";
    const cat = (finding.category || "general").toLowerCase().trim();
    const title = (finding.title || "")
      .toLowerCase()
      .replace(/[^\w\s]/g, "")
      .replace(/\s+/g, " ")
      .trim();

    let primaryPath = "";
    if (finding.evidence_details && finding.evidence_details.length > 0) {
      primaryPath = (finding.evidence_details[0].path || finding.evidence_details[0].location || "").trim();
    } else if (finding.evidence && finding.evidence.length > 0) {
      primaryPath = String(finding.evidence[0]).trim();
    }
    primaryPath = primaryPath.toLowerCase().replace(/\\/g, "/").split(":")[0];
    return `${cat}::${title}::${primaryPath}`;
  }
  window.computeFindingFingerprint = computeFindingFingerprint;

  // Local Developer Triage Storage & Cross-Run Synchronization (Phase 4)
  function getTriageStorageKey() {
    const proj = currentReportData?.repository || cachedManifest?.project_name || "engineering-review-board";
    return `erb_triage_${proj.replace(/[^\w\-_.]/g, "_")}`;
  }

  function getFindingTriageStatus(finding) {
    if (!finding) return "OPEN";
    if (typeof finding === "object" && finding.triage_status) {
      const st = String(finding.triage_status).toUpperCase();
      if (st && st !== "OPEN") return st;
    }
    const fp = typeof finding === "string" ? finding : computeFindingFingerprint(finding);
    if (!fp) return (typeof finding === "object" && finding.triage_status) ? String(finding.triage_status).toUpperCase() : "OPEN";
    try {
      const key = getTriageStorageKey();
      const raw = localStorage.getItem(key);
      if (raw) {
        const map = JSON.parse(raw);
        if (map[fp]) return map[fp];
      }
    } catch (_) { }
    if (typeof finding === "object" && finding.triage_status) {
      return String(finding.triage_status).toUpperCase();
    }
    return "OPEN";
  }

  function setFindingTriageStatus(finding, status) {
    const fp = typeof finding === "string" ? finding : computeFindingFingerprint(finding);
    if (!fp) return;
    try {
      const key = getTriageStorageKey();
      const raw = localStorage.getItem(key);
      const map = raw ? JSON.parse(raw) : {};
      map[fp] = String(status).toUpperCase();
      localStorage.setItem(key, JSON.stringify(map));
    } catch (_) { }
  }

  function showTriageSaveConfirmation(selectEl) {
    if (!selectEl) return;
    selectEl.classList.add("triage-saved-flash");
    if (selectEl._flashTimer) clearTimeout(selectEl._flashTimer);

    selectEl._flashTimer = setTimeout(() => {
      selectEl.classList.remove("triage-saved-flash");
    }, 2000);
  }

  const TRIAGE_STATUS_LABELS = {
    OPEN: "Open",
    IN_PROGRESS: "In Progress",
    ACKNOWLEDGED: "Acknowledged",
    FALSE_POSITIVE: "False Positive",
  };

  function revertTriageControl(selectEl, prevStatus) {
    if (!selectEl) return;
    selectEl.value = prevStatus;
    selectEl.classList.add("triage-readonly-flash");
    setTimeout(() => {
      selectEl.classList.remove("triage-readonly-flash");
    }, 2000);
    const parent = selectEl.closest(".triage-select-wrap") || selectEl.parentElement;
    if (parent) {
      const printSpan = parent.querySelector(".print-only-triage-status");
      if (printSpan) {
        printSpan.textContent = TRIAGE_STATUS_LABELS[prevStatus] || "Open";
      }
    }
  }

  async function persistTriageStatus(finding, status, selectEl) {
    const normStatus = (status || "open").toLowerCase();
    const prevStatus = getFindingTriageStatus(finding);
    const fp = typeof finding === "string" ? finding : computeFindingFingerprint(finding);

    const commitLocalTriage = () => {
      if (typeof finding === "object" && finding !== null) {
        finding.triage_status = normStatus;
      }
      if (fp) {
        setFindingTriageStatus(finding, normStatus);
      }
    };

    // Persist to disk via POST /api/triage when served over HTTP(S)
    if (
      currentReportFilename &&
      typeof finding === "object" &&
      finding !== null &&
      window.location.protocol !== "file:"
    ) {
      try {
        const res = await fetch("/api/triage", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            report_filename: currentReportFilename,
            finding_id: finding.id || "",
            fingerprint: fp,
            triage_status: normStatus
          })
        });
        if (res.status === 403) {
          const errData = await res.json().catch(() => ({}));
          const serverMsg = errData.error || "Cannot edit: read-only mode (LAN)";
          revertTriageControl(selectEl, prevStatus);
          showToast(serverMsg, "error");
          return false;
        }
        commitLocalTriage();
        if (res.ok) {
          const respData = await res.json().catch(() => ({}));
          if (respData.updated || respData.saved || res.status === 200) {
            showTriageSaveConfirmation(selectEl);
            showToast("Saved to report.json", "success");
          } else {
            showToast("Triage status saved (local storage)", "success");
          }
        } else {
          showToast("Triage status saved (local storage)", "success");
        }
      } catch (err) {
        commitLocalTriage();
        showToast("Triage status saved (local storage)", "success");
      }
    } else {
      commitLocalTriage();
      showToast("Triage status saved (local storage)", "success");
    }

    const selectedTriage = (triageFilter?.value || "ALL").toUpperCase();
    if (selectedTriage !== "ALL") {
      applyFindingsFilter();
    }
    return true;
  }

  const updateFindingTriageStatus = persistTriageStatus;

  // Populate "Compare With" Baseline Selector (Phase 4)
  function populateCompareSelector() {
    if (!compareReportSelect) return;
    const previousVal = compareReportSelect.value;
    compareReportSelect.innerHTML = "";

    const optNone = document.createElement("option");
    optNone.value = "";
    optNone.textContent = "None (Single Run View)";
    compareReportSelect.appendChild(optNone);

    const reports = (cachedManifest && cachedManifest.reports) || [];
    if (reports.length >= 2) {
      const optAuto = document.createElement("option");
      optAuto.value = "__PREVIOUS__";
      optAuto.textContent = "Previous Run (Auto)";
      compareReportSelect.appendChild(optAuto);
    }

    reports.forEach(r => {
      const opt = document.createElement("option");
      opt.value = r.filename;
      if (r.filename === currentReportFilename) {
        opt.textContent = `${r.label} (Current Active Run)`;
        opt.disabled = true;
      } else {
        opt.textContent = `${r.label}`;
      }
      compareReportSelect.appendChild(opt);
    });

    if (previousVal && previousVal !== currentReportFilename && Array.from(compareReportSelect.options).some(o => o.value === previousVal)) {
      compareReportSelect.value = previousVal;
    } else {
      compareReportSelect.value = "";
    }
  }

  // Deterministic Run-over-Run Delta Diff Engine (Phase 4)
  function computeRunComparison(activeData, baselineData) {
    if (!activeData || !baselineData) return;

    const baselineFindings = baselineData.findings || [];
    const activeFindings = activeData.findings || [];

    const baselineFpMap = new Map();
    baselineFindings.forEach(bf => {
      const fp = computeFindingFingerprint(bf);
      baselineFpMap.set(fp, bf);
    });

    let countNew = 0;
    let countUnchanged = 0;

    const activeFpSet = new Set();
    activeFindings.forEach(af => {
      const fp = computeFindingFingerprint(af);
      activeFpSet.add(fp);
      if (baselineFpMap.has(fp)) {
        af._deltaStatus = "UNCHANGED";
        countUnchanged++;
      } else {
        af._deltaStatus = "NEW";
        countNew++;
      }
    });

    resolvedFindings = [];
    baselineFindings.forEach(bf => {
      const fp = computeFindingFingerprint(bf);
      if (!activeFpSet.has(fp)) {
        const cloned = JSON.parse(JSON.stringify(bf));
        cloned._deltaStatus = "RESOLVED";
        cloned._isResolved = true;
        resolvedFindings.push(cloned);
      }
    });

    const countResolved = resolvedFindings.length;
    const countActive = activeFindings.length;

    // Delta KPIs
    const totalDelta = countActive - baselineFindings.length;
    const signTotal = totalDelta > 0 ? `+${totalDelta}` : `${totalDelta}`;

    const activeCritHigh = activeFindings.filter(f => ["CRITICAL", "HIGH"].includes((f.severity || "").toUpperCase())).length;
    const baselineCritHigh = baselineFindings.filter(f => ["CRITICAL", "HIGH"].includes((f.severity || "").toUpperCase())).length;
    const critHighDelta = activeCritHigh - baselineCritHigh;
    const signCritHigh = critHighDelta > 0 ? `+${critHighDelta}` : `${critHighDelta}`;

    const activeDuration = Number(activeData.duration_seconds || 0);
    const baselineDuration = Number(baselineData.duration_seconds || 0);
    const durationDelta = activeDuration - baselineDuration;
    const signDuration = (durationDelta >= 0 ? "+" : "") + durationDelta.toFixed(2) + "s";

    const activeTokens = Number(activeData.total_usage?.total_tokens || activeData.statistics?.total_tokens || 0);
    const baselineTokens = Number(baselineData.total_usage?.total_tokens || baselineData.statistics?.total_tokens || 0);
    const tokensDelta = activeTokens - baselineTokens;
    const signTokens = (tokensDelta >= 0 ? "+" : "") + tokensDelta.toLocaleString();

    if (runComparisonBanner) {
      runComparisonBanner.classList.remove("hidden");
    }

    if (deltaBaselineLabel) {
      const bEntry = cachedManifest?.reports?.find(r => r.filename === baselineReportFilename);
      deltaBaselineLabel.textContent = bEntry?.label || baselineReportFilename;
    }
    if (deltaActiveLabel) {
      const aEntry = cachedManifest?.reports?.find(r => r.filename === currentReportFilename);
      deltaActiveLabel.textContent = aEntry?.label || currentReportFilename;
    }
    if (deltaGitInfo) {
      const bCommit = baselineData.repository_overview?.git_commit?.substring(0, 7);
      const aCommit = activeData.repository_overview?.git_commit?.substring(0, 7);
      if (bCommit && aCommit) {
        deltaGitInfo.textContent = `(${bCommit} → ${aCommit})`;
      } else {
        deltaGitInfo.textContent = "";
      }
    }

    if (deltaKpiTotal) {
      deltaKpiTotal.textContent = signTotal;
      deltaKpiTotal.className = `font-mono font-bold ${totalDelta > 0 ? "text-amber-600 dark:text-amber-400" : (totalDelta < 0 ? "text-emerald-600 dark:text-emerald-400" : "text-slate-700 dark:text-slate-300")}`;
    }
    if (deltaKpiCritHigh) {
      deltaKpiCritHigh.textContent = signCritHigh;
      deltaKpiCritHigh.className = `font-mono font-bold ${critHighDelta > 0 ? "text-rose-600 dark:text-rose-400" : (critHighDelta < 0 ? "text-emerald-600 dark:text-emerald-400" : "text-slate-700 dark:text-slate-300")}`;
    }
    if (deltaKpiDuration) deltaKpiDuration.textContent = signDuration;
    if (deltaKpiTokens) deltaKpiTokens.textContent = signTokens;

    if (deltaCountActive) deltaCountActive.textContent = countActive;
    if (deltaCountNew) deltaCountNew.textContent = countNew;
    if (deltaCountUnchanged) deltaCountUnchanged.textContent = countUnchanged;
    if (deltaCountResolved) deltaCountResolved.textContent = countResolved;
  }

  async function loadComparisonReport(filename) {
    if (!filename) {
      baselineReportData = null;
      baselineReportFilename = "";
      resolvedFindings = [];
      allFindings.forEach(f => {
        delete f._deltaStatus;
        delete f._isResolved;
      });
      if (runComparisonBanner) runComparisonBanner.classList.add("hidden");
      applyFindingsFilter();
      return;
    }

    let actualFilename = filename;
    if (filename === "__PREVIOUS__") {
      const reports = (cachedManifest && cachedManifest.reports) || [];
      const idx = reports.findIndex(r => r.filename === currentReportFilename);
      if (idx !== -1 && idx + 1 < reports.length) {
        actualFilename = reports[idx + 1].filename;
      } else if (reports.length > 1) {
        actualFilename = reports[1].filename;
      } else {
        actualFilename = "";
      }
    }

    if (!actualFilename || actualFilename === currentReportFilename) {
      baselineReportData = null;
      baselineReportFilename = "";
      resolvedFindings = [];
      allFindings.forEach(f => {
        delete f._deltaStatus;
        delete f._isResolved;
      });
      if (runComparisonBanner) runComparisonBanner.classList.add("hidden");
      applyFindingsFilter();
      return;
    }

    try {
      const resp = await fetch(actualFilename);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const baselineData = await resp.json();
      baselineReportData = baselineData;
      baselineReportFilename = actualFilename;
      computeRunComparison(currentReportData, baselineReportData);
    } catch (err) {
      console.warn("Could not load baseline comparison report:", err);
      baselineReportData = null;
      baselineReportFilename = "";
      resolvedFindings = [];
      allFindings.forEach(f => {
        delete f._deltaStatus;
        delete f._isResolved;
      });
      if (runComparisonBanner) runComparisonBanner.classList.add("hidden");
    }
    applyFindingsFilter();
  }

  // Load Manifest & Report Data

  async function loadManifest() {
    let manifest = null;
    try {
      const resp = await fetch("manifest.json");
      if (resp.ok) {
        manifest = await resp.json();
      }
    } catch (_) {
      try {
        const apiResp = await fetch("/api/reports");
        if (apiResp.ok) {
          manifest = await apiResp.json();
        }
      } catch (__) { }
    }

    cachedManifest = manifest;
    if (manifest) {
      const archetype = resolveArchetype(null, manifest);
      const projName = manifest.project_name || "engineering-review-board";
      if (projectNameEl) projectNameEl.textContent = projName;
      if (heroReviewTitle) heroReviewTitle.textContent = `${projName} \u2014 ${DEFECT_REVIEW_HERO_TITLE}`;
      if (heroReviewSubtitle) heroReviewSubtitle.textContent = DEFECT_REVIEW_HERO_SUBTITLE;
      if (archetypeBadge) archetypeBadge.textContent = archetype.title;
      if (archetypeBannerTitle) archetypeBannerTitle.textContent = DEFECT_REVIEW_HERO_TITLE;
      if (archetypeBannerSubtitle) archetypeBannerSubtitle.textContent = DEFECT_REVIEW_HERO_SUBTITLE;
      if (projectTypesContainer && manifest.project_types) {
        projectTypesContainer.innerHTML = "";
        manifest.project_types.forEach(t => {
          const pill = document.createElement("span");
          pill.className = "badge badge-archetype";
          pill.textContent = String(t).toUpperCase();
          projectTypesContainer.appendChild(pill);
        });
      }
      if (focusBadgesContainer) {
        focusBadgesContainer.innerHTML = (archetype.focus_categories || [])
          .map(cat => `<span class="px-2.5 py-1 rounded-full text-xs font-semibold archetype-pill">${escapeHtml(cat)}</span>`)
          .join("");
      }
      document.title = `${projName} \u2014 ${DEFECT_REVIEW_HERO_TITLE}`;
    }

    if (manifest && manifest.reports && manifest.reports.length > 0) {
      reportSelect.innerHTML = "";
      manifest.reports.forEach(r => {
        const opt = document.createElement("option");
        opt.value = r.filename;
        opt.textContent = `${r.label}`;
        reportSelect.appendChild(opt);
      });

      const targetFile = manifest.latest || manifest.reports[0].filename;
      reportSelect.value = targetFile;
      await fetchAndRenderReport(targetFile);
    } else {
      // Fallback: check embedded initial report data if running directly via file://
      const embeddedScript = document.getElementById("initial-report-data");
      if (embeddedScript && embeddedScript.textContent.trim()) {
        try {
          const embeddedData = JSON.parse(embeddedScript.textContent);
          renderReport(embeddedData, embeddedData.report_filename || "report.json");
        } catch (err) {
          console.error("Failed to parse embedded initial report data", err);
        }
      }
    }
  }

  async function fetchAndRenderReport(filename) {
    try {
      const resp = await fetch(filename);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      renderReport(data, filename);
    } catch (err) {
      console.warn("Could not fetch report dynamically, checking embedded fallback", err);
      const embeddedScript = document.getElementById("initial-report-data");
      if (embeddedScript && embeddedScript.textContent.trim()) {
        try {
          const fallbackData = JSON.parse(embeddedScript.textContent);
          renderReport(fallbackData, filename);
        } catch (_) { }
      }
    }
  }

  // Render Full Dashboard
  function renderPartialReviewBanner(data) {
    if (!partialReviewBanner) return;
    const failedFromExecutions = Array.isArray(data?.agent_executions)
      ? data.agent_executions
        .filter(ae => ae && ae.status === "failed")
        .map(ae => ae.name)
        .filter(Boolean)
      : [];
    const failedNames =
      Array.isArray(data?.failed_agent_names) && data.failed_agent_names.length > 0
        ? data.failed_agent_names
        : failedFromExecutions;
    const synthesisFallback = Boolean(data?.synthesis_fallback);
    const isIncomplete = Boolean(
      data?.incomplete_review || failedNames.length > 0 || synthesisFallback
    );

    if (!isIncomplete) {
      partialReviewBanner.classList.add("hidden");
      return;
    }

    const parts = [];
    if (failedNames.length > 0) {
      const noun = failedNames.length === 1 ? "failed agent" : "failed agents";
      parts.push(`${failedNames.length} ${noun}: ${failedNames.join(", ")}`);
    }
    if (synthesisFallback) {
      parts.push("synthesis used deterministic fallback");
    }
    if (partialReviewSummary) {
      partialReviewSummary.textContent =
        parts.length > 0
          ? `${parts.join("; ")}.`
          : "This review completed with warnings; some results may be incomplete.";
    }

    const cmd = data?.recovery_command || "erboard review .";
    if (partialReviewCommand) {
      partialReviewCommand.textContent = cmd;
    }
    if (partialReviewHintNote) {
      partialReviewHintNote.textContent =
        data?.checkpoint_retained === false
          ? "Re-run the command above to run a clean retry, or pass --fresh to start over."
          : "Checkpoint retained — run the command above to retry only the failed steps, or pass --fresh to start over.";
    }
    if (copyRecoveryCmdBtn && !copyRecoveryCmdBtn.dataset.bound) {
      copyRecoveryCmdBtn.dataset.bound = "1";
      copyRecoveryCmdBtn.addEventListener("click", async () => {
        const currentCmd = partialReviewCommand ? partialReviewCommand.textContent : cmd;
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(currentCmd);
            const orig = copyRecoveryCmdBtn.textContent;
            copyRecoveryCmdBtn.textContent = "Copied!";
            setTimeout(() => {
              copyRecoveryCmdBtn.textContent = orig;
            }, 1500);
          }
        } catch (_) { }
      });
    }
    partialReviewBanner.classList.remove("hidden");
  }

  function computeEffectiveDuration(data) {
    if (!data) return null;
    const rawDur = (data.duration_seconds !== null && data.duration_seconds !== undefined)
      ? Number(data.duration_seconds)
      : null;
    const executions = Array.isArray(data.agent_executions) ? data.agent_executions : [];
    let sumAgentDuration = 0;
    executions.forEach(ae => {
      if (!ae) return;
      const st = (ae.status || "").toLowerCase();
      if (typeof ae.duration_seconds === "number" && !isNaN(ae.duration_seconds) && ae.duration_seconds > 0) {
        if (st !== "skipped" || ae.total_tokens > 0) {
          sumAgentDuration += ae.duration_seconds;
        }
      }
    });
    if (rawDur !== null && !isNaN(rawDur) && rawDur >= sumAgentDuration) {
      return rawDur;
    }
    if (sumAgentDuration > 0) {
      return sumAgentDuration;
    }
    return (rawDur !== null && !isNaN(rawDur)) ? rawDur : null;
  }

  function cleanMetaStr(val) {
    if (val === null || val === undefined) return "";
    const s = String(val).trim();
    if (!s || s === "None" || s === "null" || s === "undefined") return "";
    return s;
  }

  function resolveReportProvidersAndModels(data) {
    const providers = [];
    const models = [];
    const addUnique = (arr, val) => {
      const cleaned = cleanMetaStr(val);
      if (cleaned && !arr.includes(cleaned)) arr.push(cleaned);
    };

    if (data && Array.isArray(data.providers)) {
      data.providers.forEach(p => addUnique(providers, p));
    }
    if (data && Array.isArray(data.models)) {
      data.models.forEach(m => addUnique(models, m));
    }

    const executions = (data && Array.isArray(data.agent_executions)) ? data.agent_executions : [];
    if (providers.length === 0 || models.length === 0) {
      executions.forEach(ae => {
        if (!ae || (ae.status || "").toLowerCase() === "skipped") return;
        if (providers.length === 0 || (data && !Array.isArray(data.providers))) {
          addUnique(providers, ae.provider);
        }
        if (models.length === 0 || (data && !Array.isArray(data.models))) {
          addUnique(models, ae.model);
        }
      });
    }

    if (providers.length === 0 && data) {
      addUnique(providers, data.provider || data.metadata?.provider);
    }
    if (models.length === 0 && data) {
      addUnique(models, data.model || data.metadata?.model);
    }
    if (providers.length === 0) {
      providers.push("gemini");
    }
    return { providers, models };
  }

  function resolveFindingProvenance(finding, report) {
    const reportMeta = resolveReportProvidersAndModels(report);
    const hasMultiProviders = reportMeta.providers.length > 1;
    const pairs = [];
    const seenPairs = new Set();
    const models = [];
    const providers = [];

    const addEntry = (prov, mod) => {
      const p = cleanMetaStr(prov);
      const m = cleanMetaStr(mod);
      if (p && !providers.includes(p)) providers.push(p);
      if (m && !models.includes(m)) models.push(m);
      if (m) {
        const key = `${p}::${m}`;
        if (!seenPairs.has(key)) {
          seenPairs.add(key);
          pairs.push({ provider: p, model: m });
        }
      }
    };

    // 1. Direct finding.models / finding.model
    const fModels = Array.isArray(finding?.models)
      ? finding.models.map(cleanMetaStr).filter(Boolean)
      : (cleanMetaStr(finding?.model) ? [cleanMetaStr(finding.model)] : []);
    const fProviders = Array.isArray(finding?.providers)
      ? finding.providers.map(cleanMetaStr).filter(Boolean)
      : (cleanMetaStr(finding?.provider) ? [cleanMetaStr(finding.provider)] : []);

    if (fModels.length > 0) {
      fModels.forEach((m, idx) => {
        const p = fProviders[idx] || (fProviders.length === 1 ? fProviders[0] : "");
        addEntry(p, m);
      });
    }

    // 2. Trace finding_ids / sources / source_agents against report.agent_executions
    if (pairs.length === 0 && report && Array.isArray(report.agent_executions)) {
      const sourceAgents = new Set();
      (finding?.finding_ids || []).forEach(fid => {
        const s = String(fid || "");
        const agent = s.includes(":") ? s.split(":")[0] : s;
        if (agent) sourceAgents.add(agent);
      });
      (finding?.sources || []).forEach(s => {
        const str = String(s || "");
        const agent = str.includes(":") ? str.split(":")[0] : str;
        if (agent) sourceAgents.add(agent);
      });
      (finding?.source_agents || []).forEach(a => {
        if (a) sourceAgents.add(String(a));
      });

      if (sourceAgents.size > 0) {
        report.agent_executions.forEach(ae => {
          if (!ae || (ae.status || "").toLowerCase() === "skipped") return;
          if (sourceAgents.has(ae.name) && cleanMetaStr(ae.model)) {
            addEntry(ae.provider, ae.model);
          }
        });
      }
    }

    // 3. Fallback to single-model report.model only if the entire report used 1 model
    if (pairs.length === 0 && reportMeta.models.length === 1) {
      const singleProv = reportMeta.providers.length === 1 ? reportMeta.providers[0] : "";
      addEntry(singleProv, reportMeta.models[0]);
    }

    return { pairs, models, providers, hasMultiProviders };
  }

  function renderReport(data, filename) {
    if (!data) return;

    // Defensively filter out hiring-signals from agent_executions and findings
    if (Array.isArray(data.agent_executions)) {
      data.agent_executions = data.agent_executions.filter(ae => {
        const n = (ae.name || "").toLowerCase();
        return n !== "hiring-signals" && n !== "portfolio-hiring";
      });
    }
    if (Array.isArray(data.findings)) {
      data.findings = data.findings.filter(f => {
        const c = (f.category || "").toLowerCase();
        return c !== "hiring_signals" && c !== "portfolio_hiring";
      });
    }
    if (data.hiring_signals) {
      delete data.hiring_signals;
    }

    currentReportData = data;
    renderPartialReviewBanner(data);
    currentReportFilename = filename;
    allFindings = data.findings || [];

    // Initialize and sync triage_status across report and localStorage
    allFindings.forEach(f => {
      const jsonStatus = (f.triage_status || "").toUpperCase();
      const validStatuses = ["OPEN", "IN_PROGRESS", "ACKNOWLEDGED", "FALSE_POSITIVE"];
      const localStatus = getFindingTriageStatus(f);
      if (jsonStatus && validStatuses.includes(jsonStatus) && jsonStatus !== "OPEN") {
        f.triage_status = jsonStatus.toLowerCase();
        setFindingTriageStatus(f, jsonStatus);
      } else if (localStatus && localStatus !== "OPEN") {
        f.triage_status = localStatus.toLowerCase();
      } else {
        f.triage_status = (jsonStatus || "open").toLowerCase();
      }
    });

    // Header & Archetype Updates
    const archetype = resolveArchetype(data, cachedManifest);
    const projName = data.repository || (cachedManifest && cachedManifest.project_name) || "engineering-review-board";

    if (projectNameEl) {
      projectNameEl.textContent = projName;
    }
    if (heroReviewTitle) {
      heroReviewTitle.textContent = `${projName} \u2014 ${DEFECT_REVIEW_HERO_TITLE}`;
    }
    if (heroReviewSubtitle) {
      heroReviewSubtitle.textContent = DEFECT_REVIEW_HERO_SUBTITLE;
    }
    if (archetypeBadge) {
      archetypeBadge.textContent = archetype.title;
    }
    if (archetypeBannerTitle) {
      archetypeBannerTitle.textContent = DEFECT_REVIEW_HERO_TITLE;
    }
    if (archetypeBannerSubtitle) {
      archetypeBannerSubtitle.textContent = DEFECT_REVIEW_HERO_SUBTITLE;
    }
    if (focusBadgesContainer) {
      focusBadgesContainer.innerHTML = (archetype.focus_categories || [])
        .map(cat => `<span class="px-2.5 py-1 rounded-full text-xs font-semibold archetype-pill">${escapeHtml(cat)}</span>`)
        .join("");
    }
    document.title = `${projName} \u2014 ${DEFECT_REVIEW_HERO_TITLE}`;

    if (archetype.primary_color) {
      document.documentElement.style.setProperty("--archetype-primary", archetype.primary_color);
    }
    if (archetype.primary_hover) {
      document.documentElement.style.setProperty("--archetype-primary-hover", archetype.primary_hover);
    }
    if (archetype.accent_color) {
      document.documentElement.style.setProperty("--archetype-accent", archetype.accent_color);
    }

    if (projectTypesContainer) {
      projectTypesContainer.innerHTML = "";
      const types = data.project_types || data.detected_project_types || (cachedManifest && cachedManifest.project_types) || ["CLI"];
      types.forEach(t => {
        const pill = document.createElement("span");
        pill.className = "badge badge-archetype";
        pill.textContent = String(t).toUpperCase();
        projectTypesContainer.appendChild(pill);
      });
    }

    // Quality Gate Status Badge
    if (qualityGateBadge) {
      const policy = data.policy;
      if (policy) {
        const passed = policy.passed;
        const threshold = policy.fail_on || "none";
        const matchCount = (policy.matching_finding_ids || []).length;
        if (passed) {
          qualityGateBadge.className = "px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider flex items-center gap-1.5 shadow-sm bg-emerald-100 dark:bg-emerald-950 text-emerald-700 dark:text-emerald-300 border border-emerald-500";
          qualityGateBadge.innerHTML = `<span class="w-2 h-2 rounded-full bg-emerald-500"></span>PASSED <span class="opacity-75 font-normal">(${threshold})</span>`;
        } else {
          qualityGateBadge.className = "px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider flex items-center gap-1.5 shadow-sm bg-rose-100 dark:bg-rose-950 text-rose-700 dark:text-rose-300 border border-rose-500";
          qualityGateBadge.innerHTML = `<span class="w-2 h-2 rounded-full bg-rose-500"></span>FAILED <span class="opacity-75 font-normal">(${matchCount} ${threshold}+)</span>`;
        }
      } else {
        qualityGateBadge.className = "px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider flex items-center gap-1.5 shadow-sm bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300";
        qualityGateBadge.innerHTML = `<span class="w-2 h-2 rounded-full bg-slate-400"></span>NO GATE`;
      }
    }

    // KPI & Telemetry
    const stats = data.statistics || {};
    const consolidated = stats.consolidated_findings !== undefined ? stats.consolidated_findings : allFindings.length;
    const raw = stats.raw_findings !== undefined ? stats.raw_findings : (data.raw_findings || []).length;
    const themesCount = stats.themes !== undefined ? stats.themes : (data.themes || []).length;

    if (statConsolidated) statConsolidated.textContent = consolidated;
    if (statRaw) statRaw.textContent = raw;
    if (statThemes) statThemes.textContent = themesCount;
    if (statActionable) statActionable.textContent = consolidated;

    // Noise filtered percentage
    if (statNoiseFiltered) {
      if (raw > 0 && raw >= consolidated) {
        const filteredCount = raw - consolidated;
        const noisePct = Math.round((filteredCount / raw) * 100);
        statNoiseFiltered.textContent = `${noisePct}%`;
        statNoiseFiltered.title = `${filteredCount} duplicate/overlapping raw observation${filteredCount === 1 ? "" : "s"} filtered (${noisePct}%)`;
      } else {
        statNoiseFiltered.textContent = "0%";
      }
    }

    // Average confidence across findings
    if (statConfidence) {
      let totalConf = 0;
      let confCount = 0;
      allFindings.forEach(f => {
        if (typeof f.confidence === "number" && !isNaN(f.confidence)) {
          totalConf += f.confidence;
          confCount++;
        }
      });
      const avgConf = confCount > 0 ? Math.round((totalConf / confCount) * 100) : 89;
      statConfidence.textContent = `${avgConf}%`;
    }

    // Unique domains / categories count
    if (statDomains) {
      const uniqueDomains = new Set();
      allFindings.forEach(f => {
        if (f.category) {
          uniqueDomains.add(String(f.category).toLowerCase());
        }
      });
      statDomains.textContent = uniqueDomains.size || 0;
      if (uniqueDomains.size > 0) {
        statDomains.title = Array.from(uniqueDomains).join(", ");
      }
    }
    const effectiveDuration = computeEffectiveDuration(data);
    if (statAgents) statAgents.textContent = stats.agents_executed !== undefined ? stats.agents_executed : "N/A";
    if (statDuration) {
      statDuration.textContent = effectiveDuration !== null && effectiveDuration !== undefined
        ? `${Number(effectiveDuration).toFixed(2)}s`
        : "N/A";
    }

    const inTokens = stats.prompt_tokens !== undefined ? stats.prompt_tokens : (data.total_usage && (data.total_usage.input_tokens ?? data.total_usage.prompt_tokens));
    if (statTokensIn) {
      statTokensIn.textContent = (inTokens !== undefined && inTokens !== null) ? Number(inTokens).toLocaleString() : "N/A";
    }

    const outTokens = stats.completion_tokens !== undefined ? stats.completion_tokens : (data.total_usage && (data.total_usage.output_tokens ?? data.total_usage.completion_tokens));
    if (statTokensOut) {
      statTokensOut.textContent = (outTokens !== undefined && outTokens !== null) ? Number(outTokens).toLocaleString() : "N/A";
    }

    const totalTokens = stats.total_tokens !== undefined ? stats.total_tokens : (data.total_usage && data.total_usage.total_tokens);
    if (statTokens) {
      statTokens.textContent = (totalTokens !== undefined && totalTokens !== null) ? Number(totalTokens).toLocaleString() : "N/A";
    }

    const { providers: reportProviders, models: reportModels } = resolveReportProvidersAndModels(data);
    if (statProviderLabel) {
      statProviderLabel.textContent = reportProviders.length > 1 ? "PROVIDERS" : "PROVIDER";
    }
    if (statProvider) {
      const provText = reportProviders.join(", ");
      statProvider.textContent = provText;
      statProvider.title = provText;
    }
    if (statModelLabel) {
      statModelLabel.textContent = reportModels.length > 1 ? "MODELS" : "MODEL";
    }
    if (statModel) {
      const modelText = reportModels.length > 0 ? reportModels.join(", ") : "default";
      statModel.textContent = modelText;
      statModel.title = modelText;
    }

    if (statProfile) {
      statProfile.textContent = data.profile || "auto";
    }

    if (statSpeed) {
      const dur = Number(effectiveDuration);
      const tok = Number(totalTokens);
      const agents = Number(stats.agents_executed);
      if (dur > 0 && tok > 0) {
        const tokPerSec = Math.round(tok / dur);
        statSpeed.textContent = `${tokPerSec.toLocaleString()} tok/s`;
        if (agents > 0) {
          statSpeed.title = `${tokPerSec.toLocaleString()} tokens/sec (${(dur / agents).toFixed(1)}s avg per agent)`;
        }
      } else if (dur > 0 && agents > 0) {
        statSpeed.textContent = `${(dur / agents).toFixed(1)}s / agent`;
      } else {
        statSpeed.textContent = "—";
      }
    }

    // Severity & Priority Distributions
    const sevCounts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
    const prioCounts = { p0: 0, p1: 0, p2: 0, p3: 0 };

    allFindings.forEach(f => {
      const sev = (f.severity || "info").toLowerCase();
      if (sevCounts[sev] !== undefined) sevCounts[sev]++;
      const prio = (f.priority || "p2").toLowerCase();
      if (prioCounts[prio] !== undefined) prioCounts[prio]++;
    });

    if (countCritical) countCritical.textContent = sevCounts.critical;
    if (countHigh) countHigh.textContent = sevCounts.high;
    if (countMedium) countMedium.textContent = sevCounts.medium;
    if (countLow) countLow.textContent = sevCounts.low;
    if (countInfo) countInfo.textContent = sevCounts.info;

    if (countP0) countP0.textContent = prioCounts.p0;
    if (countP1) countP1.textContent = prioCounts.p1;
    if (countP2) countP2.textContent = prioCounts.p2;
    if (countP3) countP3.textContent = prioCounts.p3;

    const totalSev = consolidated || 1;
    if (sevBarCritical) sevBarCritical.style.width = `${(sevCounts.critical / totalSev) * 100}%`;
    if (sevBarHigh) sevBarHigh.style.width = `${(sevCounts.high / totalSev) * 100}%`;
    if (sevBarMedium) sevBarMedium.style.width = `${(sevCounts.medium / totalSev) * 100}%`;
    if (sevBarLow) sevBarLow.style.width = `${(sevCounts.low / totalSev) * 100}%`;
    if (sevBarInfo) sevBarInfo.style.width = `${(sevCounts.info / totalSev) * 100}%`;

    // Executive Summary
    if (executiveSummaryText) {
      executiveSummaryText.textContent = data.executive_summary || data.summary || "No executive summary provided for this review run.";
    }

    // Cross-Cutting Themes (Removed from UI per spec, harmless no-op)
    if (themesSection && themesGrid) {
      renderThemes(data.themes || []);
    }

    // Tech Stack & Target Codebase Snapshot
    renderTechStackSection(data);
    renderRepositoryOverview(data.repository_overview);

    // Engineering Discipline Coverage Scorecard
    renderDisciplineScorecard(data.agent_executions);

    // Agent Execution & Token Telemetry Table
    renderTelemetryTable(data.agent_executions, data.total_usage, effectiveDuration, data.synthesis_usage, data);

    // Findings Filter Setup & Render
    populateCategories();
    populateContributors(data.repository_overview);
    populateCompareSelector();
    if (compareReportSelect && compareReportSelect.value) {
      loadComparisonReport(compareReportSelect.value);
    } else {
      loadComparisonReport("");
    }


    // Footer info
    if (footerReportInfo) {
      const genAt = data.generated_at ? new Date(data.generated_at).toLocaleString() : "Unknown";
      const provLabel = reportProviders.length > 1 ? "Providers" : "Provider";
      const modLabel = reportModels.length > 1 ? "Models" : "Model";
      const modelText = reportModels.length > 0 ? reportModels.join(", ") : "default";
      footerReportInfo.textContent = `File: ${filename} | Generated: ${genAt} | ${provLabel}: ${reportProviders.join(", ")} | ${modLabel}: ${modelText}`;
    }
  }

  const DISCIPLINE_TITLES = {
    "repository-analyst": "Repository Intelligence",
    "architecture": "System Architecture",
    "api-design": "API Design & Contracts",
    "code-quality": "Code Quality & Cleanliness",
    "maintainability": "Maintainability & Modularity",
    "performance": "Runtime Performance",
    "scalability": "Scalability & Concurrency",
    "reliability": "Fault Tolerance & Reliability",
    "distributed-systems": "Distributed Systems",
    "event-driven-systems": "Event-Driven & Messaging",
    "data-architecture": "Data Architecture & Models",
    "caching": "Caching Strategy & Invalidation",
    "security": "Application Security",
    "dependency-security": "Dependency Vulnerabilities",
    "testing": "Testing & Coverage Quality",
    "observability": "Telemetry & Observability",
    "devops": "DevOps & Build Pipelines",
    "production-readiness": "Production Readiness",
    "infrastructure-cost": "Infrastructure & Cloud Cost",
    "documentation": "Technical Documentation",
    "developer-experience": "Developer Experience",
    "product-engineering": "Product & Domain Alignment",
    "frontend-engineering": "Frontend & UI Engineering",
    "ai-llm-engineering": "AI & LLM Integration",
  };

  function formatAgentTitle(name) {
    if (!name) return "Specialist Agent";
    if (DISCIPLINE_TITLES[name]) return DISCIPLINE_TITLES[name];
    return name
      .replace(/[_-]/g, " ")
      .replace(/\b\w/g, c => c.toUpperCase());
  }

  const LANG_EXTENSION_MAP = {
    python: [".py", ".pyi", ".ipynb"],
    py: [".py", ".pyi", ".ipynb"],
    typescript: [".ts", ".tsx", ".mts", ".cts"],
    ts: [".ts", ".tsx", ".mts", ".cts"],
    javascript: [".js", ".jsx", ".mjs", ".cjs"],
    js: [".js", ".jsx", ".mjs", ".cjs"],
    react: [".tsx", ".jsx"],
    fastapi: [".py"],
    django: [".py"],
    flask: [".py"],
    vite: [".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte"],
    shell: [".sh", ".bash", ".zsh"],
    bash: [".sh", ".bash"],
    sh: [".sh"],
    vue: [".vue"],
    svelte: [".svelte"],
    rust: [".rs"],
    go: [".go"],
    golang: [".go"],
    java: [".java"],
    kotlin: [".kt", ".kts"],
    ruby: [".rb"],
    php: [".php"],
    csharp: [".cs"],
    swift: [".swift"],
    html: [".html", ".htm"],
    css: [".css", ".scss", ".sass", ".less"],
    sql: [".sql"],
    docker: ["dockerfile", ".dockerignore"],
  };

  function syncStackFilterPills(currentQuery) {
    const q = (currentQuery || "").trim().toLowerCase();
    document.querySelectorAll(".stack-filter-pill").forEach(p => {
      const pillQuery = (p.getAttribute("data-stack-query") || p.textContent || "").trim().toLowerCase();
      if (q && pillQuery && q === pillQuery) {
        p.classList.add("active");
      } else {
        p.classList.remove("active");
      }
    });
  }

  function handleStackFilterPillClick(pill) {
    const stackQuery = pill.getAttribute("data-stack-query") || pill.textContent.trim();
    const currentVal = (searchInput?.value || "").trim();

    if (currentVal.toLowerCase() === stackQuery.toLowerCase()) {
      if (searchInput) searchInput.value = "";
      syncStackFilterPills("");
      applyFindingsFilter();
    } else {
      if (searchInput) searchInput.value = stackQuery;
      syncStackFilterPills(stackQuery);
      applyFindingsFilter();
      const findingsSection = document.getElementById("findings-explorer-section");
      if (findingsSection) {
        findingsSection.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }
  }

  function renderTechStackSection(report) {
    const container = document.getElementById("hero-tech-stack-grid");
    if (!container) return;

    const overview = (report && report.repository_overview) || {};
    const archetype = resolveArchetype(report, cachedManifest);

    // 1. LANGUAGES
    let languages = overview.languages && overview.languages.length > 0 ? [...overview.languages] : [];
    // 2. FRAMEWORKS & LIBRARIES
    const frameworks = overview.frameworks && overview.frameworks.length > 0 ? [...overview.frameworks] : [];
    // 3. PACKAGE MANAGERS & LOCKFILES
    const packageManagers = overview.package_managers && overview.package_managers.length > 0 ? [...overview.package_managers] : [];
    const lockfiles = [...new Set((overview.lockfiles || []).map(l => String(l).split("/").pop().trim()).filter(Boolean))];
    const hasLockfile = overview.has_lockfile === true || lockfiles.length > 0;
    // 4. TESTS, CI, SCALE & GIT
    const testCount = overview.test_files_count || 0;
    const ciCount = overview.ci_files_count || 0;
    const infraCount = overview.infrastructure_files_count || 0;
    const totalFiles = overview.total_files || 0;
    const totalLines = overview.total_lines || 0;
    const branch = overview.git_branch || "main";
    const commit = overview.git_commit ? overview.git_commit.substring(0, 7) : "";
    const isDirty = overview.git_is_dirty;
    let gitDirtyTag = "";
    if (isDirty === true) {
      gitDirtyTag = " DIRTY";
    } else if (isDirty === false) {
      gitDirtyTag = " CLEAN";
    }
    const gitLabel = commit ? `${branch} @ ${commit}${gitDirtyTag}` : `${branch}${gitDirtyTag}`;

    // 5. ENGINEERING FOCUS
    const focusCategories = archetype.focus_categories || [];

    container.innerHTML = "";

    const currentQuery = (searchInput?.value || "").trim().toLowerCase();

    function createStackPill(text, query) {
      const q = query || text;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "stack-filter-pill";
      if (currentQuery && currentQuery === q.toLowerCase()) {
        btn.classList.add("active");
      }
      btn.setAttribute("data-stack-query", q);
      btn.textContent = text;
      btn.addEventListener("click", () => handleStackFilterPillClick(btn));
      return btn;
    }

    // Row 1: LANGUAGES & FRAMEWORKS
    const row1 = document.createElement("div");
    row1.className = "tech-stack-row";

    // LANGUAGES Group
    const langGroup = document.createElement("div");
    langGroup.className = "tech-stack-group";
    const langTitle = document.createElement("span");
    langTitle.className = "tech-stack-group-title";
    langTitle.textContent = "LANGUAGES";
    langGroup.appendChild(langTitle);

    const langPills = document.createElement("div");
    langPills.className = "tech-stack-pills";
    if (languages.length > 0) {
      languages.forEach(lang => {
        langPills.appendChild(createStackPill(lang));
      });
    } else {
      const mutedPill = document.createElement("span");
      mutedPill.className = "stack-filter-pill muted";
      mutedPill.textContent = "Polyglot / Generic";
      langPills.appendChild(mutedPill);
    }
    langGroup.appendChild(langPills);
    row1.appendChild(langGroup);

    // FRAMEWORKS & LIBRARIES Group
    const fwGroup = document.createElement("div");
    fwGroup.className = "tech-stack-group";
    const fwTitle = document.createElement("span");
    fwTitle.className = "tech-stack-group-title";
    fwTitle.textContent = "FRAMEWORKS & LIBRARIES";
    fwGroup.appendChild(fwTitle);

    const fwPills = document.createElement("div");
    fwPills.className = "tech-stack-pills";
    if (frameworks.length > 0) {
      frameworks.forEach(fw => {
        fwPills.appendChild(createStackPill(fw));
      });
    } else {
      const mutedPill = document.createElement("span");
      mutedPill.className = "stack-filter-pill muted";
      mutedPill.textContent = "Standard Library / Native";
      fwPills.appendChild(mutedPill);
    }
    fwGroup.appendChild(fwPills);
    row1.appendChild(fwGroup);

    container.appendChild(row1);

    // Row 2: PACKAGE MANAGERS & LOCKFILES
    const row2 = document.createElement("div");
    row2.className = "tech-stack-row";

    const scGroup = document.createElement("div");
    scGroup.className = "tech-stack-group";
    const scTitle = document.createElement("span");
    scTitle.className = "tech-stack-group-title";
    scTitle.textContent = "PACKAGE MANAGERS & LOCKFILES";
    scGroup.appendChild(scTitle);

    const scPills = document.createElement("div");
    scPills.className = "tech-stack-pills";
    packageManagers.forEach(pm => {
      const pill = document.createElement("span");
      pill.className = "badge badge-meta";
      pill.textContent = pm;
      scPills.appendChild(pill);
    });

    const lockBadge = document.createElement("span");
    if (hasLockfile) {
      lockBadge.className = "badge badge-lockfile verified";
      const lockList = lockfiles.length > 0 ? lockfiles.join(", ") : "package-lock.json, uv.lock";
      lockBadge.textContent = `✓ Lockfile: ${lockList}`;
    } else {
      lockBadge.className = "badge badge-lockfile missing";
      lockBadge.textContent = "! No Lockfile";
    }
    scPills.appendChild(lockBadge);
    scGroup.appendChild(scPills);
    row2.appendChild(scGroup);

    container.appendChild(row2);

    // Row 3: TESTS, CI, SCALE & GIT
    const row3 = document.createElement("div");
    row3.className = "tech-stack-row";

    const verifGroup = document.createElement("div");
    verifGroup.className = "tech-stack-group";
    const verifTitle = document.createElement("span");
    verifTitle.className = "tech-stack-group-title";
    verifTitle.textContent = "TESTS, CI, SCALE & GIT";
    verifGroup.appendChild(verifTitle);

    const verifPills = document.createElement("div");
    verifPills.className = "tech-stack-pills";

    const testBadge = document.createElement("span");
    testBadge.className = "badge badge-verification";
    testBadge.textContent = `${testCount.toLocaleString()} Test Files`;
    verifPills.appendChild(testBadge);

    const ciBadge = document.createElement("span");
    ciBadge.className = "badge badge-verification";
    ciBadge.textContent = `${ciCount.toLocaleString()} CI Workflows`;
    verifPills.appendChild(ciBadge);

    const infraBadge = document.createElement("span");
    infraBadge.className = "badge badge-verification";
    infraBadge.textContent = `${infraCount.toLocaleString()} Infra Files`;
    verifPills.appendChild(infraBadge);

    const scaleBadge = document.createElement("span");
    scaleBadge.className = "badge badge-verification";
    scaleBadge.textContent = `${totalFiles.toLocaleString()} files (${totalLines.toLocaleString()} LOC)`;
    verifPills.appendChild(scaleBadge);

    const gitBadge = document.createElement("span");
    gitBadge.className = "badge badge-verification font-mono text-[11px]";
    gitBadge.textContent = `Git: ${gitLabel}`;
    verifPills.appendChild(gitBadge);

    verifGroup.appendChild(verifPills);
    row3.appendChild(verifGroup);

    container.appendChild(row3);

    // Row 4: ENGINEERING FOCUS
    const row4 = document.createElement("div");
    row4.className = "tech-stack-row";

    const focusGroup = document.createElement("div");
    focusGroup.className = "tech-stack-group";
    const focusTitle = document.createElement("span");
    focusTitle.className = "tech-stack-group-title";
    focusTitle.textContent = "ENGINEERING FOCUS";
    focusGroup.appendChild(focusTitle);

    const focusPills = document.createElement("div");
    focusPills.className = "tech-stack-pills";
    focusCategories.forEach(focusCat => {
      focusPills.appendChild(createStackPill(focusCat));
    });
    focusGroup.appendChild(focusPills);
    row4.appendChild(focusGroup);

    container.appendChild(row4);
  }

  // 1. Render Repository & Git Fingerprint
  function renderRepositoryOverview(overview) {
    if (!repoFingerprintBar) return;
    if (!overview) {
      repoFingerprintBar.classList.add("hidden");
      return;
    }

    repoFingerprintBar.classList.remove("hidden");

    // Git State: branch + short SHA + dirty status
    if (fingerprintGitBranchCommit) {
      const branch = overview.git_branch || "main";
      const commit = overview.git_commit ? overview.git_commit.substring(0, 7) : "";
      fingerprintGitBranchCommit.textContent = commit ? `${branch} @ ${commit}` : branch;
    }
    if (fingerprintGitDirty && fingerprintGitClean) {
      if (overview.git_is_dirty === true) {
        fingerprintGitDirty.classList.remove("hidden");
        fingerprintGitClean.classList.add("hidden");
      } else if (overview.git_is_dirty === false) {
        fingerprintGitClean.classList.remove("hidden");
        fingerprintGitDirty.classList.add("hidden");
      } else {
        fingerprintGitDirty.classList.add("hidden");
        fingerprintGitClean.classList.add("hidden");
      }
    }

    // Tech Stack Pills: Languages & Frameworks
    if (fingerprintTechStack) {
      fingerprintTechStack.innerHTML = "";
      const langs = overview.languages || [];
      const frameworks = overview.frameworks || [];
      const stackItems = [...langs, ...frameworks];

      if (stackItems.length === 0) {
        stackItems.push("Polyglot / Generic");
      }

      stackItems.forEach(item => {
        const pill = document.createElement("span");
        pill.className = "fingerprint-tech-pill";
        pill.textContent = item;
        fingerprintTechStack.appendChild(pill);
      });
    }

    // Supply Chain Posture: Package Manager & Lockfile
    if (fingerprintLockfileBadge) {
      const lockfiles = [...new Set((overview.lockfiles || []).map(l => String(l).split("/").pop().trim()).filter(Boolean))];
      const hasLock = overview.has_lockfile || lockfiles.length > 0;
      const primaryLock = lockfiles.length > 0 ? lockfiles[0] : "";

      if (hasLock) {
        fingerprintLockfileBadge.className = "fingerprint-lockfile-badge verified";
        fingerprintLockfileBadge.innerHTML = `<span class="lockfile-check">&check;</span> Verified <span class="font-mono text-[11px] opacity-90">(${escapeHtml(primaryLock || "lockfile")})</span>`;
      } else {
        const pkgMgrs = (overview.package_managers || []).join(", ") || "package";
        fingerprintLockfileBadge.className = "fingerprint-lockfile-badge missing";
        fingerprintLockfileBadge.innerHTML = `<span class="lockfile-missing-excl">&excl;</span> No Lockfile <span class="font-mono text-[11px] opacity-90">(${escapeHtml(pkgMgrs)})</span>`;
      }
    }

    // Static Analysis Counts
    if (fingerprintFilesStat) {
      fingerprintFilesStat.textContent = `${(overview.total_files || 0).toLocaleString()} files`;
    }
    if (fingerprintLinesStat) {
      fingerprintLinesStat.textContent = (overview.total_lines || 0).toLocaleString();
    }
    if (fingerprintTestsStat) {
      fingerprintTestsStat.textContent = (overview.test_files_count || 0).toLocaleString();
    }
    if (fingerprintCiStat) {
      const ciCount = (overview.ci_files_count || 0) + (overview.infrastructure_files_count || 0);
      fingerprintCiStat.textContent = ciCount.toLocaleString();
    }
  }

  // 2. Render 24-Discipline Coverage & Health Scorecard
  function renderDisciplineScorecard(agentExecutions) {
    if (!disciplineGrid || !disciplineScorecardSection) return;
    const rawExecutions = agentExecutions || [];

    // Filter out hiring-signals unconditionally in defect review
    const executions = rawExecutions.filter(ae => {
      const name = (ae.name || "").toLowerCase();
      return name !== "hiring-signals" && name !== "portfolio-hiring";
    });

    if (executions.length === 0) {
      disciplineScorecardSection.classList.add("hidden");
      return;
    }
    disciplineScorecardSection.classList.remove("hidden");

    let cleanCount = 0;
    let findingsCount = 0;
    let skippedCount = 0;

    executions.forEach(ae => {
      const st = (ae.status || "").toLowerCase();
      if (st === "clean") cleanCount++;
      else if (st === "findings") findingsCount++;
      else if (st === "skipped") skippedCount++;
    });

    if (scorecardCountAll) scorecardCountAll.textContent = executions.length;
    if (scorecardCountClean) scorecardCountClean.textContent = cleanCount;
    if (scorecardCountFindings) scorecardCountFindings.textContent = findingsCount;
    if (scorecardCountSkipped) scorecardCountSkipped.textContent = skippedCount;
    if (scorecardTotalBadge) scorecardTotalBadge.textContent = `${executions.length} Disciplines`;

    disciplineGrid.innerHTML = "";

    executions.forEach(ae => {
      const st = (ae.status || "").toLowerCase();

      // Active tab filter check
      if (activeScorecardFilter === "CLEAN" && st !== "clean") return;
      if (activeScorecardFilter === "FINDINGS" && st !== "findings") return;
      if (activeScorecardFilter === "SKIPPED" && st !== "skipped") return;

      const card = document.createElement("div");
      const title = formatAgentTitle(ae.name);
      const durationStr = ae.duration_seconds !== null && ae.duration_seconds !== undefined
        ? `${ae.duration_seconds}s`
        : "";

      let statusBadgeHtml = "";
      let statusIconHtml = "";
      let cardClass = "discipline-card card rounded-lg border flex flex-col justify-between ";

      if (st === "clean") {
        cardClass += "discipline-card-clean border-emerald-500/50";
        statusIconHtml = `<span class="discipline-card-icon bg-emerald-100 dark:bg-emerald-950 text-emerald-600 dark:text-emerald-400">&check;</span>`;
        statusBadgeHtml = `<span class="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-emerald-100 dark:bg-emerald-950 text-emerald-700 dark:text-emerald-300">Clean</span>`;
      } else if (st === "findings") {
        cardClass += "discipline-card-findings border-amber-500/60";
        statusIconHtml = `<span class="discipline-card-icon bg-amber-100 dark:bg-amber-950 text-amber-600 dark:text-amber-400">&excl;</span>`;
        statusBadgeHtml = `<span class="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300">${ae.findings_count} ${ae.findings_count === 1 ? "Issue" : "Issues"}</span>`;
      } else if (st === "failed") {
        cardClass += "discipline-card-failed border-rose-500/50";
        statusIconHtml = `<span class="discipline-card-icon bg-rose-100 dark:bg-rose-950 text-rose-600 dark:text-rose-400">&times;</span>`;
        statusBadgeHtml = `<span class="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-rose-100 dark:bg-rose-950 text-rose-700 dark:text-rose-300">Failed</span>`;
      } else {
        cardClass += "discipline-card-skipped border-slate-300 dark:border-slate-700";
        statusIconHtml = `<span class="discipline-card-icon bg-slate-200 dark:bg-slate-800 text-slate-500">&mdash;</span>`;
        statusBadgeHtml = `<span class="px-2 py-0.5 rounded text-[10px] font-medium bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400">Skipped</span>`;
      }

      card.className = cardClass;
      card.setAttribute("data-agent-name", ae.name);
      card.setAttribute("data-agent-status", st);

      const topRow = `
        <div class="discipline-card-top flex items-center justify-between mb-0.5">
          ${statusIconHtml}
          ${statusBadgeHtml}
        </div>
      `;

      const bodyContent = `
        <div class="discipline-card-body flex-1 py-0.5">
          <h4 class="discipline-card-title text-xs sm:text-sm font-bold text-slate-900 dark:text-slate-100 leading-snug break-words m-0" title="${escapeHtml(title)}">
            <span class="text-[11px] font-semibold text-slate-500 dark:text-slate-400">Discipline: </span>${escapeHtml(title)}
          </h4>
          <div class="discipline-card-agent text-[11px] text-slate-500 dark:text-slate-400 m-0">
            <span class="font-medium text-slate-500 dark:text-slate-400">Agent: </span><span class="font-mono text-slate-700 dark:text-slate-300">${escapeHtml(ae.name)}</span>
          </div>
        </div>
      `;

      let bottomRow = `<div class="discipline-card-bottom text-xs text-slate-500 dark:text-slate-400">`;
      if (durationStr) {
        bottomRow += `<span class="font-mono text-slate-700 dark:text-slate-300 font-medium">${durationStr}</span>`;
      } else {
        bottomRow += `<span>Not executed</span>`;
      }

      if (st === "findings") {
        bottomRow += `<span class="font-semibold text-amber-600 dark:text-amber-400 hover:underline">View Findings &rarr;</span>`;
      } else if (st === "clean") {
        bottomRow += `<span class="text-emerald-600 dark:text-emerald-400 font-medium">Passed &check;</span>`;
      } else if (st === "failed") {
        const errorMsg = ae.error || "Agent execution failed with an unspecified error.";
        const metaInfo = resolveReportProvidersAndModels(currentReportData);
        const aeProv = cleanMetaStr(ae.provider) || (metaInfo.providers.length === 1 ? metaInfo.providers[0] : "");
        const aeMod = cleanMetaStr(ae.model) || (metaInfo.models.length === 1 ? metaInfo.models[0] : "");
        bottomRow += `
          <button
            type="button"
            class="status-message-btn scorecard-msg-btn"
            data-agent-name="${escapeHtml(ae.name || '')}"
            data-discipline-name="${escapeHtml(title)}"
            data-agent-status="${escapeHtml(ae.status || 'failed')}"
            data-agent-duration="${escapeHtml(durationStr)}"
            data-agent-provider="${escapeHtml(aeProv)}"
            data-agent-model="${escapeHtml(aeMod)}"
            data-status-message="${escapeHtml(errorMsg)}"
            title="Click to view full error message"
            aria-label="View error message for ${escapeHtml(ae.name || '')}"
          >
            <span class="status-message-icon" aria-hidden="true">⚠</span>
            <span>View Error</span>
          </button>
        `;
      } else {
        bottomRow += `<span class="opacity-75">Out of scope</span>`;
      }
      bottomRow += `</div>`;

      card.innerHTML = topRow + bodyContent + bottomRow;

      // Click handler: if findings, filter the Findings Explorer to this category/agent!
      if (st === "findings") {
        card.setAttribute("role", "button");
        card.setAttribute("tabindex", "0");
        card.title = `Click to filter Findings Explorer for ${title}`;
        card.addEventListener("click", () => {
          filterFindingsByAgent(ae.name, ae.group);
        });
        card.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            filterFindingsByAgent(ae.name, ae.group);
          }
        });
      }

      disciplineGrid.appendChild(card);
    });
  }

  function filterFindingsByAgent(agentName, agentGroup) {
    if (!categoryFilter) return;

    // 1. Try matching category dropdown
    let matchedCat = null;
    const catOptions = Array.from(categoryFilter.options).map(o => o.value);
    const candidates = [
      agentName,
      agentName.replace(/-/g, "_"),
      agentName.replace(/_/g, "-"),
      agentGroup,
      (agentGroup || "").replace(/-/g, "_"),
    ].filter(Boolean);

    for (const c of candidates) {
      const match = catOptions.find(opt => opt.toLowerCase() === c.toLowerCase());
      if (match) {
        matchedCat = match;
        break;
      }
    }

    if (matchedCat) {
      categoryFilter.value = matchedCat;
      if (searchInput) searchInput.value = "";
    } else {
      categoryFilter.value = "ALL";
      if (searchInput) searchInput.value = agentName;
    }

    activeThemeFilter = null;
    applyFindingsFilter();

    const findingsEl = document.getElementById("findings-container");
    if (findingsEl) {
      findingsEl.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  // 3. Render Agent Execution & Cost Telemetry Table
  function renderTelemetryTable(agentExecutions, totalUsage, durationSeconds, synthesisUsage, reportData) {
    if (!telemetryTableBody || !telemetryPanelSection) return;
    const executions = (agentExecutions || []).filter(
      ae => (ae.status || "").toLowerCase() !== "skipped" || ae.duration_seconds !== null || ae.total_tokens > 0
    );

    if (executions.length === 0) {
      telemetryPanelSection.classList.add("hidden");
      return;
    }
    telemetryPanelSection.classList.remove("hidden");

    const maxDuration = Math.max(...executions.map(e => e.duration_seconds || 0), 0.1);
    const activeReport = reportData || currentReportData;
    const reportMeta = resolveReportProvidersAndModels(activeReport);
    const hasMultiProviders = reportMeta.providers.length > 1;
    const singleReportModel = reportMeta.models.length === 1 ? reportMeta.models[0] : "";
    const singleReportProvider = reportMeta.providers.length === 1 ? reportMeta.providers[0] : "";

    telemetryTableBody.innerHTML = "";

    let totalDurationSum = 0;
    let totalInSum = 0;
    let totalOutSum = 0;
    let totalTokSum = 0;

    executions.forEach(ae => {
      const tr = document.createElement("tr");
      tr.className = "telemetry-row transition-colors";

      const st = (ae.status || "").toLowerCase();
      const title = formatAgentTitle(ae.name);
      const dur = ae.duration_seconds !== null && ae.duration_seconds !== undefined ? ae.duration_seconds : 0;
      totalDurationSum += dur;
      totalInSum += ae.input_tokens || 0;
      totalOutSum += ae.output_tokens || 0;
      totalTokSum += ae.total_tokens || 0;

      const aeProvider = cleanMetaStr(ae.provider) || (st !== "skipped" ? singleReportProvider : "");
      const aeModel = cleanMetaStr(ae.model) || (st !== "skipped" ? singleReportModel : "");
      const modelDisplay = (hasMultiProviders && aeProvider && aeModel)
        ? `${aeProvider} / ${aeModel}`
        : aeModel;
      const modelTooltip = (aeProvider || aeModel)
        ? `Provider: ${aeProvider || "unknown"} · Model: ${aeModel || "default"}`
        : "";
      const modelLineHtml = modelDisplay
        ? `<div class="telemetry-model-name" title="${escapeHtml(modelTooltip)}">${escapeHtml(modelDisplay)}</div>`
        : (st === "skipped" ? "" : `<div class="telemetry-model-name">&mdash;</div>`);

      const barPct = Math.max(3, Math.min(100, Math.round((dur / maxDuration) * 100)));
      const isOutlier = dur >= 20.0;
      const barColorClass = isOutlier ? "duration-bar-outlier" : "duration-bar-normal";

      let statusBadge = "";
      const durLabel = ae.duration_seconds != null ? `${ae.duration_seconds.toFixed(2)}s` : "";
      if (st === "failed") {
        const errorMsg = ae.error || "Agent execution failed with an unspecified error.";
        statusBadge = `
          <div class="status-cell-wrapper">
            <span class="status-pill status-failed">Failed</span>
            <button
              type="button"
              class="status-message-btn"
              data-agent-name="${escapeHtml(ae.name || '')}"
              data-discipline-name="${escapeHtml(title)}"
              data-agent-status="${escapeHtml(ae.status || 'failed')}"
              data-agent-duration="${escapeHtml(durLabel)}"
              data-agent-provider="${escapeHtml(aeProvider)}"
              data-agent-model="${escapeHtml(aeModel)}"
              data-status-message="${escapeHtml(errorMsg)}"
              title="Click to view full error message"
              aria-label="View error message for ${escapeHtml(ae.name || '')}"
            >
              <span class="status-message-icon" aria-hidden="true">💬</span>
              <span>Message</span>
            </button>
          </div>
        `;
      } else if (ae.error) {
        const baseBadge = st === "clean"
          ? `<span class="status-pill status-clean">Clean</span>`
          : st === "findings"
            ? `<span class="status-pill status-findings">Findings</span>`
            : `<span class="status-pill status-skipped">Skipped</span>`;
        statusBadge = `
          <div class="status-cell-wrapper">
            ${baseBadge}
            <button
              type="button"
              class="status-message-btn"
              data-agent-name="${escapeHtml(ae.name || '')}"
              data-discipline-name="${escapeHtml(title)}"
              data-agent-status="${escapeHtml(ae.status || '')}"
              data-agent-duration="${escapeHtml(durLabel)}"
              data-agent-provider="${escapeHtml(aeProvider)}"
              data-agent-model="${escapeHtml(aeModel)}"
              data-status-message="${escapeHtml(ae.error)}"
              title="Click to view full error message"
              aria-label="View error message for ${escapeHtml(ae.name || '')}"
            >
              <span class="status-message-icon" aria-hidden="true">💬</span>
              <span>Message</span>
            </button>
          </div>
        `;
      } else if (st === "clean") {
        statusBadge = `<span class="status-pill status-clean">Clean</span>`;
      } else if (st === "findings") {
        statusBadge = `<span class="status-pill status-findings">Findings</span>`;
      } else {
        statusBadge = `<span class="status-pill status-skipped">Skipped</span>`;
      }

      tr.innerHTML = `
        <td class="py-2.5 px-3">
          <div class="font-sans font-semibold text-slate-900 dark:text-slate-100">${escapeHtml(title)}</div>
          <div class="text-[11px] font-mono text-slate-500 dark:text-slate-400">${escapeHtml(ae.name)}</div>
        </td>
        <td class="py-2.5 px-3">
          <div class="telemetry-model-status-cell">
            ${modelLineHtml}
            ${statusBadge}
          </div>
        </td>
        <td class="py-2.5 px-3 text-center">
          <span class="px-2 py-0.5 rounded-full ${ae.findings_count > 0 ? 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 font-bold' : 'text-slate-400'}">
            ${ae.findings_count}
          </span>
        </td>
        <td class="py-2.5 px-3">
          <div class="flex items-center gap-2">
            <span class="w-12 text-slate-700 dark:text-slate-300 text-right shrink-0">${dur.toFixed(2)}s</span>
            <div class="flex-1 h-2 bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden max-w-[120px]">
              <div class="h-full rounded-full transition-all duration-300 ${barColorClass}" style="width: ${barPct}%"></div>
            </div>
            ${isOutlier ? '<span class="text-[10px] px-1.5 py-0.2 rounded font-bold uppercase bg-rose-100 dark:bg-rose-950 text-rose-700 dark:text-rose-300 shrink-0" title="High latency outlier (e.g. rate limit backoff)">outlier</span>' : ''}
          </div>
        </td>
        <td class="py-2.5 px-3 text-right text-slate-600 dark:text-slate-400">${(ae.input_tokens || 0).toLocaleString()}</td>
        <td class="py-2.5 px-3 text-right text-slate-600 dark:text-slate-400">${(ae.output_tokens || 0).toLocaleString()}</td>
        <td class="py-2.5 px-3 text-right font-bold text-slate-800 dark:text-slate-200">${(ae.total_tokens || 0).toLocaleString()}</td>
      `;

      telemetryTableBody.appendChild(tr);
    });

    // Synthesis row if available
    if (synthesisUsage && synthesisUsage.total_tokens > 0) {
      const synTr = document.createElement("tr");
      synTr.className = "telemetry-row transition-colors bg-indigo-50/40 dark:bg-indigo-950/20";
      const synProv = cleanMetaStr(activeReport?.synthesis_provider) || cleanMetaStr(activeReport?.provider) || singleReportProvider;
      const synModel = cleanMetaStr(activeReport?.synthesis_model) || cleanMetaStr(activeReport?.model) || singleReportModel;
      const synDisplay = (hasMultiProviders && synProv && synModel)
        ? `${synProv} / ${synModel}`
        : synModel;
      const synTitle = (synProv || synModel)
        ? `Provider: ${synProv || "unknown"} · Model: ${synModel || "default"}`
        : "";
      const synModelHtml = synDisplay
        ? `<div class="telemetry-model-name" title="${escapeHtml(synTitle)}">${escapeHtml(synDisplay)}</div>`
        : "";
      synTr.innerHTML = `
        <td class="py-2.5 px-3">
          <div class="font-sans font-semibold text-indigo-900 dark:text-indigo-200">Consolidation &amp; Synthesis</div>
          <div class="text-[11px] font-mono text-indigo-500 dark:text-indigo-400">synthesis-deduplication</div>
        </td>
        <td class="py-2.5 px-3">
          <div class="telemetry-model-status-cell">
            ${synModelHtml}
            <span class="px-2 py-0.5 rounded text-[11px] font-semibold bg-indigo-100 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300">Synthesized</span>
          </div>
        </td>
        <td class="py-2.5 px-3 text-center">&mdash;</td>
        <td class="py-2.5 px-3 text-slate-500 dark:text-slate-400">&mdash;</td>
        <td class="py-2.5 px-3 text-right text-slate-600 dark:text-slate-400">${(synthesisUsage.input_tokens || 0).toLocaleString()}</td>
        <td class="py-2.5 px-3 text-right text-slate-600 dark:text-slate-400">${(synthesisUsage.output_tokens || 0).toLocaleString()}</td>
        <td class="py-2.5 px-3 text-right font-bold text-indigo-700 dark:text-indigo-300">${(synthesisUsage.total_tokens || 0).toLocaleString()}</td>
      `;
      telemetryTableBody.appendChild(synTr);

      totalInSum += synthesisUsage.input_tokens || 0;
      totalOutSum += synthesisUsage.output_tokens || 0;
      totalTokSum += synthesisUsage.total_tokens || 0;
    }

    // Render footer totals
    if (telemetryTableFoot) {
      const finalDuration = (durationSeconds !== null && durationSeconds !== undefined && durationSeconds >= totalDurationSum)
        ? durationSeconds
        : (totalDurationSum > 0 ? totalDurationSum : (durationSeconds ?? 0));
      const finalTokIn = (totalUsage && totalUsage.input_tokens) ? totalUsage.input_tokens : totalInSum;
      const finalTokOut = (totalUsage && totalUsage.output_tokens) ? totalUsage.output_tokens : totalOutSum;
      const finalTokTot = (totalUsage && totalUsage.total_tokens) ? totalUsage.total_tokens : totalTokSum;

      telemetryTableFoot.innerHTML = `
        <tr>
          <td class="py-3 px-3 font-sans" colspan="3">Aggregate Telemetry &amp; Resource Consumption</td>
          <td class="py-3 px-3 font-bold text-slate-900 dark:text-slate-100">${Number(finalDuration).toFixed(2)}s wall-clock</td>
          <td class="py-3 px-3 text-right text-slate-700 dark:text-slate-300 font-mono">${finalTokIn.toLocaleString()}</td>
          <td class="py-3 px-3 text-right text-slate-700 dark:text-slate-300 font-mono">${finalTokOut.toLocaleString()}</td>
          <td class="py-3 px-3 text-right text-indigo-600 dark:text-indigo-400 font-bold font-mono">${finalTokTot.toLocaleString()}</td>
        </tr>
      `;
    }
  }



  // Bidirectional Finding Resolution for Themes
  function findFindingsForTheme(theme, findings) {
    const themeFids = new Set(theme.finding_ids || []);
    return (findings || []).filter(f => {
      if (f.id && themeFids.has(f.id)) return true;
      if (f.matched_themes && f.matched_themes.includes(theme.title)) return true;
      if (f.finding_ids && f.finding_ids.some(fid => themeFids.has(fid))) return true;
      return false;
    });
  }

  // Resolve effective contributors with deterministic fallback to repository overview
  function getEffectiveContributorsForFinding(finding, report) {
    if (!finding) return [];
    if (Array.isArray(finding.contributors) && finding.contributors.length > 0) {
      return finding.contributors;
    }
    if (Array.isArray(finding.evidence_details) && finding.evidence_details.length > 0) {
      const aggMap = new Map();
      finding.evidence_details.forEach(ed => {
        if (Array.isArray(ed.contributors)) {
          ed.contributors.forEach(c => {
            if (!c || !c.name) return;
            const existing = aggMap.get(c.name);
            if (!existing) {
              aggMap.set(c.name, { ...c });
            } else {
              existing.lines_owned = (existing.lines_owned || 0) + (c.lines_owned || 0);
              existing.commit_count = Math.max(existing.commit_count || 1, c.commit_count || 1);
              if (c.ownership_percentage) {
                existing.ownership_percentage = Math.max(existing.ownership_percentage || 0, c.ownership_percentage);
              }
            }
          });
        }
      });
      if (aggMap.size > 0) {
        return Array.from(aggMap.values());
      }
    }
    if (finding.primary_contributor) {
      return [{
        name: finding.primary_contributor,
        ownership_percentage: 100,
        commit_count: 1,
      }];
    }
    const r = report || currentReportData;
    const repoContribs = r?.repository_overview?.contributors;
    if (Array.isArray(repoContribs) && repoContribs.length > 0) {
      return repoContribs.map(c => ({
        name: c.name,
        email: c.email || "",
        ownership_percentage: c.commit_percentage ?? 100,
        commit_count: c.commits_count ?? 1,
        latest_commit_sha: c.latest_commit_sha || "",
        latest_commit_date: c.latest_commit_date || "",
      }));
    }
    return [];
  }

  // Developer Triage Markdown & AI Prompt Generators
  function generateIssueMarkdown(finding) {
    const sev = (finding.severity || "MEDIUM").toUpperCase();
    const prio = (finding.priority || "P2").toUpperCase();
    const id = finding.id || (finding.finding_ids && finding.finding_ids[0]) || "";
    const idSuffix = id ? ` (\`${id}\`)` : "";
    const cat = finding.category || "general";
    const conf = Math.round(Number(finding.confidence ?? 1.0) * 100);
    const agents = (finding.source_agents && finding.source_agents.length > 0)
      ? finding.source_agents.map(a => `\`${a}\``).join(", ")
      : (finding.finding_ids || []).map(f => `\`${f}\``).join(", ");

    const locations = (finding.evidence_details && finding.evidence_details.length > 0)
      ? finding.evidence_details.map(ed => `\`${ed.location || ed.path || ed.evidence_id}\``).join(", ")
      : (finding.evidence && finding.evidence.length > 0)
        ? finding.evidence.map(e => `\`${e}\``).join(", ")
        : "None specified";

    let contribStr = "";
    const effContribs = getEffectiveContributorsForFinding(finding, currentReportData);
    if (effContribs.length > 0) {
      contribStr = effContribs.map(c => {
        const pct = c.ownership_percentage !== undefined ? ` (${c.ownership_percentage}%)` : "";
        const sha = c.latest_commit_sha ? ` [commit ${c.latest_commit_sha}]` : "";
        return `${c.name}${pct}${sha}`;
      }).join(", ");
    } else if (finding.primary_contributor) {
      contribStr = finding.primary_contributor;
    }

    const summary = finding.summary || finding.description || "No summary provided.";
    const impact = finding.impact || "No impact details provided.";
    const rec = finding.recommendation || "No recommendation provided.";

    const headerLines = [
      `### [${sev} | ${prio}] ${finding.title}${idSuffix}`,
      `- **Category:** \`${cat}\` | **Confidence:** ${conf}%${agents ? ` | **Corroborated by:** ${agents}` : ""}`,
      `- **Locations:** ${locations}`,
    ];
    if (contribStr) {
      headerLines.push(`- **Attributed Contributors:** ${contribStr}`);
    }

    return [
      ...headerLines,
      "",
      "**Summary**",
      summary,
      "",
      "**Engineering Impact**",
      impact,
      "",
      "**Recommended Remediation**",
      rec,
    ].join("\n");
  }

  function generateAiFixPrompt(finding) {
    const sev = (finding.severity || "medium").toLowerCase();
    const prio = (finding.priority || "p2").toLowerCase();
    const cat = finding.category || "general";
    const title = finding.title || "Untitled Finding";

    const locLines = [];
    if (finding.evidence_details && finding.evidence_details.length > 0) {
      finding.evidence_details.forEach(ed => {
        locLines.push(`- ${ed.location || ed.path || ed.evidence_id}`);
      });
    } else if (finding.evidence && finding.evidence.length > 0) {
      finding.evidence.forEach(e => {
        locLines.push(`- ${e}`);
      });
    }

    const excerpts = [];
    if (finding.evidence_details && finding.evidence_details.length > 0) {
      finding.evidence_details.forEach(ed => {
        if (ed.excerpt && ed.excerpt.trim()) {
          const loc = ed.location || ed.path || "";
          const startLine = ed.line_start || 1;
          const numberedLines = ed.excerpt.split("\n").map((line, idx) => {
            const lineNum = startLine + idx;
            return `${String(lineNum).padStart(4, " ")} | ${line}`;
          }).join("\n");
          excerpts.push(`File: ${loc}\n\`\`\`\n${numberedLines}\n\`\`\``);
        }
      });
    }

    const summary = finding.summary || finding.description || "";
    const impact = finding.impact || "";
    const rec = finding.recommendation || "";

    const parts = [
      `Fix the following ${sev} defect identified by the ERBoard:`,
      "",
      `**Title:** ${title}`,
      `**Category:** ${cat} | **Severity:** ${sev} | **Priority:** ${prio}`,
    ];

    let contribStr = "";
    const effContribs = getEffectiveContributorsForFinding(finding, currentReportData);
    if (effContribs.length > 0) {
      contribStr = effContribs.map(c => {
        const pct = c.ownership_percentage !== undefined ? ` (${c.ownership_percentage}%)` : "";
        return `${c.name}${pct}`;
      }).join(", ");
    } else if (finding.primary_contributor) {
      contribStr = finding.primary_contributor;
    }
    if (contribStr) {
      parts.push(`**Authors/Contributors:** ${contribStr}`);
    }

    if (locLines.length > 0) {
      parts.push("", "**Target Files & Locations:**", ...locLines);
    }

    if (excerpts.length > 0) {
      parts.push("", "**Code Evidence:**", excerpts.join("\n\n"));
    }

    if (summary) {
      parts.push("", "**Defect Summary:**", summary);
    }

    if (impact) {
      parts.push("", "**Engineering Impact:**", impact);
    }

    if (rec) {
      parts.push("", "**Required Remediation:**", rec);
    }

    parts.push("", "Please review the code at the specified locations and provide the exact patch or refactored implementation resolving the issue.");
    return parts.join("\n");
  }

  // Render Theme Cards & Clickable Chips
  function renderThemes(themes) {
    allThemes = themes || [];
    if (!themesGrid || !themesSection) return;
    themesGrid.innerHTML = "";
    if (themes.length === 0) {
      themesSection.classList.add("hidden");
      return;
    }
    themesSection.classList.remove("hidden");

    themes.forEach(theme => {
      const card = document.createElement("div");
      card.className = "theme-card card p-5 rounded-xl border border-slate-200 dark:border-slate-800 space-y-3.5";

      const matchedFindings = findFindingsForTheme(theme, allFindings);

      // Header: Title + Count Badge
      const header = document.createElement("div");
      header.className = "flex items-start justify-between gap-3 flex-wrap";

      const title = document.createElement("h3");
      title.className = "text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2";
      title.innerHTML = `<span class="w-2 h-2 rounded-full" style="background-color: var(--archetype-primary)"></span>${escapeHtml(theme.title || "Architectural Theme")}`;
      header.appendChild(title);

      const countBadge = document.createElement("span");
      countBadge.className = "theme-count-pill text-xs font-semibold px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 shrink-0";
      countBadge.textContent = `${matchedFindings.length} ${matchedFindings.length === 1 ? "finding" : "findings"}`;
      header.appendChild(countBadge);

      card.appendChild(header);

      // Description
      const descText = theme.description || theme.summary || theme.narrative || "";
      if (descText) {
        const desc = document.createElement("p");
        desc.className = "text-sm text-slate-600 dark:text-slate-300 leading-relaxed";
        desc.textContent = descText;
        card.appendChild(desc);
      }

      // Interactive Finding Pills
      if (matchedFindings.length > 0) {
        const pillsContainer = document.createElement("div");
        pillsContainer.className = "pt-1 flex items-center gap-1.5 flex-wrap";

        const label = document.createElement("span");
        label.className = "text-xs font-semibold uppercase tracking-wider text-slate-400 mr-1";
        label.textContent = "Findings:";
        pillsContainer.appendChild(label);

        matchedFindings.forEach(f => {
          const pill = document.createElement("button");
          pill.type = "button";
          pill.className = "theme-finding-pill";

          const sev = (f.severity || "info").toLowerCase();
          let dotColor = "#94a3b8";
          if (sev === "critical") dotColor = "#ef4444";
          else if (sev === "high") dotColor = "#f97316";
          else if (sev === "medium") dotColor = "#f59e0b";
          else if (sev === "low") dotColor = "#3b82f6";

          const idDisplay = f.id || (f.finding_ids && f.finding_ids[0]) || "finding";
          let titleDisplay = f.title || "";
          if (titleDisplay.length > 32) {
            titleDisplay = titleDisplay.substring(0, 32) + "...";
          }

          pill.innerHTML = `<span class="theme-sev-dot" style="background-color: ${dotColor}"></span><span class="font-mono font-bold">${escapeHtml(idDisplay)}</span><span class="text-slate-500 dark:text-slate-400">&bull;</span><span>${escapeHtml(titleDisplay)}</span>`;
          pill.title = `${idDisplay} [${sev.toUpperCase()}]: ${f.title} (Click to scroll)`;
          pill.addEventListener("click", () => jumpToFinding(f.id || (f.finding_ids && f.finding_ids[0])));
          pillsContainer.appendChild(pill);
        });
        card.appendChild(pillsContainer);
      } else if (theme.finding_ids && theme.finding_ids.length > 0) {
        const chipsContainer = document.createElement("div");
        chipsContainer.className = "pt-1 flex items-center gap-1.5 flex-wrap";

        const label = document.createElement("span");
        label.className = "text-xs font-semibold uppercase tracking-wider text-slate-400 mr-1";
        label.textContent = "Findings:";
        chipsContainer.appendChild(label);

        theme.finding_ids.forEach(fid => {
          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = "finding-chip";
          chip.textContent = fid;
          chip.setAttribute("data-finding-id", fid);
          chip.addEventListener("click", () => jumpToFinding(fid));
          chipsContainer.appendChild(chip);
        });
        card.appendChild(chipsContainer);
      }

      // Filter by this Theme button
      const actionsRow = document.createElement("div");
      actionsRow.className = "pt-2 flex items-center justify-between border-t border-slate-100 dark:border-slate-800/80";

      const filterBtn = document.createElement("button");
      filterBtn.type = "button";
      const isCurrentThemeActive = activeThemeFilter === theme.title;
      filterBtn.className = `theme-filter-btn ${isCurrentThemeActive ? "active-theme-btn" : ""}`;
      filterBtn.innerHTML = `
        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 4a1 1 0 011-1h16a1 1 0 011 1v2.586a1 1 0 01-.293.707l-6.414 6.414a1 1 0 00-.293.707V17l-4 4v-6.586a1 1 0 00-.293-.707L3.293 7.293A1 1 0 013 6.586V4z"></path></svg>
        <span>${isCurrentThemeActive ? "Active Theme Filter (Click to Clear)" : "Filter by this Theme"}</span>
      `;
      filterBtn.addEventListener("click", () => {
        if (activeThemeFilter === theme.title) {
          activeThemeFilter = null;
        } else {
          activeThemeFilter = theme.title;
        }
        applyFindingsFilter();
        renderThemes(allThemes);
        const container = document.getElementById("findings-container");
        if (container) {
          container.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
      actionsRow.appendChild(filterBtn);
      card.appendChild(actionsRow);

      themesGrid.appendChild(card);
    });
  }

  // Jump from Theme Chip to Finding Card
  function jumpToFinding(fid) {
    if (!fid) return;

    // Reset filters so the finding isn't hidden
    if (activeThemeFilter) {
      activeThemeFilter = null;
      if (activeThemeBanner) activeThemeBanner.classList.add("hidden");
      renderThemes(allThemes);
    }
    if (searchInput) searchInput.value = "";
    if (severityFilter) severityFilter.value = "ALL";
    if (priorityFilter) priorityFilter.value = "ALL";
    if (categoryFilter) categoryFilter.value = "ALL";
    applyFindingsFilter();

    setTimeout(() => {
      const escapedFid = CSS.escape(fid);
      const target = document.getElementById(`finding-${escapedFid}`)
        || document.querySelector(`[data-finding-id~="${escapedFid}"]`)
        || document.querySelector(`[data-finding-id*="${escapedFid}"]`);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        target.classList.add("highlight-pulse");
        setTimeout(() => target.classList.remove("highlight-pulse"), 2500);
      }
    }, 50);
  }

  // Category Filter Populator
  function populateCategories() {
    if (!categoryFilter) return;
    const previous = categoryFilter.value;
    categoryFilter.innerHTML = '<option value="ALL">All Categories</option>';
    const categories = new Set();
    allFindings.forEach(f => {
      if (f.category) {
        categories.add(String(f.category));
      }
    });

    Array.from(categories).sort().forEach(cat => {
      const opt = document.createElement("option");
      opt.value = cat;
      opt.textContent = cat.replace(/[_-]/g, " ").replace(/\b\w/g, l => l.toUpperCase());
      categoryFilter.appendChild(opt);
    });

    if (categories.has(previous)) {
      categoryFilter.value = previous;
    }
  }

  // Contributor Combobox UI Helpers
  function updateContributorComboboxUI() {
    if (contributorDropdownLabel) {
      if (selectedContributors.size === 0) {
        contributorDropdownLabel.textContent = "All Contributors";
      } else if (selectedContributors.size === 1) {
        contributorDropdownLabel.textContent = `👤 ${Array.from(selectedContributors)[0]}`;
      } else {
        contributorDropdownLabel.textContent = `👤 ${selectedContributors.size} Contributors Selected`;
      }
    }
    if (contributorDropdownClearBtn) {
      contributorDropdownClearBtn.classList.toggle("hidden", selectedContributors.size === 0);
    }
    if (contributorSelectedCount) {
      contributorSelectedCount.textContent = `${selectedContributors.size} selected`;
    }

    if (contributorOptionsList) {
      contributorOptionsList.querySelectorAll(".contributor-checkbox").forEach(cb => {
        const name = cb.getAttribute("data-name");
        cb.checked = selectedContributors.has(name);
        const optRow = cb.closest(".multiselect-option");
        if (optRow) {
          optRow.classList.toggle("selected", selectedContributors.has(name));
        }
      });
    }

    if (contributorFilter) {
      if (selectedContributors.size === 0) {
        contributorFilter.value = "all";
      } else {
        Array.from(contributorFilter.options).forEach(opt => {
          opt.selected = selectedContributors.has(opt.value);
        });
      }
    }
  }

  function selectSingleContributor(name) {
    selectedContributors.clear();
    if (name && name !== "all") {
      selectedContributors.add(name);
    }
    updateContributorComboboxUI();
    applyFindingsFilter();
    const section = document.getElementById("findings-explorer-section");
    if (section) section.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // Contributor Filter Populator
  function populateContributors(overview) {
    if (!contributorFilter) return;
    const previous = contributorFilter.value;
    contributorFilter.innerHTML = '<option value="all">All Contributors</option>';

    if (contributorOptionsList) {
      contributorOptionsList.innerHTML = "";
    }

    const repoOverview = overview || (currentReportData ? currentReportData.repository_overview : null);
    const commitShares = {};
    if (repoOverview && Array.isArray(repoOverview.contributors)) {
      repoOverview.contributors.forEach(c => {
        if (c.name) {
          commitShares[c.name] = {
            commit_percentage: c.commit_percentage,
            commits_count: c.commits_count,
            email: c.email || "",
          };
        }
      });
    }

    const contribCounts = {};
    allFindings.forEach(f => {
      const eff = getEffectiveContributorsForFinding(f, currentReportData);
      const seenForFinding = new Set();
      eff.forEach(c => {
        if (c && c.name) seenForFinding.add(c.name);
      });
      seenForFinding.forEach(name => {
        contribCounts[name] = (contribCounts[name] || 0) + 1;
      });
    });

    Object.keys(commitShares).forEach(name => {
      if (contribCounts[name] === undefined) {
        contribCounts[name] = 0;
      }
    });

    const contribNames = Object.keys(contribCounts);
    contribNames.sort((a, b) => {
      const cntA = contribCounts[a];
      const cntB = contribCounts[b];
      if (cntB !== cntA) return cntB - cntA;
      const shareA = (commitShares[a] && commitShares[a].commits_count) || 0;
      const shareB = (commitShares[b] && commitShares[b].commits_count) || 0;
      if (shareB !== shareA) return shareB - shareA;
      return a.localeCompare(b);
    });

    contribNames.forEach(name => {
      const count = contribCounts[name];
      const share = commitShares[name];
      let shareStr = "";
      if (share && share.commit_percentage !== undefined && share.commit_percentage > 0) {
        shareStr = ` • ${share.commit_percentage}% repo`;
      }
      const label = `${name} (${count} finding${count === 1 ? '' : 's'}${shareStr})`;
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = label;
      contributorFilter.appendChild(opt);

      // Multi-select combobox row
      if (contributorOptionsList) {
        const optionRow = document.createElement("div");
        optionRow.className = "multiselect-option";
        optionRow.setAttribute("data-name", name);
        if (selectedContributors.has(name)) {
          optionRow.classList.add("selected");
        }

        const leftDiv = document.createElement("div");
        leftDiv.className = "multiselect-option-left";

        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "multiselect-option-checkbox contributor-checkbox";
        cb.setAttribute("data-name", name);
        cb.checked = selectedContributors.has(name);

        const textDiv = document.createElement("div");
        textDiv.className = "multiselect-option-text";

        const nameSpan = document.createElement("span");
        nameSpan.className = "multiselect-option-name";
        nameSpan.textContent = name;
        textDiv.appendChild(nameSpan);

        if (share && share.email) {
          const emailSpan = document.createElement("span");
          emailSpan.className = "multiselect-option-email";
          emailSpan.textContent = `<${share.email}>`;
          textDiv.appendChild(emailSpan);
        }

        leftDiv.appendChild(cb);
        leftDiv.appendChild(textDiv);

        const badgeSpan = document.createElement("span");
        badgeSpan.className = "multiselect-option-badge";
        badgeSpan.textContent = `${count} issue${count === 1 ? '' : 's'}${shareStr}`;

        optionRow.appendChild(leftDiv);
        optionRow.appendChild(badgeSpan);

        optionRow.addEventListener("click", (e) => {
          if (e.target !== cb) {
            cb.checked = !cb.checked;
          }
          if (cb.checked) {
            selectedContributors.add(name);
          } else {
            selectedContributors.delete(name);
          }
          updateContributorComboboxUI();
          applyFindingsFilter();
        });

        cb.addEventListener("change", (e) => {
          e.stopPropagation();
          if (cb.checked) {
            selectedContributors.add(name);
          } else {
            selectedContributors.delete(name);
          }
          updateContributorComboboxUI();
          applyFindingsFilter();
        });

        contributorOptionsList.appendChild(optionRow);
      }
    });

    if (previous && Array.from(contributorFilter.options).some(o => o.value === previous)) {
      contributorFilter.value = previous;
    } else if (selectedContributors.size === 0) {
      contributorFilter.value = "all";
    }
    updateContributorComboboxUI();
  }

  // Interactive Findings Filter
  function applyFindingsFilter() {
    if (!findingsContainer) return;
    const query = (searchInput?.value || "").toLowerCase().trim();
    syncStackFilterPills(query);
    const selectedSev = (severityFilter?.value || "ALL").toUpperCase();
    const selectedPrio = (priorityFilter?.value || "ALL").toUpperCase();
    const selectedCat = categoryFilter?.value || "ALL";
    const selectedTriage = (triageFilter?.value || "ALL").toUpperCase();
    const selectedContributor = contributorFilter?.value || "all";
    const selectedSort = sortFilter?.value || "PRIORITY";

    // Active Theme Banner Handling
    if (activeThemeFilter) {
      if (activeThemeBanner) activeThemeBanner.classList.remove("hidden");
      if (activeThemeName) activeThemeName.textContent = activeThemeFilter;
    } else {
      if (activeThemeBanner) activeThemeBanner.classList.add("hidden");
    }

    // Active Contributor Banner Handling
    const effectiveSelectedContribs = selectedContributors.size > 0
      ? Array.from(selectedContributors)
      : (selectedContributor !== "all" ? [selectedContributor] : []);

    if (effectiveSelectedContribs.length > 0) {
      if (activeContributorBanner) activeContributorBanner.classList.remove("hidden");
      if (activeContributorName) {
        activeContributorName.textContent = effectiveSelectedContribs.join(", ");
        activeContributorName.classList.add("hidden");
      }
      if (activeContributorChips) {
        activeContributorChips.innerHTML = "";
        effectiveSelectedContribs.forEach(cName => {
          const chip = document.createElement("span");
          chip.className = "active-contributor-chip";
          chip.innerHTML = `
            <span>👤 ${escapeHtml(cName)}</span>
            <button type="button" class="chip-remove-btn" title="Remove ${escapeHtml(cName)}">✕</button>
          `;
          const removeBtn = chip.querySelector(".chip-remove-btn");
          if (removeBtn) {
            removeBtn.addEventListener("click", (e) => {
              e.stopPropagation();
              selectedContributors.delete(cName);
              if (selectedContributors.size === 0 && contributorFilter) {
                contributorFilter.value = "all";
              }
              updateContributorComboboxUI();
              applyFindingsFilter();
            });
          }
          activeContributorChips.appendChild(chip);
        });
      }
    } else {
      if (activeContributorBanner) activeContributorBanner.classList.add("hidden");
      if (activeContributorChips) activeContributorChips.innerHTML = "";
    }

    const hasContribFilter = effectiveSelectedContribs.length > 0;
    const isFiltered = query !== "" || selectedSev !== "ALL" || selectedPrio !== "ALL" || selectedCat !== "ALL" || selectedTriage !== "ALL" || hasContribFilter || activeThemeFilter !== null || activeDeltaFilter !== "ALL_ACTIVE";
    if (resetFiltersBtn) {
      resetFiltersBtn.classList.toggle("hidden", !isFiltered);
    }

    // Determine candidate findings pool based on comparison delta filter
    let candidatePool = allFindings;
    if (baselineReportData) {
      if (activeDeltaFilter === "NEW") {
        candidatePool = allFindings.filter(f => f._deltaStatus === "NEW");
      } else if (activeDeltaFilter === "UNCHANGED") {
        candidatePool = allFindings.filter(f => f._deltaStatus === "UNCHANGED");
      } else if (activeDeltaFilter === "RESOLVED") {
        candidatePool = resolvedFindings;
      } else {
        // "ALL_ACTIVE"
        candidatePool = allFindings;
      }
    }

    const filtered = candidatePool.filter(f => {
      // Active theme check
      if (activeThemeFilter) {
        const currentThemeObj = (allThemes || []).find(t => t.title === activeThemeFilter);
        const matchesTheme = (f.matched_themes && f.matched_themes.includes(activeThemeFilter))
          || (currentThemeObj && findFindingsForTheme(currentThemeObj, [f]).length > 0);
        if (!matchesTheme) return false;
      }
      // Severity check
      if (selectedSev !== "ALL" && (f.severity || "").toUpperCase() !== selectedSev) {
        return false;
      }
      // Priority check
      if (selectedPrio !== "ALL" && (f.priority || "").toUpperCase() !== selectedPrio) {
        return false;
      }
      // Category check
      if (selectedCat !== "ALL" && String(f.category) !== selectedCat) {
        return false;
      }
      // Contributor check
      if (selectedContributors.size > 0) {
        const eff = getEffectiveContributorsForFinding(f, currentReportData);
        const matchesContrib = eff.some(c => c && c.name && selectedContributors.has(c.name));
        if (!matchesContrib) return false;
      } else if (selectedContributor !== "all") {
        const eff = getEffectiveContributorsForFinding(f, currentReportData);
        const matchesContrib = eff.some(c => c && c.name === selectedContributor);
        if (!matchesContrib) return false;
      }
      // Triage status check
      if (selectedTriage !== "ALL") {
        const fStatus = getFindingTriageStatus(f);
        if (selectedTriage === "ACTIVE_ONLY") {
          if (fStatus !== "OPEN" && fStatus !== "IN_PROGRESS") return false;
        } else if (fStatus !== selectedTriage) {
          return false;
        }
      }
      // Live search check
      if (query !== "") {
        const evDetailPaths = (f.evidence_details || []).map(ed => ed.path || "").join(" ");
        const evDetailLocs = (f.evidence_details || []).map(ed => ed.location || "").join(" ");
        const evDetailExcerpts = (f.evidence_details || []).map(ed => ed.excerpt || "").join(" ");
        const sourceAgentsStr = (f.source_agents || []).join(" ");
        const effContribs = getEffectiveContributorsForFinding(f, currentReportData);
        const contribsStr = effContribs.map(c => `${c.name || ""} ${c.email || ""}`).join(" ") + " " + (f.primary_contributor || "");

        const searchCorpus = [
          f.id || "",
          f.title || "",
          f.category || "",
          f.description || "",
          f.summary || "",
          f.impact || "",
          f.recommendation || "",
          (f.finding_ids || []).join(" "),
          sourceAgentsStr,
          (f.models || []).join(" "),
          (f.providers || []).join(" "),
          contribsStr,
          (f.matched_themes || []).join(" "),
          (f.evidence_ids || []).join(" "),
          (f.evidence || []).join(" "),
          evDetailPaths,
          evDetailLocs,
          evDetailExcerpts,
        ].join(" ").toLowerCase();

        let matchesQuery = searchCorpus.includes(query);
        if (!matchesQuery && LANG_EXTENSION_MAP[query]) {
          const exts = LANG_EXTENSION_MAP[query];
          const allPaths = [
            ...(f.evidence_details || []).map(ed => (ed.path || "").toLowerCase()),
            ...(f.evidence || []).map(e => String(e).toLowerCase()),
          ];
          matchesQuery = allPaths.some(p => {
            return exts.some(ext => p.endsWith(ext) || p.includes(ext + ":") || p.includes(ext + "#"));
          });
        }

        if (!matchesQuery) {
          return false;
        }
      }
      return true;
    });

    // Update active theme count if banner visible
    if (activeThemeFilter && activeThemeCount) {
      activeThemeCount.textContent = `${filtered.length} matching`;
    }

    // Update active contributor count and breakdown if banner visible
    if (effectiveSelectedContribs.length > 0 && activeContributorBanner) {
      if (activeContributorCount) activeContributorCount.textContent = `${filtered.length} finding${filtered.length === 1 ? '' : 's'}`;
      const sevCounts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
      filtered.forEach(f => {
        const s = (f.severity || "info").toLowerCase();
        if (sevCounts[s] !== undefined) sevCounts[s]++;
      });
      const parts = [];
      if (sevCounts.critical) parts.push(`${sevCounts.critical} Critical`);
      if (sevCounts.high) parts.push(`${sevCounts.high} High`);
      if (sevCounts.medium) parts.push(`${sevCounts.medium} Medium`);
      if (sevCounts.low) parts.push(`${sevCounts.low} Low`);
      if (sevCounts.info) parts.push(`${sevCounts.info} Info`);
      if (activeContributorBreakdown) {
        activeContributorBreakdown.textContent = parts.length > 0 ? `(${parts.join(", ")})` : "";
      }
    }

    // Sort findings according to selectedSort
    const SEVERITY_RANKS = { critical: 5, high: 4, medium: 3, low: 2, info: 1 };
    const PRIORITY_RANKS = { P0: 0, P1: 1, P2: 2, P3: 3 };

    filtered.sort((a, b) => {
      if (selectedSort === "CONSENSUS") {
        const countA = a.corroboration_count || (a.source_agents ? a.source_agents.length : 1);
        const countB = b.corroboration_count || (b.source_agents ? b.source_agents.length : 1);
        if (countB !== countA) return countB - countA;
        const pA = PRIORITY_RANKS[(a.priority || "P2").toUpperCase()] ?? 99;
        const pB = PRIORITY_RANKS[(b.priority || "P2").toUpperCase()] ?? 99;
        if (pA !== pB) return pA - pB;
        const sA = SEVERITY_RANKS[(a.severity || "info").toLowerCase()] || 0;
        const sB = SEVERITY_RANKS[(b.severity || "info").toLowerCase()] || 0;
        return sB - sA;
      }
      if (selectedSort === "CONFIDENCE") {
        const cA = Number(a.confidence ?? 0);
        const cB = Number(b.confidence ?? 0);
        if (cB !== cA) return cB - cA;
        const pA = PRIORITY_RANKS[(a.priority || "P2").toUpperCase()] ?? 99;
        const pB = PRIORITY_RANKS[(b.priority || "P2").toUpperCase()] ?? 99;
        if (pA !== pB) return pA - pB;
        return 0;
      }
      if (selectedSort === "CATEGORY") {
        const catA = String(a.category || "").toLowerCase();
        const catB = String(b.category || "").toLowerCase();
        const catComp = catA.localeCompare(catB);
        if (catComp !== 0) return catComp;
        const pA = PRIORITY_RANKS[(a.priority || "P2").toUpperCase()] ?? 99;
        const pB = PRIORITY_RANKS[(b.priority || "P2").toUpperCase()] ?? 99;
        return pA - pB;
      }
      // Default: Priority then Severity
      const pA = PRIORITY_RANKS[(a.priority || "P2").toUpperCase()] ?? 99;
      const pB = PRIORITY_RANKS[(b.priority || "P2").toUpperCase()] ?? 99;
      if (pA !== pB) return pA - pB;
      const sA = SEVERITY_RANKS[(a.severity || "info").toLowerCase()] || 0;
      const sB = SEVERITY_RANKS[(b.severity || "info").toLowerCase()] || 0;
      if (sB !== sA) return sB - sA;
      const cA = Number(a.confidence ?? 0);
      const cB = Number(b.confidence ?? 0);
      return cB - cA;
    });

    if (filteredCountEl) filteredCountEl.textContent = filtered.length;
    if (totalCountEl) totalCountEl.textContent = (baselineReportData && activeDeltaFilter === "RESOLVED") ? resolvedFindings.length : allFindings.length;

    // Dispatch to active view mode
    if (activeViewMode === "file") {
      renderFileGroupView(filtered);
    } else if (activeViewMode === "table") {
      renderCompactTableView(filtered);
    } else if (activeViewMode === "contributor") {
      renderFindingsByContributor(filtered);
    } else {
      renderFindingsCards(filtered);
    }

    // Default evidence <details> state on render is collapsed
    allEvidenceExpanded = false;
    updateToggleAllEvidenceBtnUI();
  }

  function getFindingPrimaryPath(finding) {
    if (finding.evidence_details && finding.evidence_details.length > 0) {
      const p = finding.evidence_details[0].path || finding.evidence_details[0].location;
      if (p) return p.split(":")[0];
    }
    if (finding.evidence && finding.evidence.length > 0) {
      return String(finding.evidence[0]).split(":")[0];
    }
    return "Repository / General";
  }

  // Create Single Finding Card DOM Element (Reusable across Card View and File Group View)
  function createFindingCard(finding, idx) {
    const card = document.createElement("div");
    const sev = (finding.severity || "info").toLowerCase();
    const prio = (finding.priority || "p2").toUpperCase();
    const fids = finding.finding_ids || [];
    const primaryId = finding.id || fids[0] || `finding-${idx}`;

    card.id = `finding-${primaryId}`;
    card.setAttribute("data-finding-id", [finding.id, ...fids].filter(Boolean).join(" "));

    // Severity border class
    let borderClass = "border-l-slate-400";
    let sevBadgeClass = "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
    if (finding._isResolved) {
      borderClass = "border-l-emerald-500";
      sevBadgeClass = "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300";
    } else if (sev === "critical") {
      borderClass = "border-l-red-500";
      sevBadgeClass = "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300";
    } else if (sev === "high") {
      borderClass = "border-l-orange-500";
      sevBadgeClass = "bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300";
    } else if (sev === "medium") {
      borderClass = "border-l-amber-500";
      sevBadgeClass = "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300";
    } else if (sev === "low") {
      borderClass = "border-l-blue-500";
      sevBadgeClass = "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300";
    }

    let prioBadgeClass = "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
    if (prio === "P0") prioBadgeClass = "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300";
    else if (prio === "P1") prioBadgeClass = "bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300";
    else if (prio === "P2") prioBadgeClass = "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300";

    card.className = `finding-card card p-5 rounded-xl border border-slate-200 dark:border-slate-800 border-l-4 ${borderClass} space-y-3`;

    // Header row: Badges + Action Buttons
    const headerRow = document.createElement("div");
    headerRow.className = "flex items-center justify-between gap-2 flex-wrap";

    const badgesLeft = document.createElement("div");
    badgesLeft.className = "flex items-center gap-2 flex-wrap";

    // Run-over-Run Delta Badge
    if (finding._deltaStatus) {
      const deltaBadge = document.createElement("span");
      if (finding._deltaStatus === "NEW") {
        deltaBadge.className = "delta-badge delta-badge-new px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border border-rose-300 dark:border-rose-800 shadow-xs";
        deltaBadge.textContent = "+ NEW IN THIS RUN";
      } else if (finding._deltaStatus === "UNCHANGED") {
        deltaBadge.className = "delta-badge delta-badge-unchanged px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wider bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400 border border-slate-300 dark:border-slate-700";
        deltaBadge.textContent = "= UNCHANGED";
      } else if (finding._deltaStatus === "RESOLVED") {
        deltaBadge.className = "delta-badge delta-badge-resolved px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800 shadow-xs";
        deltaBadge.textContent = "✓ RESOLVED";
      }
      badgesLeft.appendChild(deltaBadge);
    }

    // Consolidated Finding ID Badge
    if (finding.id) {
      const idBadge = document.createElement("span");
      idBadge.className = "finding-id-badge px-2 py-0.5 rounded text-xs bg-slate-900 text-slate-100 dark:bg-slate-100 dark:text-slate-900 shadow-xs";
      idBadge.textContent = finding.id;
      idBadge.title = `Canonical Consolidated Finding ID: ${finding.id}`;
      badgesLeft.appendChild(idBadge);
    }

    const sevBadge = document.createElement("span");
    sevBadge.className = `px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider ${sevBadgeClass}`;
    sevBadge.textContent = sev;
    badgesLeft.appendChild(sevBadge);

    const prioBadge = document.createElement("span");
    prioBadge.className = `px-2.5 py-0.5 rounded-full text-xs font-bold ${prioBadgeClass}`;
    prioBadge.textContent = prio;
    badgesLeft.appendChild(prioBadge);

    if (finding.category) {
      const catBadge = document.createElement("span");
      catBadge.className = "px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400";
      catBadge.textContent = String(finding.category);
      badgesLeft.appendChild(catBadge);
    }

    if (finding.confidence !== undefined && finding.confidence !== null) {
      const confPct = Math.round(Number(finding.confidence) * 100);
      const confBadge = document.createElement("span");
      confBadge.className = "confidence-pill px-2 py-0.5 rounded-full text-xs text-slate-500 dark:text-slate-400 font-mono";
      confBadge.textContent = `confidence: ${confPct}%`;
      badgesLeft.appendChild(confBadge);
    }

    // Consensus Badge
    const agentCount = finding.corroboration_count || (finding.source_agents ? finding.source_agents.length : 1);
    if (agentCount > 1) {
      const consensusBadge = document.createElement("span");
      const agentsList = finding.source_agents || [];
      const agentsTitle = agentsList.length > 0 ? `Corroborated by: ${agentsList.join(", ")}` : `${agentCount} agents corroborated`;

      if (agentCount >= 3) {
        consensusBadge.className = "consensus-badge px-2.5 py-0.5 rounded-full text-xs font-bold bg-purple-100 text-purple-800 dark:bg-purple-950/80 dark:text-purple-300 border border-purple-300 dark:border-purple-800 shadow-xs cursor-default";
        consensusBadge.innerHTML = `<span class="text-purple-500">★</span><span>High Consensus · ${agentCount} Agents</span>`;
      } else {
        consensusBadge.className = "consensus-badge px-2.5 py-0.5 rounded-full text-xs font-bold bg-sky-100 text-sky-800 dark:bg-sky-950/80 dark:text-sky-300 border border-sky-300 dark:border-sky-800 shadow-xs cursor-default";
        consensusBadge.innerHTML = `<span class="text-sky-500">◆</span><span>Corroborated · 2 Agents</span>`;
      }
      consensusBadge.title = agentsTitle;
      badgesLeft.appendChild(consensusBadge);
    }

    headerRow.appendChild(badgesLeft);

    // Triage Actions Right
    const actionsRight = document.createElement("div");
    actionsRight.className = "finding-actions flex items-center gap-2 no-print";

    // Local Developer Triage Selector Pill
    const triageSelect = document.createElement("select");
    triageSelect.className = "triage-status-select triage-select filter-select cursor-pointer shadow-xs";
    triageSelect.title = "Update local triage status for this finding";
    const currTriage = getFindingTriageStatus(finding);
    [
      { val: "OPEN", label: "Open" },
      { val: "IN_PROGRESS", label: "In Progress" },
      { val: "ACKNOWLEDGED", label: "Acknowledged" },
      { val: "FALSE_POSITIVE", label: "False Positive" },
    ].forEach(opt => {
      const o = document.createElement("option");
      o.value = opt.val;
      o.textContent = opt.label;
      if (opt.val === currTriage) o.selected = true;
      triageSelect.appendChild(o);
    });
    triageSelect.addEventListener("change", async (e) => {
      e.stopPropagation();
      await persistTriageStatus(finding, e.target.value, triageSelect);
    });
    const triageWrap = document.createElement("div");
    triageWrap.className = "triage-select-wrap";
    triageWrap.appendChild(triageSelect);
    actionsRight.appendChild(triageWrap);

    const copyIssueBtn = document.createElement("button");
    copyIssueBtn.type = "button";
    copyIssueBtn.className = "finding-action-btn finding-action-issue";
    copyIssueBtn.innerHTML = `
      <svg class="w-3.5 h-3.5 action-icon-issue" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2"></path></svg>
      <span class="action-btn-label">Copy as Issue</span>
    `;
    copyIssueBtn.title = "Copy finding formatted as Markdown issue";
    copyIssueBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        const md = generateIssueMarkdown(finding);
        await navigator.clipboard.writeText(md);
        const label = copyIssueBtn.querySelector(".action-btn-label");
        copyIssueBtn.classList.add("btn-copied");
        if (label) label.textContent = "Copied Issue!";
        setTimeout(() => {
          copyIssueBtn.classList.remove("btn-copied");
          if (label) label.textContent = "Copy as Issue";
        }, 1500);
      } catch (err) {
        console.error("Failed to copy issue", err);
      }
    });
    actionsRight.appendChild(copyIssueBtn);

    const copyAiBtn = document.createElement("button");
    copyAiBtn.type = "button";
    copyAiBtn.className = "finding-action-btn finding-action-ai";
    copyAiBtn.innerHTML = `
      <svg class="w-3.5 h-3.5 action-icon-ai" fill="none" stroke="currentColor" viewBox="0 0 24 24" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 3c0 4.5 3.5 8 8 8-4.5 0-8 3.5-8 8 0-4.5-3.5-8-8-8 4.5 0 8-3.5 8-8z"></path>
        <path d="M19 3v4m-2-2h4"></path>
        <path d="M4 18v2m-1-1h2"></path>
      </svg>
      <span class="action-btn-label">Copy AI Fix Prompt</span>
    `;
    copyAiBtn.title = "Copy self-contained prompt with code excerpts for AI coding assistants";
    copyAiBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        const promptText = generateAiFixPrompt(finding);
        await navigator.clipboard.writeText(promptText);
        const label = copyAiBtn.querySelector(".action-btn-label");
        copyAiBtn.classList.add("btn-copied");
        if (label) label.textContent = "Copied AI Prompt!";
        setTimeout(() => {
          copyAiBtn.classList.remove("btn-copied");
          if (label) label.textContent = "Copy AI Fix Prompt";
        }, 1500);
      } catch (err) {
        console.error("Failed to copy AI prompt", err);
      }
    });
    actionsRight.appendChild(copyAiBtn);

    headerRow.appendChild(actionsRight);
    card.appendChild(headerRow);

    // Model Provenance Row (Dedicated full-width row between Row 1 and Contributor row)
    const provenance = resolveFindingProvenance(finding, currentReportData);
    if (provenance.pairs.length > 0) {
      const modelRow = document.createElement("div");
      modelRow.className = "finding-model-row";

      const badge = document.createElement("span");
      badge.className = "finding-model-badge";
      const displayValues = provenance.pairs.map(p => (
        (provenance.hasMultiProviders && p.provider) ? `${p.provider} / ${p.model}` : p.model
      ));
      const tooltipParts = provenance.pairs.map(p => (
        p.provider ? `Provider: ${p.provider} · Model: ${p.model}` : `Model: ${p.model}`
      ));
      badge.title = tooltipParts.join(" | ");

      const labelSpan = document.createElement("span");
      labelSpan.className = "model-badge-label";
      labelSpan.textContent = displayValues.length > 1 ? "Models" : "Model";

      const valSpan = document.createElement("span");
      valSpan.className = "model-badge-value";
      valSpan.textContent = displayValues.join(", ");

      badge.appendChild(labelSpan);
      badge.appendChild(valSpan);
      modelRow.appendChild(badge);
      card.appendChild(modelRow);
    }

    // Contributor Header Row (Placed immediately below Model row, above Title)
    const cardContribs = getEffectiveContributorsForFinding(finding, currentReportData);
    if (cardContribs && cardContribs.length > 0) {
      const contribRow = document.createElement("div");
      contribRow.className = "finding-contributor-row";

      const isSingle = cardContribs.length === 1;
      const primary = cardContribs[0];

      const labelBtn = document.createElement("button");
      labelBtn.type = "button";
      labelBtn.className = "contributor-label-btn";
      labelBtn.setAttribute("data-contributor", primary.name);
      labelBtn.textContent = isSingle ? "Contributor" : "Contributors";
      labelBtn.title = isSingle
        ? `View contributor details`
        : `View all ${cardContribs.length} contributors`;

      labelBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openContributorsModal("Contributors worked in the issue", cardContribs);
      });

      const namesInline = document.createElement("div");
      namesInline.className = "contributor-names-inline";

      const primaryLink = document.createElement("button");
      primaryLink.type = "button";
      primaryLink.className = "contributor-name-link";
      primaryLink.setAttribute("data-contributor", primary.name);
      primaryLink.title = `Click to filter findings by ${escapeHtml(primary.name)} (${primary.ownership_percentage ?? 100}%)`;
      primaryLink.textContent = primary.name;
      primaryLink.addEventListener("click", (e) => {
        e.stopPropagation();
        selectSingleContributor(primary.name);
      });
      namesInline.appendChild(primaryLink);

      if (!isSingle) {
        const sep = document.createElement("span");
        sep.className = "contributor-separator";
        sep.textContent = ",";
        namesInline.appendChild(sep);

        const moreBtn = document.createElement("button");
        moreBtn.type = "button";
        moreBtn.className = "contributor-more-btn";
        moreBtn.textContent = `${cardContribs.length - 1}+`;
        moreBtn.title = `Click to view all ${cardContribs.length} contributors`;
        moreBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          openContributorsModal("Contributors worked in the issue", cardContribs);
        });
        namesInline.appendChild(moreBtn);
      }

      contribRow.appendChild(labelBtn);
      contribRow.appendChild(namesInline);
      card.appendChild(contribRow);
    }

    // Title
    const title = document.createElement("h3");
    title.className = "finding-title text-slate-900 dark:text-slate-100";
    title.textContent = finding.title || "Untitled Finding";
    card.appendChild(title);

    // Details wrapper
    const details = document.createElement("div");
    details.className = "finding-card-details space-y-3 text-sm";

    // Summary / Description
    const descText = finding.description || finding.summary || "";
    if (descText) {
      const desc = document.createElement("p");
      desc.className = "finding-body-summary text-slate-600 dark:text-slate-300 leading-relaxed";
      desc.textContent = descText;
      details.appendChild(desc);
    }

    // Impact Block
    if (finding.impact) {
      const impactBox = document.createElement("div");
      impactBox.className = "finding-impact-rec impact-box rounded-lg text-sm leading-relaxed space-y-1";
      impactBox.innerHTML = `<span class="font-bold impact-header uppercase tracking-wider block">Impact:</span><span class="impact-text">${escapeHtml(finding.impact)}</span>`;
      details.appendChild(impactBox);
    }

    // Recommendation Block
    if (finding.recommendation) {
      const recBox = document.createElement("div");
      recBox.className = "finding-impact-rec recommendation-box rounded-lg text-sm leading-relaxed space-y-1";
      recBox.innerHTML = `<span class="font-bold recommendation-header uppercase tracking-wider block">Actionable Recommendation:</span><span class="recommendation-text">${escapeHtml(finding.recommendation)}</span>`;
      details.appendChild(recBox);
    }

    // Evidence & Provenance Section
    const evidenceDetails = finding.evidence_details || [];
    const hasEvidenceDetails = evidenceDetails.length > 0;

    if (hasEvidenceDetails) {
      const evidenceSection = document.createElement("div");
      evidenceSection.className = "evidence-section space-y-2 pt-1";

      evidenceDetails.forEach((ed) => {
        const itemBox = document.createElement("div");
        itemBox.className = "evidence-item-card rounded-lg border border-slate-200 dark:border-slate-800 p-2.5 space-y-2";

        // Badge Row
        const badgeRow = document.createElement("div");
        badgeRow.className = "evidence-header flex items-center gap-2 flex-wrap text-xs min-w-0 max-w-full";

        // File icon + formatted location in monospace
        const locBadge = document.createElement("span");
        locBadge.className = "evidence-location-badge evidence-path inline-flex items-center gap-1.5 px-2 py-1 rounded bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 font-mono text-slate-800 dark:text-slate-200 font-semibold shadow-xs min-w-0 max-w-full";
        locBadge.innerHTML = `
          <svg class="w-3.5 h-3.5 text-slate-400 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
          <span class="evidence-path-text">${escapeHtml(ed.location || ed.path || ed.evidence_id)}</span>
        `;
        badgeRow.appendChild(locBadge);

        // Optional Role pill
        if (ed.role) {
          const roleBadge = document.createElement("span");
          roleBadge.className = "evidence-role-badge";
          roleBadge.textContent = ed.role;
          badgeRow.appendChild(roleBadge);
        }

        // Subtle hash badge for audit traceability
        const hashBadge = document.createElement("span");
        hashBadge.className = "evidence-hash-badge";
        hashBadge.title = "Cryptographic Evidence ID";
        hashBadge.textContent = ed.evidence_id;
        badgeRow.appendChild(hashBadge);

        // Copy Path button
        const copyLoc = ed.location || ed.path || "";
        if (copyLoc) {
          const copyBtn = document.createElement("button");
          copyBtn.type = "button";
          copyBtn.className = "copy-path-btn inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium text-slate-600 dark:text-slate-300 bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700 transition cursor-pointer";
          copyBtn.setAttribute("data-path", copyLoc);
          copyBtn.title = "Copy location to clipboard";
          copyBtn.innerHTML = `
            <svg class="w-3 h-3 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z"></path></svg>
            <span class="copy-btn-label">Copy Path</span>
          `;
          badgeRow.appendChild(copyBtn);
        }

        itemBox.appendChild(badgeRow);

        // Collapsible Inline Code Excerpt Viewer
        if (ed.excerpt && ed.excerpt.trim()) {
          const detailsEl = document.createElement("details");
          detailsEl.className = "evidence-excerpt-details rounded-md border border-slate-200 dark:border-slate-800 bg-slate-950 text-slate-100 overflow-hidden text-xs";

          const summaryEl = document.createElement("summary");
          summaryEl.className = "cursor-pointer px-3 py-1.5 font-medium select-none flex items-center justify-between";

          let rangeLabel = "";
          if (ed.line_start !== null && ed.line_start !== undefined) {
            if (ed.line_end !== null && ed.line_end !== undefined && ed.line_end !== ed.line_start) {
              rangeLabel = `(lines ${ed.line_start}–${ed.line_end})`;
            } else {
              rangeLabel = `(line ${ed.line_start})`;
            }
          }

          let scopeBadgeText = "Full File";
          if (ed.is_excerpt) {
            if (ed.line_start !== null && ed.line_start !== undefined && ed.line_end !== null && ed.line_end !== undefined) {
              scopeBadgeText = `Lines ${ed.line_start}–${ed.line_end}`;
            } else {
              scopeBadgeText = "Excerpt";
            }
          }

          summaryEl.innerHTML = `
            <span class="inline-flex items-center gap-1.5">
              <svg class="w-3.5 h-3.5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 20l4-16m4 4l4 4-4 4M6 16l-4-4 4-4"></path></svg>
              <span>View Code Evidence ${rangeLabel}</span>
            </span>
            <span class="evidence-scope-badge">${escapeHtml(scopeBadgeText)}</span>
          `;
          detailsEl.appendChild(summaryEl);

          // Excerpt Header Bar
          const headerBar = document.createElement("div");
          headerBar.className = "evidence-code-header px-3 py-1.5 border-t border-b border-slate-800 bg-slate-900 text-[11px] font-mono text-slate-400 flex items-center justify-between flex-wrap gap-2";

          const locSpan = document.createElement("span");
          locSpan.className = "text-slate-200 font-semibold";
          locSpan.textContent = ed.location || ed.path || "";
          headerBar.appendChild(locSpan);

          const headerRight = document.createElement("div");
          headerRight.className = "flex items-center gap-2";

          // Line numbered code block
          const codeBlock = document.createElement("div");
          codeBlock.className = "evidence-code-block p-2.5 overflow-x-auto font-mono text-xs leading-relaxed bg-slate-950 text-slate-200";

          const startLine = ed.line_start || 1;
          const lines = ed.excerpt.split("\n");
          const renderedLines = lines.map((lineText, idxLine) => {
            const lineNum = startLine + idxLine;
            return `<div class="code-line flex"><span class="line-number w-10 text-right pr-3 select-none text-slate-500 shrink-0">${lineNum}</span><span class="line-content whitespace-pre overflow-x-auto">${escapeHtml(lineText)}</span></div>`;
          }).join("");

          codeBlock.innerHTML = renderedLines;

          // On-demand "Show Full File" button
          if (ed.is_excerpt && ed.path) {
            const fullFileBtn = document.createElement("button");
            fullFileBtn.type = "button";
            fullFileBtn.className = "btn-show-full-file text-[11px] px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 transition cursor-pointer";
            fullFileBtn.textContent = "Show Full File";

            let isShowingFull = false;
            let cachedFullLines = null;

            fullFileBtn.addEventListener("click", async (e) => {
              e.preventDefault();
              e.stopPropagation();

              if (isShowingFull) {
                codeBlock.innerHTML = renderedLines;
                fullFileBtn.textContent = "Show Full File";
                isShowingFull = false;
                return;
              }

              if (window.location.protocol === "file:") {
                alert("Viewing full repository files requires running the ERBoard dashboard server (run `erboard dashboard`).");
                return;
              }

              fullFileBtn.disabled = true;
              fullFileBtn.textContent = "Loading...";

              try {
                if (!cachedFullLines) {
                  const resp = await fetch(`/api/file-content?path=${encodeURIComponent(ed.path)}`);
                  if (!resp.ok) {
                    const errData = await resp.json().catch(() => ({}));
                    throw new Error(errData.error || `HTTP ${resp.status}`);
                  }
                  const fileData = await resp.json();
                  cachedFullLines = (fileData.content || "").split("\n");
                }

                const sLine = ed.line_start || 1;
                const eLine = ed.line_end || sLine;

                const fullRendered = cachedFullLines.map((lineText, idx) => {
                  const lineNum = idx + 1;
                  const isHighlighted = (lineNum >= sLine && lineNum <= eLine);
                  const hlClass = isHighlighted ? " bg-amber-500/15 border-l-2 border-amber-400 font-medium text-amber-100" : "";
                  return `<div class="code-line flex${hlClass}"><span class="line-number w-10 text-right pr-3 select-none text-slate-500 shrink-0">${lineNum}</span><span class="line-content whitespace-pre overflow-x-auto">${escapeHtml(lineText)}</span></div>`;
                }).join("");

                codeBlock.innerHTML = fullRendered;
                fullFileBtn.textContent = "Show Sliced Excerpt";
                isShowingFull = true;

                const firstHl = codeBlock.querySelector(".bg-amber-500\\/15");
                if (firstHl) {
                  firstHl.scrollIntoView({ block: "center", behavior: "smooth" });
                }
              } catch (err) {
                console.error("Failed to fetch full file content:", err);
                alert(`Could not load full file: ${err.message}`);
                fullFileBtn.textContent = "Show Full File";
              } finally {
                fullFileBtn.disabled = false;
              }
            });

            headerRight.appendChild(fullFileBtn);
          }

          const evIdSpan = document.createElement("span");
          evIdSpan.textContent = ed.evidence_id;
          headerRight.appendChild(evIdSpan);

          headerBar.appendChild(headerRight);
          detailsEl.appendChild(headerBar);
          detailsEl.appendChild(codeBlock);

          itemBox.appendChild(detailsEl);
        }

        evidenceSection.appendChild(itemBox);
      });

      details.appendChild(evidenceSection);
    } else {
      // Fallback for older JSON reports without evidence_details
      const evList = finding.evidence || finding.evidence_ids || [];
      if (evList.length > 0) {
        const fallbackSection = document.createElement("div");
        fallbackSection.className = "pt-1 flex items-center gap-2 flex-wrap text-xs";
        fallbackSection.innerHTML = '<span class="font-semibold text-slate-400">Evidence:</span>';
        evList.forEach((ev) => {
          const evPill = document.createElement("span");
          evPill.className = "px-2 py-0.5 rounded text-xs font-mono bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700";
          evPill.textContent = ev;
          fallbackSection.appendChild(evPill);
        });
        details.appendChild(fallbackSection);
      }
    }

    // Provenance Footer
    const provFooter = document.createElement("div");
    provFooter.className = "pt-2 flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 flex-wrap";

    // Corroborating specialist agent names
    if (finding.source_agents && finding.source_agents.length > 0) {
      const agentsSpan = document.createElement("div");
      agentsSpan.className = "flex items-center gap-1 flex-wrap";
      agentsSpan.innerHTML = '<span class="font-semibold text-slate-400">Corroborated by:</span>';
      finding.source_agents.forEach(agent => {
        const aPill = document.createElement("span");
        aPill.className = "px-1.5 py-0.5 rounded text-xs font-medium bg-purple-50 dark:bg-purple-950/60 text-purple-700 dark:text-purple-300 border border-purple-200 dark:border-purple-800";
        aPill.textContent = agent;
        agentsSpan.appendChild(aPill);
      });
      provFooter.appendChild(agentsSpan);
    }

    if (fids.length > 0) {
      const fidsSpan = document.createElement("div");
      fidsSpan.className = "flex items-center gap-1 flex-wrap";
      fidsSpan.innerHTML = '<span class="font-semibold text-slate-400">Specialist IDs:</span>';
      fids.forEach(fid => {
        const fidPill = document.createElement("span");
        fidPill.className = "px-1.5 py-0.5 rounded text-xs font-mono bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400";
        fidPill.textContent = fid;
        fidsSpan.appendChild(fidPill);
      });
      provFooter.appendChild(fidsSpan);
    }

    details.appendChild(provFooter);
    card.appendChild(details);

    // Attach click handlers to copy path buttons
    card.querySelectorAll(".copy-path-btn").forEach(btn => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const p = btn.getAttribute("data-path");
        if (!p) return;
        try {
          await navigator.clipboard.writeText(p);
          const label = btn.querySelector(".copy-btn-label");
          if (label) {
            const prev = label.textContent;
            label.textContent = "Copied!";
            setTimeout(() => {
              label.textContent = prev;
            }, 1500);
          }
        } catch (err) {
          console.error("Clipboard copy failed", err);
        }
      });
    });

    return card;
  }

  // Render Finding Cards (Card View)
  function renderFindingsCards(findings) {
    findingsContainer.innerHTML = "";
    if (findings.length === 0) {
      findingsContainer.innerHTML = `
        <div class="card p-8 text-center rounded-xl border border-dashed border-slate-300 dark:border-slate-700">
          <p class="text-slate-500 dark:text-slate-400 font-medium">No findings match the selected filters.</p>
          <button type="button" id="clear-filters-link" class="mt-2 text-sm font-semibold text-emerald-600 dark:text-emerald-400 hover:underline">
            Reset filters
          </button>
        </div>
      `;
      const link = document.getElementById("clear-filters-link");
      if (link) link.addEventListener("click", resetAllFilters);
      return;
    }

    findings.forEach((finding, idx) => {
      findingsContainer.appendChild(createFindingCard(finding, idx));
    });
  }

  // Render Group by File View (Phase 4)
  function renderFileGroupView(findings) {
    findingsContainer.innerHTML = "";
    if (findings.length === 0) {
      findingsContainer.innerHTML = `
        <div class="card p-8 text-center rounded-xl border border-dashed border-slate-300 dark:border-slate-700">
          <p class="text-slate-500 dark:text-slate-400 font-medium">No findings match the selected filters.</p>
          <button type="button" id="clear-filters-link" class="mt-2 text-sm font-semibold text-emerald-600 dark:text-emerald-400 hover:underline">
            Reset filters
          </button>
        </div>
      `;
      const link = document.getElementById("clear-filters-link");
      if (link) link.addEventListener("click", resetAllFilters);
      return;
    }

    const groups = new Map();
    findings.forEach(f => {
      const p = getFindingPrimaryPath(f);
      if (!groups.has(p)) {
        groups.set(p, []);
      }
      groups.get(p).push(f);
    });

    const SEVERITY_RANKS = { critical: 5, high: 4, medium: 3, low: 2, info: 1 };

    const sortedGroups = Array.from(groups.entries()).sort((a, b) => {
      const maxSevA = Math.max(...a[1].map(f => SEVERITY_RANKS[(f.severity || "info").toLowerCase()] || 0));
      const maxSevB = Math.max(...b[1].map(f => SEVERITY_RANKS[(f.severity || "info").toLowerCase()] || 0));
      if (maxSevB !== maxSevA) return maxSevB - maxSevA;
      if (b[1].length !== a[1].length) return b[1].length - a[1].length;
      return a[0].localeCompare(b[0]);
    });

    sortedGroups.forEach(([filePath, groupFindings], groupIdx) => {
      const groupCard = document.createElement("div");
      groupCard.className = "file-group-card card rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden space-y-0";

      const header = document.createElement("div");
      header.className = "file-group-header p-3.5 sm:p-4 bg-slate-50/80 dark:bg-slate-900/60 hover:bg-slate-100/80 dark:hover:bg-slate-800/60 flex items-center justify-between gap-3 cursor-pointer select-none transition border-b border-slate-200 dark:border-slate-800";

      const leftDiv = document.createElement("div");
      leftDiv.className = "flex items-center gap-2.5 flex-wrap min-w-0";

      const fileIcon = document.createElement("span");
      fileIcon.className = "text-slate-400";
      fileIcon.innerHTML = `
        <svg class="w-4 h-4 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
      `;
      leftDiv.appendChild(fileIcon);

      const pathSpan = document.createElement("span");
      pathSpan.className = "font-mono font-bold text-xs sm:text-sm text-slate-900 dark:text-slate-100 truncate";
      pathSpan.textContent = filePath;
      leftDiv.appendChild(pathSpan);

      const roles = new Set();
      groupFindings.forEach(f => {
        (f.evidence_details || []).forEach(ed => {
          if (ed.role) roles.add(ed.role);
        });
      });
      roles.forEach(role => {
        const rolePill = document.createElement("span");
        rolePill.className = "px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800";
        rolePill.textContent = role;
        leftDiv.appendChild(rolePill);
      });

      header.appendChild(leftDiv);

      const rightDiv = document.createElement("div");
      rightDiv.className = "flex items-center gap-2.5 flex-wrap shrink-0";

      const countBadge = document.createElement("span");
      countBadge.className = "px-2.5 py-0.5 rounded-full text-xs font-bold bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200";
      countBadge.textContent = `${groupFindings.length} issue${groupFindings.length === 1 ? "" : "s"}`;
      rightDiv.appendChild(countBadge);

      const sevCounts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
      groupFindings.forEach(f => {
        const s = (f.severity || "info").toLowerCase();
        if (sevCounts[s] !== undefined) sevCounts[s]++;
      });

      if (sevCounts.critical > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300";
        b.textContent = `${sevCounts.critical} Crit`;
        rightDiv.appendChild(b);
      }
      if (sevCounts.high > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300";
        b.textContent = `${sevCounts.high} High`;
        rightDiv.appendChild(b);
      }
      if (sevCounts.medium > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300";
        b.textContent = `${sevCounts.medium} Med`;
        rightDiv.appendChild(b);
      }

      const chevron = document.createElement("span");
      chevron.className = "file-group-chevron text-slate-400 transition-transform duration-200";
      chevron.innerHTML = `
        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"></path></svg>
      `;
      rightDiv.appendChild(chevron);

      header.appendChild(rightDiv);
      groupCard.appendChild(header);

      const body = document.createElement("div");
      body.className = "file-group-body p-4 space-y-4 bg-white/40 dark:bg-slate-900/40";
      groupFindings.forEach((finding, idx) => {
        body.appendChild(createFindingCard(finding, `${groupIdx}-${idx}`));
      });
      groupCard.appendChild(body);

      header.setAttribute("aria-expanded", "true");
      header.addEventListener("click", () => {
        const isCollapsed = body.classList.toggle("hidden");
        body.classList.toggle("is-collapsed", isCollapsed);
        body.hidden = isCollapsed;
        groupCard.classList.toggle("collapsed", isCollapsed);
        header.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
        chevron.style.transform = isCollapsed ? "rotate(-90deg)" : "rotate(0deg)";
      });

      findingsContainer.appendChild(groupCard);
    });
  }

  // Render Group by Contributor View
  function renderFindingsByContributor(findings) {
    findingsContainer.innerHTML = "";
    if (findings.length === 0) {
      findingsContainer.innerHTML = `
        <div class="card p-8 text-center rounded-xl border border-dashed border-slate-300 dark:border-slate-700">
          <p class="text-slate-500 dark:text-slate-400 font-medium">No findings match the selected filters.</p>
          <button type="button" id="clear-filters-link" class="mt-2 text-sm font-semibold text-emerald-600 dark:text-emerald-400 hover:underline">
            Reset filters
          </button>
        </div>
      `;
      const link = document.getElementById("clear-filters-link");
      if (link) link.addEventListener("click", resetAllFilters);
      return;
    }

    const repoOverview = currentReportData ? currentReportData.repository_overview : null;
    const repoContribsMap = {};
    if (repoOverview && Array.isArray(repoOverview.contributors)) {
      repoOverview.contributors.forEach(c => {
        if (c.name) repoContribsMap[c.name] = c;
      });
    }

    const groups = new Map();
    findings.forEach(f => {
      const eff = getEffectiveContributorsForFinding(f, currentReportData);
      let contributorName = (eff.length > 0 && eff[0].name) ? eff[0].name : "Unattributed / Repository-Wide";
      if (!groups.has(contributorName)) {
        groups.set(contributorName, []);
      }
      groups.get(contributorName).push(f);
    });

    const SEVERITY_RANKS = { critical: 5, high: 4, medium: 3, low: 2, info: 1 };

    const sortedGroups = Array.from(groups.entries()).sort((a, b) => {
      if (a[0] === "Unattributed / Repository-Wide") return 1;
      if (b[0] === "Unattributed / Repository-Wide") return -1;
      const maxSevA = Math.max(...a[1].map(f => SEVERITY_RANKS[(f.severity || "info").toLowerCase()] || 0));
      const maxSevB = Math.max(...b[1].map(f => SEVERITY_RANKS[(f.severity || "info").toLowerCase()] || 0));
      if (maxSevB !== maxSevA) return maxSevB - maxSevA;
      if (b[1].length !== a[1].length) return b[1].length - a[1].length;
      return a[0].localeCompare(b[0]);
    });

    sortedGroups.forEach(([contributorName, groupFindings], groupIdx) => {
      const groupCard = document.createElement("div");
      groupCard.className = "contributor-group-card card rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden space-y-0 mb-4";

      const header = document.createElement("div");
      header.className = "contributor-group-header p-3.5 sm:p-4 bg-slate-50/80 dark:bg-slate-900/60 hover:bg-slate-100/80 dark:hover:bg-slate-800/60 flex items-center justify-between gap-3 cursor-pointer select-none transition border-b border-slate-200 dark:border-slate-800";

      const leftDiv = document.createElement("div");
      leftDiv.className = "flex items-center gap-2.5 flex-wrap min-w-0";

      const avatar = document.createElement("span");
      avatar.className = "text-base";
      avatar.textContent = "👤";
      leftDiv.appendChild(avatar);

      const nameSpan = document.createElement("span");
      nameSpan.className = "contributor-group-name font-bold text-sm sm:text-base text-slate-900 dark:text-slate-100 truncate";
      nameSpan.textContent = contributorName;
      leftDiv.appendChild(nameSpan);

      const meta = repoContribsMap[contributorName];
      if (meta && meta.email) {
        const emailSpan = document.createElement("span");
        emailSpan.className = "contributor-group-email text-xs text-slate-500 dark:text-slate-400 font-mono";
        emailSpan.textContent = `<${meta.email}>`;
        leftDiv.appendChild(emailSpan);
      }

      if (meta && meta.commit_percentage !== undefined) {
        const shareBadge = document.createElement("span");
        shareBadge.className = "contributor-group-commit-badge";
        const commitsCount = meta.commits_count !== undefined ? meta.commits_count : 0;
        shareBadge.textContent = `${meta.commit_percentage}% commits (${commitsCount} commits)`;
        leftDiv.appendChild(shareBadge);
      }

      header.appendChild(leftDiv);

      const rightDiv = document.createElement("div");
      rightDiv.className = "flex items-center gap-2.5 flex-wrap shrink-0";

      const countBadge = document.createElement("span");
      countBadge.className = "contributor-group-count-badge px-2.5 py-0.5 rounded-full text-xs font-bold";
      countBadge.textContent = `${groupFindings.length} issue${groupFindings.length === 1 ? "" : "s"}`;
      rightDiv.appendChild(countBadge);

      const sevCounts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
      groupFindings.forEach(f => {
        const s = (f.severity || "info").toLowerCase();
        if (sevCounts[s] !== undefined) sevCounts[s]++;
      });

      if (sevCounts.critical > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300";
        b.textContent = `${sevCounts.critical} Crit`;
        rightDiv.appendChild(b);
      }
      if (sevCounts.high > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300";
        b.textContent = `${sevCounts.high} High`;
        rightDiv.appendChild(b);
      }
      if (sevCounts.medium > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300";
        b.textContent = `${sevCounts.medium} Med`;
        rightDiv.appendChild(b);
      }
      if (sevCounts.low > 0) {
        const b = document.createElement("span");
        b.className = "px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300";
        b.textContent = `${sevCounts.low} Low`;
        rightDiv.appendChild(b);
      }

      const chevron = document.createElement("span");
      chevron.className = "contributor-group-chevron text-slate-400 transition-transform duration-200";
      chevron.innerHTML = `
        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"></path></svg>
      `;
      rightDiv.appendChild(chevron);

      header.appendChild(rightDiv);
      groupCard.appendChild(header);

      const body = document.createElement("div");
      body.className = "contributor-group-body p-4 space-y-4 bg-white/40 dark:bg-slate-900/40";
      groupFindings.forEach((finding, idx) => {
        body.appendChild(createFindingCard(finding, `c-${groupIdx}-${idx}`));
      });
      groupCard.appendChild(body);

      header.setAttribute("aria-expanded", "true");
      header.addEventListener("click", () => {
        const isCollapsed = body.classList.toggle("hidden");
        body.classList.toggle("is-collapsed", isCollapsed);
        body.hidden = isCollapsed;
        groupCard.classList.toggle("collapsed", isCollapsed);
        header.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
        chevron.style.transform = isCollapsed ? "rotate(-90deg)" : "rotate(0deg)";
      });

      findingsContainer.appendChild(groupCard);
    });
  }

  // Render Compact Table View (Phase 4)
  function renderCompactTableView(findings) {
    findingsContainer.innerHTML = "";
    if (findings.length === 0) {
      findingsContainer.innerHTML = `
        <div class="card p-8 text-center rounded-xl border border-dashed border-slate-300 dark:border-slate-700">
          <p class="text-slate-500 dark:text-slate-400 font-medium">No findings match the selected filters.</p>
          <button type="button" id="clear-filters-link" class="mt-2 text-sm font-semibold text-emerald-600 dark:text-emerald-400 hover:underline">
            Reset filters
          </button>
        </div>
      `;
      const link = document.getElementById("clear-filters-link");
      if (link) link.addEventListener("click", resetAllFilters);
      return;
    }

    const tableWrapper = document.createElement("div");
    tableWrapper.className = "findings-table-wrapper table-view-container card rounded-xl border border-slate-200 dark:border-slate-800 shadow-sm";

    const table = document.createElement("table");
    table.className = "findings-table findings-compact-table w-full text-left text-xs";

    const thead = document.createElement("thead");
    thead.innerHTML = `
      <tr class="border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/60 text-slate-500 dark:text-slate-400 uppercase tracking-wider font-semibold">
        <th class="py-2.5 px-2" style="width: 7%;">ID</th>
        <th class="py-2.5 px-2" style="width: 5%;">PRI</th>
        <th class="py-2.5 px-2" style="width: 8%;">SEVERITY</th>
        <th class="py-2.5 px-2" style="width: 10%;">CATEGORY</th>
        <th class="py-2.5 px-2" style="width: ${baselineReportData ? '17%' : '20%'};">TITLE</th>
        <th class="py-2.5 px-2" style="width: 20%;">PRIMARY LOCATION</th>
        <th class="py-2.5 px-2" style="width: 14%;">CONTRIBUTOR</th>
        <th class="py-2.5 px-2 text-center" style="width: 7%;">AGENTS</th>
        ${baselineReportData ? '<th class="py-2.5 px-2 text-center" style="width: 4%;">DELTA</th>' : ''}
        <th class="py-2.5 px-2 text-right" style="width: ${baselineReportData ? '8%' : '9%'};">STATUS</th>
      </tr>
    `;
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    tbody.className = "divide-y divide-slate-100 dark:divide-slate-800";

    findings.forEach((finding, idx) => {
      const sev = (finding.severity || "info").toLowerCase();
      const prio = (finding.priority || "p2").toUpperCase();
      const id = finding.id || (finding.finding_ids && finding.finding_ids[0]) || `F-${idx + 1}`;
      const cat = finding.category || "General";
      const primaryLoc = getFindingPrimaryPath(finding);
      const agentCount = finding.corroboration_count || (finding.source_agents ? finding.source_agents.length : 1);

      let sevBadgeClass = "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
      if (sev === "critical") sevBadgeClass = "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300";
      else if (sev === "high") sevBadgeClass = "bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300";
      else if (sev === "medium") sevBadgeClass = "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300";
      else if (sev === "low") sevBadgeClass = "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300";

      let prioBadgeClass = "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
      if (prio === "P0") prioBadgeClass = "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300 font-bold";
      else if (prio === "P1") prioBadgeClass = "bg-orange-100 text-orange-700 dark:bg-orange-950 dark:text-orange-300 font-bold";
      else if (prio === "P2") prioBadgeClass = "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300 font-semibold";

      const tr = document.createElement("tr");
      tr.className = "finding-table-row table-summary-row table-row-item hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer transition";

      let deltaCellHtml = "";
      if (baselineReportData) {
        if (finding._deltaStatus === "NEW") {
          deltaCellHtml = '<td class="py-2.5 px-2 delta-col text-center"><span class="delta-badge px-2 py-0.5 rounded text-[10px] font-bold uppercase bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300">+ New</span></td>';
        } else if (finding._deltaStatus === "RESOLVED") {
          deltaCellHtml = '<td class="py-2.5 px-2 delta-col text-center"><span class="delta-badge px-2 py-0.5 rounded text-[10px] font-bold uppercase bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">&check; Resolved</span></td>';
        } else {
          deltaCellHtml = '<td class="py-2.5 px-2 delta-col text-center"><span class="delta-badge px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400">= Unchanged</span></td>';
        }
      }

      let contribCellHtml = '<span class="text-slate-400 font-mono text-[11px]">—</span>';
      const eff = getEffectiveContributorsForFinding(finding, currentReportData);
      const primaryContrib = eff.length > 0 ? eff[0] : null;
      if (primaryContrib && primaryContrib.name) {
        const pct = primaryContrib.ownership_percentage !== undefined
          ? Number(primaryContrib.ownership_percentage).toFixed(1).replace(/\.0$/, "")
          : "100";
        const extraCount = eff.length - 1;
        contribCellHtml = `
          <button
            type="button"
            class="table-contributor-modal-btn contributor-pill"
            data-open-contributors-finding-id="${escapeHtml(id)}"
            title="Click to view all contributors who worked on this issue"
          >
            <span class="table-contrib-name">👤 ${escapeHtml(primaryContrib.name)}</span>
            <span class="table-contrib-pct">${pct}%</span>${extraCount > 0 ? `<span class="table-contrib-more">+${extraCount}</span>` : ''}
          </button>
        `;
      }

      tr.innerHTML = `
        <td class="py-2.5 px-2 font-mono font-bold text-slate-900 dark:text-slate-100">${escapeHtml(id)}</td>
        <td class="py-2.5 px-2"><span class="priority-badge px-2 py-0.5 rounded text-[11px] ${prioBadgeClass}">${prio}</span></td>
        <td class="py-2.5 px-2"><span class="severity-badge px-2 py-0.5 rounded text-[11px] font-bold uppercase ${sevBadgeClass}">${sev}</span></td>
        <td class="py-2.5 px-2 category-col text-slate-600 dark:text-slate-400">${escapeHtml(cat)}</td>
        <td class="py-2.5 px-2 title-col font-medium text-slate-900 dark:text-slate-100">${escapeHtml(finding.title || "Untitled")}</td>
        <td class="py-2.5 px-2 location-col font-mono text-[11px] text-slate-600 dark:text-slate-400" title="${escapeHtml(primaryLoc)}">${escapeHtml(primaryLoc)}</td>
        <td class="py-2.5 px-2 contrib-col" onclick="event.stopPropagation()">${contribCellHtml}</td>
        <td class="py-2.5 px-2 consensus-col text-center font-mono">${agentCount > 1 ? `<span class="consensus-badge px-2 py-0.5 rounded text-[11px] font-bold bg-purple-100 text-purple-800 dark:bg-purple-950 dark:text-purple-300">${agentCount} agents</span>` : '<span class="text-slate-400">1</span>'}</td>
        ${deltaCellHtml}
        <td class="py-2.5 px-2 triage-col text-right" onclick="event.stopPropagation()"></td>
      `;

      const modalBtn = tr.querySelector(".table-contributor-modal-btn");
      if (modalBtn) {
        modalBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          e.preventDefault();
          openContributorsModal("Contributors worked in the issue", eff);
        });
      }

      const triageCell = tr.querySelector(".triage-col") || tr.lastElementChild;
      const currTriage = getFindingTriageStatus(finding);
      const triageOptions = [
        { val: "OPEN", label: "Open" },
        { val: "IN_PROGRESS", label: "In Progress" },
        { val: "ACKNOWLEDGED", label: "Acknowledged" },
        { val: "FALSE_POSITIVE", label: "False Positive" },
      ];
      const currentStatusLabel = (triageOptions.find(o => o.val === currTriage) || triageOptions[0]).label;

      const printStatusSpan = document.createElement("span");
      printStatusSpan.className = "print-only-triage-status";
      printStatusSpan.textContent = currentStatusLabel;

      const triageSelect = document.createElement("select");
      triageSelect.className = "triage-status-select triage-select filter-select text-[11px] py-0.5 px-2 h-7 rounded-md font-semibold";
      triageOptions.forEach(opt => {
        const o = document.createElement("option");
        o.value = opt.val;
        o.textContent = opt.label;
        if (opt.val === currTriage) o.selected = true;
        triageSelect.appendChild(o);
      });
      triageSelect.addEventListener("change", async (e) => {
        e.stopPropagation();
        const selectedOpt = triageOptions.find(o => o.val === e.target.value);
        const saved = await persistTriageStatus(finding, e.target.value, triageSelect);
        if (saved !== false && selectedOpt) {
          printStatusSpan.textContent = selectedOpt.label;
        }
      });

      const triageWrap = document.createElement("div");
      triageWrap.className = "triage-select-wrap";
      triageWrap.appendChild(printStatusSpan);
      triageWrap.appendChild(triageSelect);
      triageCell.appendChild(triageWrap);

      tbody.appendChild(tr);

      const detailTr = document.createElement("tr");
      detailTr.className = "finding-table-detail-row table-detail-row hidden bg-slate-50/40 dark:bg-slate-900/40";
      detailTr.hidden = true;
      tr.setAttribute("aria-expanded", "false");
      const detailTd = document.createElement("td");
      detailTd.colSpan = baselineReportData ? 10 : 9;
      detailTd.className = "table-detail-cell p-4";
      detailTd.appendChild(createFindingCard(finding, `table-${idx}`));
      detailTr.appendChild(detailTd);
      tbody.appendChild(detailTr);

      tr.addEventListener("click", () => {
        const isExpanded = !detailTr.classList.contains("expanded");
        detailTr.classList.toggle("expanded", isExpanded);
        detailTr.classList.toggle("hidden", !isExpanded);
        detailTr.hidden = !isExpanded;
        tr.classList.toggle("expanded", isExpanded);
        tr.setAttribute("aria-expanded", isExpanded ? "true" : "false");
      });
    });

    table.appendChild(tbody);
    tableWrapper.appendChild(table);
    findingsContainer.appendChild(tableWrapper);
  }

  const renderFindingsTable = renderCompactTableView;

  // Contributors Worked in Issue Modal Helpers
  function openContributorsModal(titleOrFinding, contributors) {
    if (!contributorsModal) return;
    let title = "Contributors worked in the issue";
    let contribs = contributors;
    if (titleOrFinding && typeof titleOrFinding === "object" && !Array.isArray(titleOrFinding)) {
      title = titleOrFinding.title ? `Contributors: ${titleOrFinding.title}` : "Contributors worked in the issue";
      contribs = getEffectiveContributorsForFinding(titleOrFinding, currentReportData);
    } else if (typeof titleOrFinding === "string") {
      title = titleOrFinding;
    }
    if (contributorsModalTitle) contributorsModalTitle.textContent = title;
    if (contributorsModalBody) {
      contributorsModalBody.innerHTML = "";
      (contribs || []).forEach((c, index) => {
        const item = document.createElement("div");
        item.className = "contributor-modal-item";

        const pct = c.ownership_percentage !== undefined
          ? Number(c.ownership_percentage).toFixed(1).replace(/\.0$/, "")
          : "100";
        const linesOwned = Number(c.lines_owned || 0);
        const commitCount = Number(c.commit_count || c.commits_count || 1);
        const latestSha = c.latest_commit_sha ? String(c.latest_commit_sha).slice(0, 7) : null;
        const latestDate = c.latest_commit_date ? String(c.latest_commit_date).slice(0, 10) : null;
        const email = c.email || "";
        const name = c.name || "Unknown";

        item.innerHTML = `
          <div class="contributor-modal-top">
            <div class="contributor-modal-name">${index + 1}. ${escapeHtml(name)}</div>
            <div class="contributor-modal-pct">Contributed: ${pct}%</div>
            <div class="contributor-modal-provenance">
              ${linesOwned > 0 ? `<span class="prov-item" title="Blamed lines in evidence">${linesOwned} ${linesOwned === 1 ? 'line' : 'lines'}</span><span class="prov-sep"> • </span>` : ''}
              <span class="prov-item" title="Commits touching this evidence">${commitCount} ${commitCount === 1 ? 'commit' : 'commits'}</span>
              ${latestSha ? `<span class="prov-sep"> • </span><span class="prov-item prov-sha" title="Latest commit${latestDate ? ' on ' + escapeHtml(latestDate) : ''}">Latest: <code>${escapeHtml(latestSha)}</code>${latestDate ? ` (${escapeHtml(latestDate)})` : ''}</span>` : ''}
            </div>
          </div>
          <div class="contributor-modal-bottom">
            <span class="contributor-email-label">Email:</span>
            <button type="button" class="contributor-email-box" data-email="${escapeHtml(email)}" title="Click to copy email">
              <span class="email-text">${escapeHtml(email || "Not available in git log")}</span>
            </button>
            <button type="button" class="contributor-modal-filter-btn" data-contributor="${escapeHtml(c.name || '')}" title="Filter by ${escapeHtml(c.name || '')}">
              Filter
            </button>
          </div>
        `;

        const emailBtn = item.querySelector(".contributor-email-box");
        if (emailBtn && email) {
          emailBtn.addEventListener("click", async (e) => {
            e.stopPropagation();
            try {
              await navigator.clipboard.writeText(email);
              emailBtn.classList.add("contributor-email-copied");
              const span = emailBtn.querySelector(".email-text");
              if (span) span.textContent = "✓ Copied!";
              setTimeout(() => {
                emailBtn.classList.remove("contributor-email-copied");
                if (span) span.textContent = email;
              }, 1500);
            } catch (err) {
              console.error("Failed to copy email", err);
            }
          });
        }

        const filterBtn = item.querySelector(".contributor-modal-filter-btn");
        if (filterBtn) {
          filterBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            if (c.name) {
              selectSingleContributor(c.name);
            }
            closeContributorsModal();
          });
        }

        contributorsModalBody.appendChild(item);
      });
    }
    contributorsModal.classList.remove("hidden");
  }

  function closeContributorsModal() {
    if (contributorsModal) contributorsModal.classList.add("hidden");
  }

  function resetAllFilters() {
    activeThemeFilter = null;
    activeDeltaFilter = "ALL_ACTIVE";
    document.querySelectorAll(".delta-pill").forEach(p => {
      p.classList.toggle("active", p.getAttribute("data-delta-filter") === "ALL_ACTIVE");
    });
    if (searchInput) searchInput.value = "";
    if (severityFilter) severityFilter.value = "ALL";
    if (priorityFilter) priorityFilter.value = "ALL";
    if (categoryFilter) categoryFilter.value = "ALL";
    if (triageFilter) triageFilter.value = "ALL";
    selectedContributors.clear();
    if (contributorFilter) contributorFilter.value = "all";
    if (contributorSearchInput) {
      contributorSearchInput.value = "";
      if (contributorOptionsList) {
        contributorOptionsList.querySelectorAll(".multiselect-option").forEach(opt => opt.style.display = "");
      }
    }
    if (contributorDropdownMenu && !contributorDropdownMenu.classList.contains("hidden")) {
      contributorDropdownMenu.classList.add("hidden");
      if (contributorDropdownBtn) contributorDropdownBtn.setAttribute("aria-expanded", "false");
    }
    updateContributorComboboxUI();
    if (sortFilter) sortFilter.value = "PRIORITY";
    applyFindingsFilter();
    renderThemes(allThemes);
  }

  function escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function positionExportPdfDropdown() {
    if (!exportPdfMenuBtn || !exportPdfDropdown || exportPdfDropdown.classList.contains("hidden")) {
      return;
    }

    exportPdfDropdown.style.position = "";
    exportPdfDropdown.style.top = "";
    exportPdfDropdown.style.left = "";
    exportPdfDropdown.style.right = "";
    exportPdfDropdown.style.width = "";
    exportPdfDropdown.style.maxWidth = "";
    exportPdfDropdown.style.maxHeight = "";
    exportPdfDropdown.style.overflowY = "";

    const btnRect = exportPdfMenuBtn.getBoundingClientRect();
    const vw = window.innerWidth || document.documentElement.clientWidth || 1024;
    const vh = window.innerHeight || document.documentElement.clientHeight || 768;
    const topPx = Math.round(btnRect.bottom + 8);
    const maxHeightPx = Math.max(160, vh - Math.round(btnRect.bottom + 20));

    exportPdfDropdown.style.position = "fixed";
    exportPdfDropdown.style.top = `${topPx}px`;
    exportPdfDropdown.style.maxHeight = `${maxHeightPx}px`;
    exportPdfDropdown.style.overflowY = "auto";
    exportPdfDropdown.style.maxWidth = "calc(100vw - 24px)";

    if (vw <= 640) {
      exportPdfDropdown.style.left = "12px";
      exportPdfDropdown.style.right = "12px";
      exportPdfDropdown.style.width = "auto";
    } else {
      const menuWidth = Math.min(340, vw - 24);
      const idealLeft = btnRect.right - menuWidth;
      const clampedLeft = Math.max(12, Math.min(idealLeft, vw - menuWidth - 12));
      exportPdfDropdown.style.left = `${Math.round(clampedLeft)}px`;
      exportPdfDropdown.style.right = "auto";
      exportPdfDropdown.style.width = `${Math.round(menuWidth)}px`;
    }
  }

  // Event Listeners
  if (themeToggle) themeToggle.addEventListener("click", toggleTheme);
  if (exportPdfBtn) {
    exportPdfBtn.addEventListener("click", () => exportAsPdf({ includeTelemetry: false }));
  }
  if (exportPdfMenuBtn && exportPdfDropdown) {
    exportPdfMenuBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const isHidden = exportPdfDropdown.classList.toggle("hidden");
      exportPdfMenuBtn.setAttribute("aria-expanded", isHidden ? "false" : "true");
      if (!isHidden) {
        positionExportPdfDropdown();
      }
    });
    window.addEventListener("resize", positionExportPdfDropdown, { passive: true });
    window.addEventListener("scroll", positionExportPdfDropdown, { passive: true });
  }
  if (exportPdfStandardBtn) {
    exportPdfStandardBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (exportPdfDropdown) {
        exportPdfDropdown.classList.add("hidden");
        if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
      }
      exportAsPdf({ includeTelemetry: false });
    });
  }
  if (exportPdfWithTelemetryBtn) {
    exportPdfWithTelemetryBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (exportPdfDropdown) {
        exportPdfDropdown.classList.add("hidden");
        if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
      }
      exportAsPdf({ includeTelemetry: true });
    });
  }
  if (reportSelect) {
    reportSelect.addEventListener("change", (e) => {
      fetchAndRenderReport(e.target.value);
    });
  }

  if (compareReportSelect) {
    compareReportSelect.addEventListener("change", (e) => {
      loadComparisonReport(e.target.value);
    });
  }

  if (searchInput) searchInput.addEventListener("input", applyFindingsFilter);
  if (severityFilter) severityFilter.addEventListener("change", applyFindingsFilter);
  if (priorityFilter) priorityFilter.addEventListener("change", applyFindingsFilter);
  if (categoryFilter) categoryFilter.addEventListener("change", applyFindingsFilter);
  if (triageFilter) triageFilter.addEventListener("change", applyFindingsFilter);
  if (sortFilter) sortFilter.addEventListener("change", applyFindingsFilter);
  if (resetFiltersBtn) resetFiltersBtn.addEventListener("click", resetAllFilters);

  // Combobox dropdown trigger
  if (contributorDropdownBtn) {
    contributorDropdownBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!contributorDropdownMenu) return;
      const isHidden = contributorDropdownMenu.classList.toggle("hidden");
      contributorDropdownBtn.setAttribute("aria-expanded", isHidden ? "false" : "true");
      if (!isHidden && contributorSearchInput) {
        contributorSearchInput.focus();
      }
    });
  }

  // Click outside to close combobox dropdown
  document.addEventListener("click", (e) => {
    if (contributorFilterContainer && !contributorFilterContainer.contains(e.target)) {
      if (contributorDropdownMenu && !contributorDropdownMenu.classList.contains("hidden")) {
        contributorDropdownMenu.classList.add("hidden");
        if (contributorDropdownBtn) contributorDropdownBtn.setAttribute("aria-expanded", "false");
      }
    }
  });

  // Combobox search input
  if (contributorSearchInput) {
    contributorSearchInput.addEventListener("input", (e) => {
      const q = (e.target.value || "").toLowerCase().trim();
      if (!contributorOptionsList) return;
      contributorOptionsList.querySelectorAll(".multiselect-option").forEach(opt => {
        const name = (opt.getAttribute("data-name") || "").toLowerCase();
        const text = opt.textContent.toLowerCase();
        opt.style.display = (!q || name.includes(q) || text.includes(q)) ? "" : "none";
      });
    });
  }

  // Combobox Select All
  if (contributorSelectAllBtn) {
    contributorSelectAllBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!contributorOptionsList) return;
      contributorOptionsList.querySelectorAll(".multiselect-option").forEach(opt => {
        if (opt.style.display !== "none") {
          const name = opt.getAttribute("data-name");
          if (name) selectedContributors.add(name);
        }
      });
      updateContributorComboboxUI();
      applyFindingsFilter();
    });
  }

  // Clear contributors handler
  const handleClearContributors = (e) => {
    if (e) e.stopPropagation();
    selectedContributors.clear();
    if (contributorFilter) contributorFilter.value = "all";
    if (contributorSearchInput) {
      contributorSearchInput.value = "";
      if (contributorOptionsList) {
        contributorOptionsList.querySelectorAll(".multiselect-option").forEach(opt => opt.style.display = "");
      }
    }
    updateContributorComboboxUI();
    applyFindingsFilter();
  };

  if (contributorClearBtn) contributorClearBtn.addEventListener("click", handleClearContributors);
  if (contributorDropdownClearBtn) contributorDropdownClearBtn.addEventListener("click", handleClearContributors);
  if (clearContributorFilterBtn) clearContributorFilterBtn.addEventListener("click", handleClearContributors);

  if (contributorFilter) {
    contributorFilter.addEventListener("change", () => {
      if (contributorFilter.value === "all") {
        selectedContributors.clear();
      } else {
        selectedContributors.clear();
        Array.from(contributorFilter.selectedOptions).forEach(opt => {
          if (opt.value && opt.value !== "all") selectedContributors.add(opt.value);
        });
      }
      updateContributorComboboxUI();
      applyFindingsFilter();
    });
  }

  // Contributors Modal Events
  if (contributorsModalCloseBtn) contributorsModalCloseBtn.addEventListener("click", closeContributorsModal);
  if (contributorsModal) {
    contributorsModal.addEventListener("click", (e) => {
      if (e.target === contributorsModal) closeContributorsModal();
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeContributorsModal();
      if (contributorDropdownMenu && !contributorDropdownMenu.classList.contains("hidden")) {
        contributorDropdownMenu.classList.add("hidden");
        if (contributorDropdownBtn) contributorDropdownBtn.setAttribute("aria-expanded", "false");
      }
    }
  });
  if (clearThemeFilterBtn) {
    clearThemeFilterBtn.addEventListener("click", () => {
      activeThemeFilter = null;
      applyFindingsFilter();
      renderThemes(allThemes);
    });
  }

  // Delta Filter Pills
  document.querySelectorAll(".delta-pill").forEach(pill => {
    pill.addEventListener("click", () => {
      document.querySelectorAll(".delta-pill").forEach(p => p.classList.remove("active"));
      pill.classList.add("active");
      activeDeltaFilter = pill.getAttribute("data-delta-filter") || "ALL_ACTIVE";
      applyFindingsFilter();
    });
  });

  // View Mode Switcher
  document.querySelectorAll(".view-mode-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".view-mode-btn").forEach(b => {
        b.classList.remove("active");
        b.setAttribute("aria-pressed", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-pressed", "true");
      activeViewMode = btn.getAttribute("data-view-mode") || "card";
      applyFindingsFilter();
    });
  });

  // Expand / Collapse All Code Evidence Accordions
  if (toggleAllEvidenceBtn) {
    toggleAllEvidenceBtn.addEventListener("click", () => {
      allEvidenceExpanded = !allEvidenceExpanded;
      const scope = findingsContainer || document;
      scope.querySelectorAll(".finding-card details, details.evidence-excerpt-details").forEach(detailsEl => {
        detailsEl.open = allEvidenceExpanded;
        if (allEvidenceExpanded) {
          detailsEl.setAttribute("open", "");
        } else {
          detailsEl.removeAttribute("open");
        }
      });
      updateToggleAllEvidenceBtnUI();
    });
  }

  // Click-to-filter on Severity Cards & Legend Items
  document.querySelectorAll(".sev-card, .sev-legend-item").forEach(btn => {
    btn.addEventListener("click", () => {
      const sev = btn.getAttribute("data-severity");
      if (severityFilter && sev) {
        severityFilter.value = sev;
        applyFindingsFilter();
        const findingsSection = document.getElementById("findings-container");
        if (findingsSection) {
          findingsSection.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }
    });
  });

  // Click-to-filter on Priority Cards & Guide Items
  document.querySelectorAll(".prio-card[data-priority], .prio-guide-row").forEach(btn => {
    btn.addEventListener("click", () => {
      const prio = btn.getAttribute("data-priority");
      if (priorityFilter && prio) {
        priorityFilter.value = prio;
        applyFindingsFilter();
        const findingsSection = document.getElementById("findings-container");
        if (findingsSection) {
          findingsSection.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }
    });
  });

  // Click-to-filter on Scorecard Tabs
  document.querySelectorAll(".scorecard-tab").forEach(tab => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".scorecard-tab").forEach(t => {
        t.classList.remove("active");
      });
      tab.classList.add("active");
      activeScorecardFilter = tab.getAttribute("data-scorecard-filter") || "ALL";
      if (currentReportData) {
        renderDisciplineScorecard(currentReportData.agent_executions);
      }
    });
  });

  // Toggle Telemetry Panel Collapse
  if (toggleTelemetryBtn && telemetryTableWrapper) {
    toggleTelemetryBtn.addEventListener("click", () => {
      const isCollapsed = telemetryTableWrapper.classList.toggle("hidden");
      telemetryTableWrapper.classList.toggle("is-collapsed", isCollapsed);
      telemetryTableWrapper.hidden = isCollapsed;
      if (telemetryPanelSection) {
        telemetryPanelSection.classList.toggle("is-collapsed", isCollapsed);
      }
      toggleTelemetryBtn.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
      const iconSpan = toggleTelemetryBtn.querySelector(".collapse-toggle-icon");
      const labelSpan = toggleTelemetryBtn.querySelector(".collapse-toggle-label");
      if (iconSpan) {
        iconSpan.textContent = isCollapsed ? "▾" : "▴";
      }
      if (labelSpan) {
        labelSpan.textContent = isCollapsed ? "Expand" : "Collapse";
      } else {
        toggleTelemetryBtn.textContent = isCollapsed ? "▾ Expand" : "▴ Collapse";
      }
    });
  }

  // =========================================================================
  // Section Documentation Modal Controller & docs.json Loader
  // =========================================================================
  let sectionDocsCache = null;

  async function loadSectionDocs() {
    if (sectionDocsCache) return sectionDocsCache;
    try {
      const response = await fetch("docs.json", { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      sectionDocsCache = await response.json();
      return sectionDocsCache;
    } catch (err) {
      console.error("Failed to load section docs:", err);
      return null;
    }
  }

  function renderDocModal(doc) {
    const modal = document.getElementById("section-doc-modal");
    const modalTitle = document.getElementById("doc-modal-title");
    const modalBadge = document.getElementById("doc-modal-badge");
    const modalBody = document.getElementById("doc-modal-body");
    if (!modal || !modalBody) return;

    if (modalTitle) modalTitle.textContent = doc.title || "Section Documentation";
    if (modalBadge) modalBadge.textContent = doc.dashboard || "Section Guide";

    let html = "";
    if (doc.what_it_is) {
      html += `
        <div class="doc-modal-section">
          <h4 class="doc-section-heading">What This Section Is</h4>
          <p class="doc-section-text">${escapeHtml(doc.what_it_is)}</p>
        </div>
      `;
    }

    if (Array.isArray(doc.what_it_represents) && doc.what_it_represents.length > 0) {
      html += `
        <div class="doc-modal-section">
          <h4 class="doc-section-heading">What Information It Represents</h4>
          <ul class="doc-section-list">
            ${doc.what_it_represents.map(item => `<li>${escapeHtml(item)}</li>`).join("")}
          </ul>
        </div>
      `;
    }

    if (doc.formula_or_logic) {
      const formulaItems = Array.isArray(doc.formula_or_logic)
        ? doc.formula_or_logic.map(item => `<div>${escapeHtml(item)}</div>`).join("")
        : `<div>${escapeHtml(doc.formula_or_logic)}</div>`;
      html += `
        <div class="doc-modal-section">
          <h4 class="doc-section-heading">Formula &amp; Evaluation Logic</h4>
          <div class="doc-formula-box">
            ${formulaItems}
          </div>
        </div>
      `;
    }

    if (Array.isArray(doc.what_it_does) && doc.what_it_does.length > 0) {
      html += `
        <div class="doc-modal-section">
          <h4 class="doc-section-heading">What It Does &amp; How to Use It</h4>
          <ul class="doc-section-list">
            ${doc.what_it_does.map(item => `<li>${escapeHtml(item)}</li>`).join("")}
          </ul>
        </div>
      `;
    }

    if (doc.how_to_use_tip) {
      const tipText = String(doc.how_to_use_tip).trim();
      html += `<div class="doc-tip-banner doc-pro-tip"><div class="doc-tip-icon">💡</div><div class="doc-tip-content"><span class="doc-tip-label font-bold">PRO TIP:</span> ${escapeHtml(tipText)}</div></div>`;
    }

    modalBody.innerHTML = html;
    modal.classList.remove("hidden");
  }

  function closeDocModal() {
    const modal = document.getElementById("section-doc-modal");
    if (modal) {
      modal.classList.add("hidden");
    }
  }

  function formatErrorMessage(rawMessage) {
    if (!rawMessage) return "No message details reported.";
    try {
      const parsed = JSON.parse(rawMessage);
      return JSON.stringify(parsed, null, 2);
    } catch {
      return rawMessage;
    }
  }

  function openStatusModal(agentName, disciplineName, status, duration, message, provider, model) {
    const modal = document.getElementById("status-message-modal");
    if (!modal) return;

    const modalBadge = document.getElementById("status-modal-badge");
    const modalTitle = document.getElementById("status-modal-title");
    const modalSubtitle = document.getElementById("status-modal-subtitle");
    const modalTiming = document.getElementById("status-modal-timing");
    const modalMessage = document.getElementById("status-modal-message");

    const st = (status || "FAILED").toUpperCase();
    if (modalBadge) {
      modalBadge.textContent = st;
      modalBadge.className = `status-modal-badge status-badge-${(status || "failed").toLowerCase()}`;
    }

    if (modalTitle) {
      modalTitle.textContent = "Agent Execution Message";
    }

    const disc = disciplineName || formatAgentTitle(agentName);
    const subtitleParts = [disc];
    if (agentName) subtitleParts.push(agentName);
    const cleanProv = cleanMetaStr(provider);
    const cleanMod = cleanMetaStr(model);
    if (cleanProv && cleanMod) {
      subtitleParts.push(`${cleanProv} / ${cleanMod}`);
    } else if (cleanMod) {
      subtitleParts.push(cleanMod);
    } else if (cleanProv) {
      subtitleParts.push(cleanProv);
    }
    if (duration) subtitleParts.push(duration);
    if (modalSubtitle) {
      modalSubtitle.textContent = subtitleParts.join(" · ");
    }

    if (modalTiming) {
      modalTiming.textContent = duration ? `Failed after ${duration}` : "";
    }

    if (modalMessage) {
      modalMessage.textContent = formatErrorMessage(message);
    }

    modal.classList.remove("hidden");
  }

  function closeStatusModal() {
    const modal = document.getElementById("status-message-modal");
    if (modal) {
      modal.classList.add("hidden");
    }
  }

  async function copyStatusMessage() {
    const modalMessage = document.getElementById("status-modal-message");
    const copyBtn = document.getElementById("status-modal-copy-btn");
    const copyText = copyBtn ? copyBtn.querySelector(".status-copy-text") : null;
    if (!modalMessage) return;

    const textToCopy = modalMessage.textContent || "";
    try {
      await navigator.clipboard.writeText(textToCopy);
      if (copyText) {
        const originalText = copyText.textContent;
        copyText.textContent = "Copied!";
        if (copyBtn) copyBtn.classList.add("copied");
        setTimeout(() => {
          copyText.textContent = originalText;
          if (copyBtn) copyBtn.classList.remove("copied");
        }, 2000);
      }
    } catch (err) {
      const ta = document.createElement("textarea");
      ta.value = textToCopy;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        if (copyText) {
          const originalText = copyText.textContent;
          copyText.textContent = "Copied!";
          if (copyBtn) copyBtn.classList.add("copied");
          setTimeout(() => {
            copyText.textContent = originalText;
            if (copyBtn) copyBtn.classList.remove("copied");
          }, 2000);
        }
      } catch (e) {
        console.error("Copy failed", e);
      }
      document.body.removeChild(ta);
    }
  }

  document.addEventListener("click", async (event) => {
    const statusBtn = event.target.closest(".status-message-btn");
    if (statusBtn) {
      event.preventDefault();
      event.stopPropagation();
      const agentName = statusBtn.getAttribute("data-agent-name") || "";
      const disciplineName = statusBtn.getAttribute("data-discipline-name") || "";
      const status = statusBtn.getAttribute("data-agent-status") || "failed";
      const duration = statusBtn.getAttribute("data-agent-duration") || "";
      const provider = statusBtn.getAttribute("data-agent-provider") || "";
      const model = statusBtn.getAttribute("data-agent-model") || "";
      const message = statusBtn.getAttribute("data-status-message") || "";
      openStatusModal(agentName, disciplineName, status, duration, message, provider, model);
      return;
    }

    const statusCloseBtn = event.target.closest("#status-modal-close-btn, #status-modal-dismiss-btn");
    if (statusCloseBtn) {
      event.preventDefault();
      closeStatusModal();
      return;
    }

    const statusCopyBtn = event.target.closest("#status-modal-copy-btn");
    if (statusCopyBtn) {
      event.preventDefault();
      copyStatusMessage();
      return;
    }

    const statusModal = document.getElementById("status-message-modal");
    if (statusModal && !statusModal.classList.contains("hidden")) {
      const card = statusModal.querySelector(".status-modal-card");
      if (card && !card.contains(event.target)) {
        closeStatusModal();
      }
    }

    const btn = event.target.closest(".section-info-btn");
    if (btn) {
      event.preventDefault();
      event.stopPropagation();
      const docKey = btn.getAttribute("data-doc-key");
      if (!docKey) return;
      const docsData = await loadSectionDocs();
      if (docsData && docsData.sections && docsData.sections[docKey]) {
        renderDocModal(docsData.sections[docKey]);
      }
      return;
    }

    const closeBtn = event.target.closest("#doc-modal-close-btn");
    if (closeBtn) {
      event.preventDefault();
      closeDocModal();
      return;
    }

    const modal = document.getElementById("section-doc-modal");
    if (modal && !modal.classList.contains("hidden")) {
      const card = modal.querySelector(".doc-modal-card");
      if (card && !card.contains(event.target)) {
        closeDocModal();
      }
    }

    if (exportPdfDropdown && !exportPdfDropdown.classList.contains("hidden")) {
      if (!exportPdfDropdown.contains(event.target) && (!exportPdfMenuBtn || !exportPdfMenuBtn.contains(event.target))) {
        exportPdfDropdown.classList.add("hidden");
        if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
      }
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeDocModal();
      closeStatusModal();
      if (exportPdfDropdown) {
        exportPdfDropdown.classList.add("hidden");
        if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
      }
    }
  });

  // Initialize
  initTheme();
  loadManifest();

})();
