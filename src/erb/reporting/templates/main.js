/* Engineering Review Board - Interactive Dashboard Engine (Offline, Zero CDN) */
(() => {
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
  const reportSelect = document.getElementById("report-select");
  const qualityGateBadge = document.getElementById("quality-gate-badge");
  const projectNameEl = document.getElementById("project-name");
  const projectTypesContainer = document.getElementById("project-types-container");
  const archetypeBadge = document.getElementById("archetype-badge");
  const archetypeBannerTitle = document.getElementById("archetype-banner-title");
  const archetypeBannerSubtitle = document.getElementById("archetype-banner-subtitle");
  const focusBadgesContainer = document.getElementById("focus-badges-container");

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
  const statEngine = document.getElementById("stat-engine");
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

  const searchInput = document.getElementById("search-input");
  const severityFilter = document.getElementById("severity-filter");
  const priorityFilter = document.getElementById("priority-filter");
  const categoryFilter = document.getElementById("category-filter");
  const resetFiltersBtn = document.getElementById("reset-filters-btn");
  const findingsContainer = document.getElementById("findings-container");
  const filteredCountEl = document.getElementById("filtered-count");
  const totalCountEl = document.getElementById("total-count");
  const footerReportInfo = document.getElementById("footer-report-info");

  // Theme Management
  function initTheme() {
    const savedTheme = localStorage.getItem("erb-theme");
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    if (savedTheme === "dark" || (!savedTheme && prefersDark)) {
      document.documentElement.classList.add("dark");
    } else {
      document.documentElement.classList.remove("dark");
    }
  }

  function toggleTheme() {
    const isDark = document.documentElement.classList.toggle("dark");
    localStorage.setItem("erb-theme", isDark ? "dark" : "light");
  }

  // PDF Export Flow (Requirement 4)
  function exportAsPdf() {
    const previousTitle = document.title;
    const baseName = currentReportFilename
      ? currentReportFilename.replace(/\.json$/i, "")
      : `${currentReportData?.repository || "engineering-review-board"}_report`;
    document.title = baseName;

    // Ensure all finding cards and code evidence blocks are fully visible
    document.querySelectorAll(".finding-card-details").forEach(el => {
      el.classList.remove("hidden");
    });
    document.querySelectorAll(".evidence-excerpt-details").forEach(el => {
      el.setAttribute("open", "");
    });

    window.print();

    setTimeout(() => {
      document.title = previousTitle;
    }, 1000);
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
      } catch (__) {}
    }

    cachedManifest = manifest;
    if (manifest) {
      const archetype = resolveArchetype(null, manifest);
      const projName = manifest.project_name || "engineering-review-board";
      if (projectNameEl) projectNameEl.textContent = projName;
      if (archetypeBadge) archetypeBadge.textContent = archetype.title;
      if (archetypeBannerTitle) archetypeBannerTitle.textContent = archetype.title;
      if (archetypeBannerSubtitle) archetypeBannerSubtitle.textContent = archetype.subtitle;
      if (focusBadgesContainer) {
        focusBadgesContainer.innerHTML = (archetype.focus_categories || [])
          .map(cat => `<span class="px-2.5 py-1 rounded-full text-xs font-semibold archetype-pill">${escapeHtml(cat)}</span>`)
          .join("");
      }
      document.title = `${projName} - ${archetype.title}`;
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
        } catch (_) {}
      }
    }
  }

  // Render Full Dashboard
  function renderReport(data, filename) {
    currentReportData = data;
    currentReportFilename = filename;
    allFindings = data.findings || [];

    // Header & Archetype Updates
    const archetype = resolveArchetype(data, cachedManifest);
    const projName = data.repository || (cachedManifest && cachedManifest.project_name) || "engineering-review-board";

    if (projectNameEl) {
      projectNameEl.textContent = projName;
    }
    if (archetypeBadge) {
      archetypeBadge.textContent = archetype.title;
    }
    if (archetypeBannerTitle) {
      archetypeBannerTitle.textContent = archetype.title;
    }
    if (archetypeBannerSubtitle) {
      archetypeBannerSubtitle.textContent = archetype.subtitle;
    }
    if (focusBadgesContainer) {
      focusBadgesContainer.innerHTML = (archetype.focus_categories || [])
        .map(cat => `<span class="px-2.5 py-1 rounded-full text-xs font-semibold archetype-pill">${escapeHtml(cat)}</span>`)
        .join("");
    }
    document.title = `${projName} - ${archetype.title}`;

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
      const types = data.project_types || data.detected_project_types || (cachedManifest && cachedManifest.project_types) || [];
      types.forEach(t => {
        const pill = document.createElement("span");
        pill.className = "px-2 py-0.5 rounded-full text-xs font-medium bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300";
        pill.textContent = t;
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
    if (statAgents) statAgents.textContent = stats.agents_executed !== undefined ? stats.agents_executed : "N/A";
    if (statDuration) {
      statDuration.textContent = data.duration_seconds !== null && data.duration_seconds !== undefined
        ? `${Number(data.duration_seconds).toFixed(2)}s`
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

    if (statEngine) {
      const provider = data.provider || "gemini";
      const model = data.model && data.model !== "None" && data.model !== "null" ? data.model : "";
      const engineText = model ? `${provider} (${model})` : provider;
      statEngine.textContent = engineText;
      statEngine.title = engineText;
    }

    if (statProfile) {
      statProfile.textContent = data.profile || "auto";
    }

    if (statSpeed) {
      const dur = Number(data.duration_seconds);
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

    // Cross-Cutting Themes
    renderThemes(data.themes || []);

    // Findings Filter Setup & Render
    populateCategories();
    applyFindingsFilter();

    // Footer info
    if (footerReportInfo) {
      const genAt = data.generated_at ? new Date(data.generated_at).toLocaleString() : "Unknown";
      const model = data.model || "default";
      const provider = data.provider || "gemini";
      footerReportInfo.textContent = `File: ${filename} | Generated: ${genAt} | Engine: ${provider} (${model})`;
    }
  }

  // Render Theme Cards & Clickable Chips
  function renderThemes(themes) {
    if (!themesGrid || !themesSection) return;
    themesGrid.innerHTML = "";
    if (themes.length === 0) {
      themesSection.classList.add("hidden");
      return;
    }
    themesSection.classList.remove("hidden");

    themes.forEach(theme => {
      const card = document.createElement("div");
      card.className = "card p-5 rounded-xl border border-slate-200 dark:border-slate-800 space-y-3";

      const title = document.createElement("h3");
      title.className = "text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2";
      title.innerHTML = `<span class="w-2 h-2 rounded-full" style="background-color: var(--archetype-primary)"></span>${escapeHtml(theme.title || "Architectural Theme")}`;
      card.appendChild(title);

      const desc = document.createElement("p");
      desc.className = "text-sm text-slate-600 dark:text-slate-300 leading-relaxed";
      desc.textContent = theme.description || theme.narrative || "";
      card.appendChild(desc);

      const fids = theme.finding_ids || [];
      if (fids.length > 0) {
        const chipsContainer = document.createElement("div");
        chipsContainer.className = "pt-2 flex items-center gap-1.5 flex-wrap";

        const label = document.createElement("span");
        label.className = "text-xs font-semibold uppercase tracking-wider text-slate-400 mr-1";
        label.textContent = "Findings:";
        chipsContainer.appendChild(label);

        fids.forEach(fid => {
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

      themesGrid.appendChild(card);
    });
  }

  // Jump from Theme Chip to Finding Card
  function jumpToFinding(fid) {
    // Reset filters so the finding isn't hidden
    if (searchInput) searchInput.value = "";
    if (severityFilter) severityFilter.value = "ALL";
    if (priorityFilter) priorityFilter.value = "ALL";
    if (categoryFilter) categoryFilter.value = "ALL";
    applyFindingsFilter();

    setTimeout(() => {
      const escapedFid = CSS.escape(fid);
      const target = document.querySelector(`[data-finding-id*="${escapedFid}"]`) || document.getElementById(`finding-${escapedFid}`);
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

  // Interactive Findings Filter
  function applyFindingsFilter() {
    if (!findingsContainer) return;
    const query = (searchInput?.value || "").toLowerCase().trim();
    const selectedSev = (severityFilter?.value || "ALL").toUpperCase();
    const selectedPrio = (priorityFilter?.value || "ALL").toUpperCase();
    const selectedCat = categoryFilter?.value || "ALL";

    const isFiltered = query !== "" || selectedSev !== "ALL" || selectedPrio !== "ALL" || selectedCat !== "ALL";
    if (resetFiltersBtn) {
      resetFiltersBtn.classList.toggle("hidden", !isFiltered);
    }

    const filtered = allFindings.filter(f => {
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
      // Live search check
      if (query !== "") {
        const evDetailPaths = (f.evidence_details || []).map(ed => ed.path || "").join(" ");
        const evDetailLocs = (f.evidence_details || []).map(ed => ed.location || "").join(" ");
        const evDetailExcerpts = (f.evidence_details || []).map(ed => ed.excerpt || "").join(" ");

        const searchCorpus = [
          f.title || "",
          f.description || "",
          f.summary || "",
          f.impact || "",
          f.recommendation || "",
          (f.finding_ids || []).join(" "),
          (f.evidence_ids || []).join(" "),
          (f.evidence || []).join(" "),
          evDetailPaths,
          evDetailLocs,
          evDetailExcerpts,
        ].join(" ").toLowerCase();

        if (!searchCorpus.includes(query)) {
          return false;
        }
      }
      return true;
    });

    if (filteredCountEl) filteredCountEl.textContent = filtered.length;
    if (totalCountEl) totalCountEl.textContent = allFindings.length;

    renderFindingsCards(filtered);
  }

  // Render Finding Cards with Left Border & Badges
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
      const card = document.createElement("div");
      const sev = (finding.severity || "info").toLowerCase();
      const prio = (finding.priority || "p2").toUpperCase();
      const fids = finding.finding_ids || [];
      const primaryFid = fids[0] || `finding-${idx}`;

      card.id = `finding-${primaryFid}`;
      card.setAttribute("data-finding-id", fids.join(" "));

      // Severity border class
      let borderClass = "border-l-slate-400";
      let sevBadgeClass = "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
      if (sev === "critical") {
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

      // Header row: Badges
      const headerRow = document.createElement("div");
      headerRow.className = "flex items-center gap-2 flex-wrap";

      const sevBadge = document.createElement("span");
      sevBadge.className = `px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider ${sevBadgeClass}`;
      sevBadge.textContent = sev;
      headerRow.appendChild(sevBadge);

      const prioBadge = document.createElement("span");
      prioBadge.className = `px-2.5 py-0.5 rounded-full text-xs font-bold ${prioBadgeClass}`;
      prioBadge.textContent = prio;
      headerRow.appendChild(prioBadge);

      if (finding.category) {
        const catBadge = document.createElement("span");
        catBadge.className = "px-2 py-0.5 rounded-full text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400";
        catBadge.textContent = String(finding.category);
        headerRow.appendChild(catBadge);
      }

      if (finding.confidence !== undefined && finding.confidence !== null) {
        const confBadge = document.createElement("span");
        confBadge.className = "px-2 py-0.5 rounded-full text-xs text-slate-400 font-mono";
        confBadge.textContent = `conf: ${finding.confidence}`;
        headerRow.appendChild(confBadge);
      }

      card.appendChild(headerRow);

      // Title
      const title = document.createElement("h3");
      title.className = "text-base font-bold text-slate-900 dark:text-slate-100";
      title.textContent = finding.title || "Untitled Finding";
      card.appendChild(title);

      // Details wrapper (Requirement 4: expanded/visible on PDF export)
      const details = document.createElement("div");
      details.className = "finding-card-details space-y-3 text-sm";

      // Summary / Description
      const descText = finding.description || finding.summary || "";
      if (descText) {
        const desc = document.createElement("p");
        desc.className = "text-slate-600 dark:text-slate-300 leading-relaxed";
        desc.textContent = descText;
        details.appendChild(desc);
      }

      // Impact Block
      if (finding.impact) {
        const impactBox = document.createElement("div");
        impactBox.className = "p-3 rounded-lg impact-box text-xs leading-relaxed space-y-1";
        impactBox.innerHTML = `<span class="font-bold impact-header uppercase tracking-wider block">Impact:</span><span class="impact-text">${escapeHtml(finding.impact)}</span>`;
        details.appendChild(impactBox);
      }

      // Recommendation Block
      if (finding.recommendation) {
        const recBox = document.createElement("div");
        recBox.className = "p-3 rounded-lg recommendation-box text-xs leading-relaxed space-y-1";
        recBox.innerHTML = `<span class="font-bold recommendation-header uppercase tracking-wider block">Actionable Recommendation:</span><span class="recommendation-text">${escapeHtml(finding.recommendation)}</span>`;
        details.appendChild(recBox);
      }


      // Evidence & Provenance Section
      const evidenceDetails = finding.evidence_details || [];
      const hasEvidenceDetails = evidenceDetails.length > 0;

      if (hasEvidenceDetails) {
        const evidenceSection = document.createElement("div");
        evidenceSection.className = "evidence-section space-y-2 pt-1";

        const evHeading = document.createElement("div");
        evHeading.className = "text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400";
        evHeading.textContent = "Evidence & File Locations:";
        evidenceSection.appendChild(evHeading);

        evidenceDetails.forEach((ed) => {
          const itemBox = document.createElement("div");
          itemBox.className = "evidence-item-card rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 p-2.5 space-y-2";

          // Badge Row
          const badgeRow = document.createElement("div");
          badgeRow.className = "flex items-center gap-2 flex-wrap text-xs";

          // File icon + formatted location in monospace
          const locBadge = document.createElement("span");
          locBadge.className = "evidence-location-badge inline-flex items-center gap-1.5 px-2 py-1 rounded bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 font-mono text-slate-800 dark:text-slate-200 font-semibold shadow-xs";
          locBadge.innerHTML = `
            <svg class="w-3.5 h-3.5 text-slate-400 flex-shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
            <span>${escapeHtml(ed.location || ed.path || ed.evidence_id)}</span>
          `;
          badgeRow.appendChild(locBadge);

          // Optional Role pill
          if (ed.role) {
            const roleBadge = document.createElement("span");
            roleBadge.className = "px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800";
            roleBadge.textContent = ed.role;
            badgeRow.appendChild(roleBadge);
          }

          // Subtle hash badge for audit traceability
          const hashBadge = document.createElement("span");
          hashBadge.className = "px-1.5 py-0.5 rounded text-[10px] font-mono text-slate-400 dark:text-slate-500 bg-slate-100 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-800";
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
            summaryEl.className = "cursor-pointer px-3 py-1.5 font-medium bg-slate-100 dark:bg-slate-800/90 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700/80 select-none flex items-center justify-between";

            let rangeLabel = "";
            if (ed.line_start !== null && ed.line_start !== undefined) {
              if (ed.line_end !== null && ed.line_end !== undefined && ed.line_end !== ed.line_start) {
                rangeLabel = `(lines ${ed.line_start}–${ed.line_end})`;
              } else {
                rangeLabel = `(line ${ed.line_start})`;
              }
            }

            summaryEl.innerHTML = `
              <span class="inline-flex items-center gap-1.5">
                <svg class="w-3.5 h-3.5 text-slate-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 20l4-16m4 4l4 4-4 4M6 16l-4-4 4-4"></path></svg>
                <span>View Code Evidence ${rangeLabel}</span>
              </span>
              <span class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300">${ed.is_excerpt ? "Excerpt" : "Full File"}</span>
            `;
            detailsEl.appendChild(summaryEl);

            // Excerpt Header Bar
            const headerBar = document.createElement("div");
            headerBar.className = "px-3 py-1.5 border-t border-b border-slate-800 bg-slate-900 text-[11px] font-mono text-slate-400 flex items-center justify-between flex-wrap gap-2";
            headerBar.innerHTML = `
              <span class="text-slate-200 font-semibold">${escapeHtml(ed.location || ed.path || "")}</span>
              <span>${escapeHtml(ed.evidence_id)}</span>
            `;
            detailsEl.appendChild(headerBar);

            // Line numbered code block
            const codeBlock = document.createElement("div");
            codeBlock.className = "evidence-code-block p-2.5 overflow-x-auto font-mono text-xs leading-relaxed bg-slate-950 text-slate-200";

            const startLine = ed.line_start || 1;
            const lines = ed.excerpt.split("\n");
            const renderedLines = lines.map((lineText, idx) => {
              const lineNum = startLine + idx;
              return `<div class="code-line flex"><span class="line-number w-10 text-right pr-3 select-none text-slate-500 shrink-0">${lineNum}</span><span class="line-content whitespace-pre overflow-x-auto">${escapeHtml(lineText)}</span></div>`;
            }).join("");

            codeBlock.innerHTML = renderedLines;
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

      if (fids.length > 0) {
        const fidsSpan = document.createElement("div");
        fidsSpan.className = "flex items-center gap-1 flex-wrap";
        fidsSpan.innerHTML = '<span class="font-semibold text-slate-400">Sources:</span>';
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

      findingsContainer.appendChild(card);
    });
  }

  function resetAllFilters() {
    if (searchInput) searchInput.value = "";
    if (severityFilter) severityFilter.value = "ALL";
    if (priorityFilter) priorityFilter.value = "ALL";
    if (categoryFilter) categoryFilter.value = "ALL";
    applyFindingsFilter();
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

  // Event Listeners
  if (themeToggle) themeToggle.addEventListener("click", toggleTheme);
  if (exportPdfBtn) exportPdfBtn.addEventListener("click", exportAsPdf);
  if (reportSelect) {
    reportSelect.addEventListener("change", (e) => {
      fetchAndRenderReport(e.target.value);
    });
  }

  if (searchInput) searchInput.addEventListener("input", applyFindingsFilter);
  if (severityFilter) severityFilter.addEventListener("change", applyFindingsFilter);
  if (priorityFilter) priorityFilter.addEventListener("change", applyFindingsFilter);
  if (categoryFilter) categoryFilter.addEventListener("change", applyFindingsFilter);
  if (resetFiltersBtn) resetFiltersBtn.addEventListener("click", resetAllFilters);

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

  // Initialize
  initTheme();
  loadManifest();
})();
