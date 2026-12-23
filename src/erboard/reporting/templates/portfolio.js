/**
 * ERBoard - Portfolio & Hiring Signals Dashboard Client Logic
 * Handles Individual Report and Consolidated (All Reports) multi-run views,
 * stakeholder perspective lenses, 18-dimension matrix filtering, search,
 * Markdown export, and theme switching.
 */

(function () {
  "use strict";

  // Application State
  let currentMode = "individual"; // "individual" | "consolidated"
  let activeReportData = null;
  let consolidatedReportData = null;
  let activeStackFilterQuery = null;
  let manifestData = null;
  let allReportsCache = new Map(); // filename -> parsed report JSON

  let activeStatusFilter = "ALL";
  let activeDimensionFilter = "ALL";
  let activeContributorFilter = "all";
  let searchQuery = "";
  let sortCriteria = "status-strength";
  let activeLens = null; // null | "executive" | "recruiter" | "architect"
  let isCompactView = false;
  let allExcerptsExpanded = false;
  let activeReportFilename = "";

  // DOM Elements
  const viewModeSelector = document.getElementById("portfolio-view-mode");
  const reportSelector = document.getElementById("portfolio-report-selector");
  const copyMarkdownBtn = document.getElementById("copy-markdown-btn");
  const exportPdfMenuBtn = document.getElementById("export-pdf-menu-btn");
  const pdfExportDropdownWrap = document.querySelector(".pdf-export-dropdown-wrap");
  const exportPdfDropdown = document.getElementById("export-pdf-dropdown");
  const exportPdfStandardBtn = document.getElementById("export-pdf-standard-btn");
  const exportPdfWithTelemetryBtn = document.getElementById("export-pdf-with-telemetry-btn");
  const chunkTelemetrySection = document.getElementById("chunk-telemetry-section");
  const chunkTelemetrySubtitle = document.getElementById("chunk-telemetry-subtitle");
  const toggleChunkTelemetryBtn = document.getElementById("toggle-chunk-telemetry-btn");
  const chunkTelemetryTableWrapper = document.getElementById("chunk-telemetry-table-wrapper");
  const chunkTelemetryTableHead = document.getElementById("chunk-telemetry-table-head");
  const chunkTelemetryTableBody = document.getElementById("chunk-telemetry-table-body");
  const chunkTelemetryTableFoot = document.getElementById("chunk-telemetry-table-foot");
  const themeToggleBtn = document.getElementById("theme-toggle");

  const consolidatedBanner = document.getElementById("consolidated-banner");
  const consolidatedReportCount = document.getElementById("consolidated-report-count");

  const projectTypesContainer = document.getElementById("project-types-container");
  const fpTimestamp = document.getElementById("fp-timestamp");
  const fpFiles = document.getElementById("fp-files");
  const fpLines = document.getElementById("fp-lines");
  const fpTokens = document.getElementById("fp-tokens");
  const fpLockfile = document.getElementById("fp-lockfile");
  const fpDuration = document.getElementById("fp-duration");
  const fpProviderLabel = document.getElementById("fp-provider-label");
  const fpEngine = document.getElementById("fp-engine");

  const portfolioFooter = document.getElementById("portfolio-footer");
  const footerFileName = document.getElementById("footer-file-name");
  const footerGeneratedAt = document.getElementById("footer-generated-at");
  const footerProviderLabel = document.getElementById("footer-provider-label");
  const footerEngineName = document.getElementById("footer-engine-name");
  const footerMeta = document.getElementById("portfolio-footer-meta");

  const kpiDemonstrated = document.getElementById("kpi-demonstrated-count");
  const kpiPotential = document.getElementById("kpi-potential-count");
  const kpiGap = document.getElementById("kpi-gap-count");
  const kpiUnknown = document.getElementById("kpi-unknown-count");

  const kpiCards = {
    DEMONSTRATED: document.getElementById("kpi-card-demonstrated"),
    POTENTIAL: document.getElementById("kpi-card-potential"),
    GAP: document.getElementById("kpi-card-gap"),
    UNKNOWN: document.getElementById("kpi-card-unknown"),
  };

  const lensCards = {
    executive: document.getElementById("lens-card-executive"),
    recruiter: document.getElementById("lens-card-recruiter"),
    architect: document.getElementById("lens-card-architect"),
  };

  const perspectiveExecutive = document.getElementById("perspective-executive-body");
  const perspectiveRecruiter = document.getElementById("perspective-recruiter-body");
  const perspectiveEngineer = document.getElementById("perspective-engineer-body");

  const dimensionChipsContainer = document.getElementById("dimension-chips-container");
  const dimResetBtn = document.getElementById("dim-reset-btn");
  const dimensionFilterSelect = document.getElementById("dimension-filter");
  const contributorFilterSelect = document.getElementById("contributor-filter");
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
  const candidateFootprintBanner = document.getElementById("candidate-footprint-banner");

  // Contributors Modal DOM Elements
  const contributorsModal = document.getElementById("contributors-modal");
  const contributorsModalTitle = document.getElementById("contributors-modal-title");
  const contributorsModalCloseBtn = document.getElementById("contributors-modal-close-btn");
  const contributorsModalBody = document.getElementById("contributors-modal-body");

  // Multi-select contributor state
  let selectedContributors = new Set();

  const searchInput = document.getElementById("signal-search-input") || document.getElementById("signal-search");
  const activeLensIndicator = document.getElementById("active-lens-indicator");
  const activeLensName = document.getElementById("active-lens-name");
  const clearLensBtn = document.getElementById("clear-lens-btn");
  const statusFilterPills = document.querySelectorAll(".status-pill");
  const sortSelect = document.getElementById("signal-sort");
  const toggleDensityBtn = document.getElementById("toggle-density-btn");
  const densityBtnLabel = document.getElementById("density-btn-label");
  const toggleExcerptsBtn = document.getElementById("toggle-excerpts-btn");
  const excerptsBtnLabel = document.getElementById("excerpts-btn-label");

  const signalsContainer = document.getElementById("signals-container");
  const emptyState = document.getElementById("empty-state");

  // Initialize
  document.addEventListener("DOMContentLoaded", init);

  async function init() {
    setupTheme();
    setupEventListeners();

    // 1. Check for embedded initial report data
    const embeddedTag = document.getElementById("initial-report-data");
    let initialData = null;
    if (embeddedTag && embeddedTag.textContent.trim()) {
      try {
        initialData = JSON.parse(embeddedTag.textContent);
        if (initialData.report_filename) {
          allReportsCache.set(initialData.report_filename, initialData);
        }
      } catch (err) {
        console.warn("Failed to parse embedded initial report data:", err);
      }
    }

    // 2. Fetch portfolio manifest
    await loadManifest(initialData);

    // 3. Render initial view
    if (initialData) {
      activeReportData = initialData;
      activeReportFilename = (manifestData && manifestData.latest) || (initialData && (initialData.filename || initialData.report_filename)) || "hiring-signals_report.json";
      renderActiveView();
    } else if (manifestData && manifestData.latest) {
      activeReportFilename = manifestData.latest;
      await loadIndividualReport(manifestData.latest);
    }
  }

  // Theme Management
  function setupTheme() {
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
  function showToast(message) {
    const existing = document.querySelector(".toast-notice");
    if (existing) existing.remove();

    const toast = document.createElement("div");
    toast.className = "toast-notice";
    toast.innerHTML = `
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
        <path d="M20 6L9 17l-5-5"/>
      </svg>
      <span>${escapeHtml(message)}</span>
    `;
    document.body.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 0.3s ease";
      setTimeout(() => toast.remove(), 300);
    }, 2800);
  }

  // Manifest & Report Loading
  async function loadManifest(fallbackReportData) {
    try {
      // Try /api/hiring-signals-reports first, then /api/portfolio-reports, then direct files
      let res = await fetch("/api/hiring-signals-reports");
      if (!res.ok) {
        res = await fetch("/api/portfolio-reports");
      }
      if (!res.ok) {
        res = await fetch("hiring-signals_manifest.json");
      }
      if (!res.ok) {
        res = await fetch("portfolio_manifest.json");
      }
      if (res.ok) {
        manifestData = await res.json();
      }
    } catch (err) {
      console.warn("Could not load hiring-signals_manifest.json via network:", err);
    }

    if (!manifestData && fallbackReportData) {
      manifestData = {
        ui_version: "2.1",
        project_name: fallbackReportData.repository || "project",
        latest: fallbackReportData.report_filename,
        reports: [
          {
            filename: fallbackReportData.report_filename,
            label: fallbackReportData.report_filename,
            timestamp: fallbackReportData.generated_at,
          },
        ],
      };
    }

    populateReportSelector();
  }

  function populateReportSelector() {
    if (!reportSelector) return;
    reportSelector.innerHTML = "";

    if (!manifestData || !manifestData.reports || manifestData.reports.length === 0) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "Current Report";
      reportSelector.appendChild(opt);
      return;
    }

    manifestData.reports.forEach((rep, idx) => {
      const opt = document.createElement("option");
      opt.value = rep.filename;
      const isLatest = rep.filename === manifestData.latest || idx === 0;
      opt.textContent = `${rep.label}${isLatest ? " (Latest)" : ""}`;
      reportSelector.appendChild(opt);
    });

    if (activeReportData && activeReportData.report_filename) {
      reportSelector.value = activeReportData.report_filename;
    } else if (manifestData.latest) {
      reportSelector.value = manifestData.latest;
    }
  }

  async function loadIndividualReport(filename) {
    activeReportFilename = filename;
    if (allReportsCache.has(filename)) {
      activeReportData = allReportsCache.get(filename);
      renderActiveView();
      return;
    }

    try {
      const res = await fetch(filename);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      allReportsCache.set(filename, data);
      activeReportData = data;
      renderActiveView();
    } catch (err) {
      console.error("Failed to load report:", filename, err);
      showToast(`Error loading ${filename}`);
    }
  }

  async function loadAllReportsForConsolidatedView() {
    if (!manifestData || !manifestData.reports || manifestData.reports.length === 0) {
      if (activeReportData) {
        const consolidated = synthesizeConsolidatedReport([activeReportData]);
        consolidatedReportData = consolidated;
        renderReport(consolidated, true);
      }
      return;
    }

    const fetchPromises = manifestData.reports.map(async (rep) => {
      if (allReportsCache.has(rep.filename)) {
        return allReportsCache.get(rep.filename);
      }
      try {
        const res = await fetch(rep.filename);
        if (res.ok) {
          const data = await res.json();
          allReportsCache.set(rep.filename, data);
          return data;
        }
      } catch (err) {
        console.warn("Failed fetching report for consolidation:", rep.filename, err);
      }
      return null;
    });

    const loaded = (await Promise.all(fetchPromises)).filter(Boolean);
    if (loaded.length === 0 && activeReportData) {
      loaded.push(activeReportData);
    }

    const consolidated = synthesizeConsolidatedReport(loaded);
    consolidatedReportData = consolidated;
    renderReport(consolidated, true);
  }

  // Signal Stemming, Similarity, and Deduplication Helpers
  const SIGNAL_STOP_WORDS = new Set([
    "rigorous", "comprehensive", "exceptional", "advanced", "robust", "proactive",
    "clean", "discipline", "verification", "verified", "handling", "pattern", "patterns",
    "practice", "practices", "system", "systems", "engine", "layer", "layered",
    "boundaries", "boundary", "isolation", "signal", "signals", "chunk", "chunks",
    "repo", "repository", "codebase", "project", "module", "modules", "file", "files",
    "item", "items", "of", "and", "in", "for", "with", "the",
    "a", "an", "at", "by", "from", "to", "on", "using", "via", "across", "over",
    "high", "deep", "strong", "solid", "thorough", "explicit", "consistent", "standard"
  ]);

  function stemWord(word) {
    let w = String(word).toLowerCase().replace(/[^\w]/g, "");
    const suffixes = ["tion", "sion", "ment", "ing", "ies", "ed", "es", "s", "al"];
    for (const suffix of suffixes) {
      if (w.length > suffix.length + 3 && w.endsWith(suffix)) {
        w = w.slice(0, -suffix.length);
        break;
      }
    }
    return w;
  }

  function extractTitleStems(title) {
    const clean = String(title || "").replace(/^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*/i, "");
    const words = clean.toLowerCase().match(/[a-zA-Z0-9]+/g) || [];
    const stems = new Set();
    for (const w of words) {
      if (w.length <= 2 || SIGNAL_STOP_WORDS.has(w)) continue;
      const stem = stemWord(w);
      if (stem.length >= 3 && !SIGNAL_STOP_WORDS.has(stem)) {
        stems.add(stem);
      }
    }
    return stems;
  }

  function areSimilarSignals(titleA, titleB) {
    const cleanA = String(titleA || "").replace(/^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*/i, "").trim().toLowerCase();
    const cleanB = String(titleB || "").replace(/^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*/i, "").trim().toLowerCase();
    if (cleanA === cleanB) return true;

    const stemsA = extractTitleStems(cleanA);
    const stemsB = extractTitleStems(cleanB);
    if (stemsA.size === 0 || stemsB.size === 0) return false;

    let matchCount = 0;
    stemsA.forEach((s) => {
      if (stemsB.has(s)) matchCount++;
    });

    const unionSize = new Set([...stemsA, ...stemsB]).size;
    if (unionSize === 0) return false;

    const jaccard = matchCount / unionSize;
    if (jaccard >= 0.45) return true;
    if (matchCount >= 2 && (matchCount === stemsA.size || matchCount === stemsB.size)) return true;
    if (matchCount >= 3) return true;

    return false;
  }

  function normalizeSignalDimension(sig) {
    const title = (sig.title || "").toLowerCase();
    const summary = (sig.summary || "").toLowerCase();
    const impact = (sig.hiring_relevance || "").toLowerCase();
    const evPaths = (sig.evidence || []).join(" ").toLowerCase();
    const full = `${title} ${summary} ${impact} ${evPaths}`;

    // Guardrail 1: Frontend components, DOM normalizers, React Query key factories
    if (
      full.includes("applicationkeys.ts") ||
      full.includes("docxdomnormalizer.ts") ||
      full.includes("domnormalizer") ||
      full.includes("react query") ||
      full.includes("query key factory") ||
      full.includes("react component") ||
      full.includes("frontend component")
    ) {
      return "Engineering Craft";
    }

    // Guardrail 2: ADRs & specs
    if (
      full.includes("specs/") ||
      full.includes("/specs") ||
      full.includes("adr/") ||
      full.includes("adrs/") ||
      full.includes("architecture decision")
    ) {
      if (full.includes("architecture") || full.includes("boundary") || full.includes("isolation")) {
        return "Architecture";
      }
      return "Documentation";
    }

    if (
      (evPaths.includes("readme.md") || evPaths.includes("docs/")) &&
      (full.includes("readme") || full.includes("documentation") || full.includes("guide"))
    ) {
      return "Documentation";
    }

    // Guardrail 3: Strict CI/CD check
    const isTrueCicd =
      full.includes("ci/cd") ||
      full.includes("github actions") ||
      full.includes(".github/workflows") ||
      full.includes(".circleci") ||
      full.includes(".gitlab-ci") ||
      full.includes("workflow_dispatch") ||
      full.includes("dockerfile") ||
      full.includes("docker-compose") ||
      full.includes("containerization") ||
      full.includes("release pipeline") ||
      full.includes("build pipeline") ||
      full.includes("semantic-release");

    if (isTrueCicd) {
      return "CI/CD & Delivery";
    }

    // AI / LLM
    if (
      full.includes("anti-hallucination") ||
      full.includes("antihallucination") ||
      full.includes("grounding validation") ||
      full.includes("langgraph") ||
      full.includes("prompt engineering") ||
      full.includes("embeddings") ||
      full.includes("llm orchestration")
    ) {
      if (full.includes("architecture") || full.includes("boundary")) {
        return "Architecture";
      }
      return "Engineering Craft";
    }

    // Testing
    if (
      full.includes("test") ||
      full.includes("coverage") ||
      full.includes("mock") ||
      full.includes("fixture") ||
      full.includes("assertion") ||
      full.includes("e2e")
    ) {
      return "Testing Discipline";
    }

    // Security
    if (
      full.includes("security") ||
      full.includes("secret") ||
      full.includes("token") ||
      full.includes("auth") ||
      full.includes("permission") ||
      full.includes("encryption")
    ) {
      return "Security & Privacy";
    }

    // Architecture
    if (
      full.includes("architecture") ||
      full.includes("boundary") ||
      full.includes("isolation") ||
      full.includes("layer") ||
      full.includes("dto") ||
      full.includes("repository pattern") ||
      full.includes("tradeoff")
    ) {
      return "Architecture";
    }

    return sig.signal_dimension || "Engineering Craft";
  }

  function consolidateSignals(rawSignals, defaultTotalRuns) {
    if (!rawSignals || rawSignals.length === 0) return [];

    const consolidated = [];

    rawSignals.forEach((sig) => {
      const status = (sig.status || "demonstrated").toLowerCase();
      const normDim = normalizeSignalDimension(sig);
      const cleanTitle = (sig.title || "").replace(/^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*/i, "").trim();

      const matchedIdx = consolidated.findIndex((existing) => {
        return (existing.status || "").toLowerCase() === status && areSimilarSignals(existing.title, cleanTitle);
      });

      if (matchedIdx !== -1) {
        const existing = consolidated[matchedIdx];
        const combinedEv = Array.from(new Set([...(existing.evidence || []), ...(sig.evidence || [])])).slice(0, 6);

        const detMap = new Map();
        (existing.evidence_details || []).forEach((d) => detMap.set(d.evidence_id || d.location || d.path, d));
        (sig.evidence_details || []).forEach((d) => detMap.set(d.evidence_id || d.location || d.path, d));
        const combinedDetails = Array.from(detMap.values()).slice(0, 6);

        if ((sig.confidence || 0) > (existing.confidence || 0)) {
          existing.confidence = sig.confidence;
        }
        if ((sig.summary || "").length > (existing.summary || "").length) {
          existing.summary = sig.summary;
        }
        if ((sig.hiring_relevance || "").length > (existing.hiring_relevance || "").length) {
          existing.hiring_relevance = sig.hiring_relevance;
        }
        if ((sig.recommendation || "").length > (existing.recommendation || "").length) {
          existing.recommendation = sig.recommendation;
        }
        existing.evidence = combinedEv;
        existing.evidence_details = combinedDetails;
        existing.signal_dimension = normDim;
        if (sig.occurrence_count) {
          existing.occurrence_count = (existing.occurrence_count || 1) + sig.occurrence_count;
        }
        if (sig.report_labels) {
          existing.report_labels = Array.from(new Set([...(existing.report_labels || []), ...sig.report_labels]));
        }
        if (Array.isArray(sig.providers) && sig.providers.length > 0) {
          existing.providers = Array.from(new Set([...(existing.providers || []), ...sig.providers]));
        }
        if (Array.isArray(sig.models) && sig.models.length > 0) {
          existing.models = Array.from(new Set([...(existing.models || []), ...sig.models]));
        }

        // Merge contributors
        const contribMap = new Map();
        (existing.contributors || []).forEach(c => { if (c && c.name) contribMap.set(c.name, { ...c }); });
        (sig.contributors || []).forEach(c => {
          if (c && c.name) {
            if (contribMap.has(c.name)) {
              const cur = contribMap.get(c.name);
              cur.lines_owned = (cur.lines_owned || 0) + (c.lines_owned || 0);
              cur.commit_count = (cur.commit_count || 1) + (c.commit_count || 1);
              if (c.latest_commit_date && (!cur.latest_commit_date || c.latest_commit_date > cur.latest_commit_date)) {
                cur.latest_commit_date = c.latest_commit_date;
                cur.latest_commit_sha = c.latest_commit_sha;
              }
            } else {
              contribMap.set(c.name, { ...c });
            }
          }
        });
        const mergedContribs = Array.from(contribMap.values());
        const totalLines = mergedContribs.reduce((sum, c) => sum + (c.lines_owned || 0), 0);
        mergedContribs.forEach(c => {
          c.ownership_percentage = totalLines > 0 ? Math.round(((c.lines_owned || 0) / totalLines) * 1000) / 10 : (c.ownership_percentage || 100.0);
        });
        mergedContribs.sort((a, b) => (b.lines_owned || 0) - (a.lines_owned || 0) || (b.ownership_percentage || 0) - (a.ownership_percentage || 0));
        existing.contributors = mergedContribs;
        if (mergedContribs.length > 0) {
          existing.primary_contributor = mergedContribs[0].name;
        } else if (sig.primary_contributor && !existing.primary_contributor) {
          existing.primary_contributor = sig.primary_contributor;
        }
      } else {
        consolidated.push({
          ...sig,
          title: cleanTitle,
          status: status,
          signal_dimension: normDim,
          contributors: sig.contributors || [],
          primary_contributor: sig.primary_contributor || (sig.contributors && sig.contributors[0] ? sig.contributors[0].name : null),
          evidence: Array.from(new Set(sig.evidence || [])).slice(0, 6),
          evidence_details: (sig.evidence_details || []).slice(0, 6),
          occurrence_count: sig.occurrence_count || 1,
          total_reports_count: sig.total_reports_count || defaultTotalRuns || 1,
          report_labels: sig.report_labels || [],
        });
      }
    });

    return consolidated;
  }

  function formatLensText(rawText) {
    if (!rawText) return "";
    const trimmedText = String(rawText).trim();
    if (!trimmedText) return "";

    const isFilePath = (str) => {
      const s = str.trim();
      if (s.includes("/") || s.includes("\\")) return true;
      return /\.(py|ts|tsx|js|jsx|json|md|yml|yaml|toml|lock|sql|sh|rs|go|html|css)$/i.test(s);
    };

    // Escape HTML first
    let escaped = escapeHtml(trimmedText);

    // Replace backticks `...`
    escaped = escaped.replace(/`([^`]+)`/g, (match, code) => {
      const trimmed = code.trim();
      if (isFilePath(trimmed)) {
        return `<button type="button" class="inline-file-pill" data-file="${escapeHtml(trimmed)}" title="Filter signals by ${escapeHtml(trimmed)}"><code>${escapeHtml(trimmed)}</code></button>`;
      }
      return `<code class="inline-code-badge">${escapeHtml(trimmed)}</code>`;
    });

    // Replace ('filename.ext')
    escaped = escaped.replace(/\('([^']+)'\)/g, (match, path) => {
      const trimmed = path.trim();
      if (isFilePath(trimmed)) {
        return `(<button type="button" class="inline-file-pill" data-file="${escapeHtml(trimmed)}" title="Filter signals by ${escapeHtml(trimmed)}"><code>${escapeHtml(trimmed)}</code></button>)`;
      }
      return match;
    });

    return escaped;
  }

  function attachInlineFilePillListeners() {
    document.querySelectorAll(".inline-file-pill").forEach((pill) => {
      pill.onclick = (e) => {
        e.stopPropagation(); // Avoid triggering parent lens card click!
        const file = pill.getAttribute("data-file");
        if (file && searchInput) {
          searchInput.value = file;
          searchQuery = file;
          renderActiveView();
          if (signalsContainer) {
            signalsContainer.scrollIntoView({ behavior: "smooth", block: "start" });
          }
        }
      };
    });
  }

  // Consolidated Synthesis Logic
  function synthesizeConsolidatedReport(reportList) {
    if (!reportList || reportList.length === 0) return null;

    const base = reportList[0];
    const totalReportsCount = reportList.length;

    // Collect all signals across all runs
    const allSignals = [];
    const allProviders = [];
    const allModels = [];
    const addUniqueMeta = (arr, val) => {
      const s = cleanMetaStr(val);
      if (s && !arr.includes(s)) arr.push(s);
    };

    reportList.forEach((rep) => {
      const repMeta = resolveHiringProvidersAndModels(rep);
      repMeta.providers.forEach((p) => addUniqueMeta(allProviders, p));
      repMeta.models.forEach((m) => addUniqueMeta(allModels, m));

      const ph = rep.hiring_signals || {};
      const repSignals = ph.signals || [];
      const repLabel = rep.report_filename || rep.generated_at || "Evaluation";
      repSignals.forEach((s) => {
        const sigProvs = (Array.isArray(s.providers) && s.providers.length > 0)
          ? s.providers
          : (repMeta.providers.length === 1 ? [repMeta.providers[0]] : []);
        const sigMods = (Array.isArray(s.models) && s.models.length > 0)
          ? s.models
          : (repMeta.models.length === 1 ? [repMeta.models[0]] : []);
        allSignals.push({
          ...s,
          providers: sigProvs,
          models: sigMods,
          occurrence_count: 1,
          total_reports_count: totalReportsCount,
          report_labels: [repLabel],
        });
      });
    });

    const consolidatedSignals = consolidateSignals(allSignals, totalReportsCount);

    // Compute aggregated KPI counts
    let demonstrated = 0;
    let potential = 0;
    let gap = 0;
    let unknown = 0;

    consolidatedSignals.forEach((s) => {
      const st = (s.status || "").toLowerCase();
      if (st === "demonstrated") demonstrated++;
      else if (st === "potential") potential++;
      else if (st === "gap") gap++;
      else unknown++;
    });

    // Combine Perspective Lenses across runs (deduplicating unique paragraphs)
    const execSet = new Set();
    const recruiterSet = new Set();
    const engineerSet = new Set();

    reportList.forEach((rep) => {
      const ph = rep.hiring_signals || {};
      if (ph.executive_brief) execSet.add(ph.executive_brief.trim());
      if (ph.recruiter_lens) recruiterSet.add(ph.recruiter_lens.trim());
      if (ph.engineer_lens) engineerSet.add(ph.engineer_lens.trim());
    });

    const hiringSignalsPayload = {
      demonstrated_count: demonstrated,
      potential_count: potential,
      gap_count: gap,
      unknown_count: unknown,
      executive_brief: Array.from(execSet).join("\n\n") || "Consolidated evaluation summary across multiple runs.",
      recruiter_lens: Array.from(recruiterSet).join("\n\n") || "Consistent portfolio clarity and documentation signals.",
      engineer_lens: Array.from(engineerSet).join("\n\n") || "Verified architecture decisions and engineering craft.",
      signals: consolidatedSignals,
    };

    // Tech Stack & Verification Overview Union across historical runs
    const latestRep = reportList[0] || {};
    const latestOverview = latestRep.repository_overview || {};

    const allLanguages = new Set();
    const allFrameworks = new Set();
    const allPackageManagers = new Set();
    const allLockfiles = new Set();
    let hasLockfileAny = false;

    reportList.forEach((rep) => {
      const ro = rep.repository_overview || {};
      (ro.languages || []).forEach((l) => allLanguages.add(l));
      (ro.frameworks || []).forEach((f) => allFrameworks.add(f));
      (ro.package_managers || []).forEach((p) => allPackageManagers.add(p));
      (ro.lockfiles || []).forEach((lk) => {
        const basename = String(lk).split("/").pop().trim();
        if (basename) allLockfiles.add(basename);
      });
      if (ro.has_lockfile) hasLockfileAny = true;
    });

    const consolidatedOverview = {
      ...latestOverview,
      languages: Array.from(allLanguages),
      frameworks: Array.from(allFrameworks),
      package_managers: Array.from(allPackageManagers),
      lockfiles: Array.from(allLockfiles),
      has_lockfile: hasLockfileAny || latestOverview.has_lockfile || false,
    };

    const runTelemetry = [];
    reportList.forEach((rep) => {
      const ph = rep.hiring_signals || {};
      const chunks = Array.isArray(ph.chunk_executions) ? ph.chunk_executions : [];
      const usage = rep.total_usage || {};
      const stats = rep.statistics || {};
      const chunkDurSum = chunks.reduce((acc, c) => acc + (Number(c.duration_seconds) || 0), 0);
      const rawDur = Number(rep.duration_seconds || rep.chunk_duration_seconds || 0);
      const dur = (rawDur > 0 && rawDur >= chunkDurSum) ? rawDur : chunkDurSum;
      const chunkInSum = chunks.reduce((acc, c) => acc + (Number(c.input_tokens) || 0), 0);
      const chunkOutSum = chunks.reduce((acc, c) => acc + (Number(c.output_tokens) || 0), 0);
      const chunkTotSum = chunks.reduce((acc, c) => acc + (Number(c.total_tokens) || 0), 0);
      const inTok = Number(usage.input_tokens ?? stats.prompt_tokens ?? chunkInSum) || 0;
      const outTok = Number(usage.output_tokens ?? stats.completion_tokens ?? chunkOutSum) || 0;
      const totTok = Number(usage.total_tokens ?? stats.total_tokens ?? chunkTotSum) || (inTok + outTok);
      const hasTelemetry = chunks.length > 0 || inTok > 0 || outTok > 0 || totTok > 0 || dur > 0;
      if (!hasTelemetry) return;

      const repMeta = resolveHiringProvidersAndModels(rep);
      const repLabel = rep.generated_at
        ? formatTimestamp(rep.generated_at)
        : (rep.report_filename || "Evaluation Run");
      const chunksCount = chunks.length > 0
        ? chunks.length
        : (Number(ph.chunks_analyzed || 0) || 0);
      const signalsCount = Array.isArray(ph.signals) ? ph.signals.length : 0;

      runTelemetry.push({
        label: repLabel,
        report_filename: rep.report_filename || "",
        generated_at: rep.generated_at || "",
        chunks_count: chunksCount,
        signals_count: signalsCount,
        duration_seconds: dur,
        input_tokens: inTok,
        output_tokens: outTok,
        total_tokens: totTok,
        providers: repMeta.providers,
        models: repMeta.models,
      });
    });

    const aggInTok = runTelemetry.reduce((acc, r) => acc + r.input_tokens, 0);
    const aggOutTok = runTelemetry.reduce((acc, r) => acc + r.output_tokens, 0);
    const aggTotTok = runTelemetry.reduce((acc, r) => acc + r.total_tokens, 0);
    const aggDuration = runTelemetry.reduce((acc, r) => acc + r.duration_seconds, 0);
    const consolidatedUsage = (aggTotTok > 0 || aggInTok > 0 || aggOutTok > 0)
      ? {
          input_tokens: aggInTok,
          output_tokens: aggOutTok,
          total_tokens: aggTotTok || (aggInTok + aggOutTok),
        }
      : null;

    return {
      repository: base.repository,
      project_types: base.project_types || base.detected_project_types || [],
      generated_at: `Consolidated (${totalReportsCount} evaluation runs)`,
      is_consolidated: true,
      total_reports_count: totalReportsCount,
      provider: allProviders[0] || base.provider,
      model: allModels[0] || base.model,
      providers: allProviders,
      models: allModels,
      duration_seconds: aggDuration > 0 ? aggDuration : base.duration_seconds,
      total_usage: consolidatedUsage,
      statistics: base.statistics,
      run_telemetry: runTelemetry,
      hiring_signals: hiringSignalsPayload,
      repository_overview: consolidatedOverview,
    };
  }

  // Rendering
  function renderActiveView() {
    if (currentMode === "consolidated") {
      loadAllReportsForConsolidatedView();
    } else {
      if (activeReportData) {
        renderReport(activeReportData, false);
      }
    }
  }

  function setLensFilter(lens) {
    if (activeLens === lens) {
      activeLens = null;
    } else {
      activeLens = lens;
    }
    updateLensCardUI();
    renderActiveView();
  }

  function updateLensCardUI() {
    Object.entries(lensCards).forEach(([k, card]) => {
      if (!card) return;
      const hint = card.querySelector(".lens-hint");
      const badge = card.querySelector(".lens-active-badge");

      if (activeLens === k) {
        card.classList.add("active-lens-card");
        if (hint) hint.classList.add("hidden");
        if (badge) badge.classList.remove("hidden");
      } else {
        card.classList.remove("active-lens-card");
        if (hint) hint.classList.remove("hidden");
        if (badge) badge.classList.add("hidden");
      }
    });

    if (activeLens) {
      const labels = {
        executive: "Executive Hiring Brief",
        recruiter: "Recruiter & Manager Lens",
        architect: "Senior Engineer & Architect Lens",
      };
      if (activeLensIndicator) activeLensIndicator.classList.remove("hidden");
      if (activeLensName) activeLensName.textContent = labels[activeLens] || activeLens;

      if (activeLens === "executive" && sortSelect) {
        sortCriteria = "status-strength";
        sortSelect.value = "status-strength";
      } else if (activeLens === "recruiter" && sortSelect) {
        sortCriteria = "readiness";
        sortSelect.value = "readiness";
      } else if (activeLens === "architect" && sortSelect) {
        sortCriteria = "tech-depth";
        sortSelect.value = "tech-depth";
      }
    } else {
      if (activeLensIndicator) activeLensIndicator.classList.add("hidden");
    }
  }

  // Tech Stack & Heuristic Extraction Helpers
  const EXT_TO_LANGUAGE = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".css": "CSS",
    ".scss": "CSS",
    ".html": "HTML",
    ".sh": "Shell",
    ".bash": "Shell",
    ".rb": "Ruby",
    ".php": "PHP",
    ".c": "C",
    ".cpp": "C++",
    ".h": "C/C++",
    ".cs": "C#",
  };

  function inferLanguagesFromSignals(report) {
    if (!report) return [];
    const langs = new Set();
    const ph = report.hiring_signals || {};
    const signals = ph.signals || [];
    signals.forEach((s) => {
      const items = [];
      if (Array.isArray(s.evidence)) items.push(...s.evidence);
      if (Array.isArray(s.evidence_details)) {
        s.evidence_details.forEach((ed) => {
          if (typeof ed === "string") items.push(ed);
          else if (ed && ed.file) items.push(ed.file);
          else if (ed && ed.path) items.push(ed.path);
        });
      }
      items.forEach((item) => {
        if (typeof item !== "string") return;
        const filePath = item.split(":")[0].trim().toLowerCase();
        for (const [ext, lang] of Object.entries(EXT_TO_LANGUAGE)) {
          if (filePath.endsWith(ext)) {
            langs.add(lang);
            break;
          }
        }
      });
    });
    return Array.from(langs);
  }

  function handleStackPillClick(pill) {
    const query = pill.getAttribute("data-stack-query");
    const inputEl = document.getElementById("signal-search-input") || document.getElementById("signal-search");
    const signalsExplorer = document.getElementById("hiring-signals-explorer") || document.querySelector(".filter-bar") || signalsContainer;

    if (activeStackFilterQuery && activeStackFilterQuery.toLowerCase() === (query || "").toLowerCase()) {
      // Toggle off / clear filter
      activeStackFilterQuery = null;
      document.querySelectorAll(".stack-filter-pill").forEach((p) => p.classList.remove("active"));
      if (inputEl) inputEl.value = "";
      searchQuery = "";
      renderActiveView();
    } else {
      // Activate filter
      activeStackFilterQuery = query;
      document.querySelectorAll(".stack-filter-pill").forEach((p) => {
        if (p.getAttribute("data-stack-query") === query) {
          p.classList.add("active");
        } else {
          p.classList.remove("active");
        }
      });
      if (inputEl) inputEl.value = query;
      searchQuery = query;
      renderActiveView();
      if (signalsExplorer) {
        signalsExplorer.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }
  }

  function renderTechStackSection(report) {
    const container = document.getElementById("hiring-tech-stack-grid");
    if (!container) return;

    let overview = (report && report.repository_overview) || {};

    // 1. LANGUAGES
    let languages = overview.languages && overview.languages.length > 0 ? [...overview.languages] : [];
    if (languages.length === 0) {
      languages = inferLanguagesFromSignals(report);
    }

    // 2. FRAMEWORKS & LIBRARIES
    const frameworks = overview.frameworks && overview.frameworks.length > 0 ? [...overview.frameworks] : [];

    // 3. PACKAGE MANAGERS & LOCKFILES
    const packageManagers = overview.package_managers && overview.package_managers.length > 0 ? [...overview.package_managers] : [];
    const lockfiles = [...new Set((overview.lockfiles || []).map((l) => String(l).split("/").pop().trim()).filter(Boolean))];
    const hasLockfile = overview.has_lockfile === true || lockfiles.length > 0;

    // 4. TESTS, CI & GIT
    const testCount = overview.test_files_count || 0;
    const ciCount = overview.ci_files_count || 0;
    const infraCount = overview.infrastructure_files_count || 0;
    const branch = overview.git_branch || "main";
    const commit = overview.git_commit ? overview.git_commit.substring(0, 7) : "";
    const gitLabel = commit ? `${branch} @ ${commit}` : branch;

    container.innerHTML = "";

    // 1. LANGUAGES Group
    const langGroup = document.createElement("div");
    langGroup.className = "tech-stack-group";
    const langTitle = document.createElement("span");
    langTitle.className = "tech-stack-group-title";
    langTitle.textContent = "LANGUAGES";
    langGroup.appendChild(langTitle);

    const langPills = document.createElement("div");
    langPills.className = "tech-stack-pills";
    if (languages.length > 0) {
      languages.forEach((lang) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "stack-filter-pill";
        if (activeStackFilterQuery && activeStackFilterQuery.toLowerCase() === lang.toLowerCase()) {
          btn.classList.add("active");
        }
        btn.setAttribute("data-stack-query", lang);
        btn.textContent = lang;
        btn.addEventListener("click", () => handleStackPillClick(btn));
        langPills.appendChild(btn);
      });
    } else {
      const mutedPill = document.createElement("span");
      mutedPill.className = "stack-filter-pill muted";
      mutedPill.textContent = "Polyglot / Generic";
      langPills.appendChild(mutedPill);
    }
    langGroup.appendChild(langPills);
    container.appendChild(langGroup);

    // 2. FRAMEWORKS & LIBRARIES Group
    const fwGroup = document.createElement("div");
    fwGroup.className = "tech-stack-group";
    const fwTitle = document.createElement("span");
    fwTitle.className = "tech-stack-group-title";
    fwTitle.textContent = "FRAMEWORKS & LIBRARIES";
    fwGroup.appendChild(fwTitle);

    const fwPills = document.createElement("div");
    fwPills.className = "tech-stack-pills";
    if (frameworks.length > 0) {
      frameworks.forEach((fw) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "stack-filter-pill";
        if (activeStackFilterQuery && activeStackFilterQuery.toLowerCase() === fw.toLowerCase()) {
          btn.classList.add("active");
        }
        btn.setAttribute("data-stack-query", fw);
        btn.textContent = fw;
        btn.addEventListener("click", () => handleStackPillClick(btn));
        fwPills.appendChild(btn);
      });
    } else {
      const mutedPill = document.createElement("span");
      mutedPill.className = "stack-filter-pill muted";
      mutedPill.textContent = "Standard Library / Native";
      fwPills.appendChild(mutedPill);
    }
    fwGroup.appendChild(fwPills);
    container.appendChild(fwGroup);

    // 3. PACKAGE MANAGERS & LOCKFILES Group
    const scGroup = document.createElement("div");
    scGroup.className = "tech-stack-group";
    const scTitle = document.createElement("span");
    scTitle.className = "tech-stack-group-title";
    scTitle.textContent = "PACKAGE MANAGERS & LOCKFILES";
    scGroup.appendChild(scTitle);

    const scPills = document.createElement("div");
    scPills.className = "tech-stack-pills";
    packageManagers.forEach((pm) => {
      const pill = document.createElement("span");
      pill.className = "badge badge-meta";
      pill.textContent = pm;
      scPills.appendChild(pill);
    });

    const lockBadge = document.createElement("span");
    if (hasLockfile) {
      lockBadge.className = "badge badge-lockfile verified";
      const lockList = lockfiles.length > 0 ? lockfiles.join(", ") : "Verified";
      lockBadge.textContent = `✓ Lockfile: ${lockList}`;
    } else {
      lockBadge.className = "badge badge-lockfile missing";
      lockBadge.textContent = "! No Lockfile";
    }
    scPills.appendChild(lockBadge);
    scGroup.appendChild(scPills);
    container.appendChild(scGroup);

    // 4. TESTS, CI & GIT Group
    const verifGroup = document.createElement("div");
    verifGroup.className = "tech-stack-group";
    const verifTitle = document.createElement("span");
    verifTitle.className = "tech-stack-group-title";
    verifTitle.textContent = "TESTS, CI & GIT";
    verifGroup.appendChild(verifTitle);

    const verifPills = document.createElement("div");
    verifPills.className = "tech-stack-pills";

    const testBadge = document.createElement("span");
    testBadge.className = "badge badge-verification";
    testBadge.textContent = `${testCount} Test Files`;
    verifPills.appendChild(testBadge);

    const ciBadge = document.createElement("span");
    ciBadge.className = "badge badge-verification";
    ciBadge.textContent = `${ciCount} CI Workflows`;
    verifPills.appendChild(ciBadge);

    const infraBadge = document.createElement("span");
    infraBadge.className = "badge badge-verification";
    infraBadge.textContent = `${infraCount} Infra Files`;
    verifPills.appendChild(infraBadge);

    const gitBadge = document.createElement("span");
    gitBadge.className = "badge badge-verification";
    gitBadge.textContent = `Git: ${gitLabel}`;
    verifPills.appendChild(gitBadge);

    verifGroup.appendChild(verifPills);
    container.appendChild(verifGroup);
  }

  function cleanMetaStr(val) {
    if (val === null || val === undefined) return "";
    const s = String(val).trim();
    if (!s || s === "None" || s === "null" || s === "undefined") return "";
    return s;
  }

  function resolveHiringProvidersAndModels(report) {
    const providers = [];
    const models = [];
    const addUnique = (arr, val) => {
      const c = cleanMetaStr(val);
      if (c && !arr.includes(c)) arr.push(c);
    };
    if (!report) return { providers, models };

    if (Array.isArray(report.providers)) {
      report.providers.forEach((p) => addUnique(providers, p));
    }
    if (Array.isArray(report.models)) {
      report.models.forEach((m) => addUnique(models, m));
    }

    const signals = report.hiring_signals?.signals || [];
    signals.forEach((s) => {
      if (Array.isArray(s.providers)) s.providers.forEach((p) => addUnique(providers, p));
      if (Array.isArray(s.models)) s.models.forEach((m) => addUnique(models, m));
    });

    if (providers.length === 0) {
      addUnique(providers, report.provider || report.engine || (report.data && (report.data.provider || report.data.engine)));
    }
    if (models.length === 0) {
      addUnique(models, report.model || (report.data && report.data.model));
    }
    return { providers, models };
  }

  function resolveSignalProvenance(sig, report) {
    const reportMeta = resolveHiringProvidersAndModels(report);
    const hasMultiProviders = reportMeta.providers.length > 1;
    const pairs = [];
    const seenPairs = new Set();

    const addEntry = (prov, mod) => {
      const p = cleanMetaStr(prov);
      const m = cleanMetaStr(mod);
      if (m) {
        const key = `${p}::${m}`;
        if (!seenPairs.has(key)) {
          seenPairs.add(key);
          pairs.push({ provider: p, model: m });
        }
      }
    };

    const sModels = Array.isArray(sig?.models)
      ? sig.models.map(cleanMetaStr).filter(Boolean)
      : (cleanMetaStr(sig?.model) ? [cleanMetaStr(sig.model)] : []);
    const sProviders = Array.isArray(sig?.providers)
      ? sig.providers.map(cleanMetaStr).filter(Boolean)
      : (cleanMetaStr(sig?.provider) ? [cleanMetaStr(sig.provider)] : []);

    if (sModels.length > 0) {
      sModels.forEach((m, idx) => {
        const p = sProviders[idx] || (sProviders.length === 1 ? sProviders[0] : "");
        addEntry(p, m);
      });
    } else if (reportMeta.models.length === 1) {
      const singleProv = reportMeta.providers.length === 1 ? reportMeta.providers[0] : "";
      addEntry(singleProv, reportMeta.models[0]);
    }

    return { pairs, hasMultiProviders };
  }

  function formatProviderModelDisplay(report) {
    if (!report) return { label: "Provider / Model", text: "—" };
    const { providers, models } = resolveHiringProvidersAndModels(report);
    const label = (providers.length > 1 && models.length > 1)
      ? "Providers / Models"
      : (providers.length > 1 ? "Providers / Model" : (models.length > 1 ? "Provider / Models" : "Provider / Model"));

    const provText = providers.join(", ");
    const modelText = models.join(", ");
    if (provText && modelText) {
      return { label, text: `${provText} (${modelText})` };
    }
    if (modelText) return { label, text: modelText };
    if (provText) return { label, text: provText };
    return { label, text: "—" };
  }

  function renderReport(report, isConsolidated) {
    if (!report) return;

    const ph = report.hiring_signals || {};
    const rawSignals = ph.signals || [];
    const signals = consolidateSignals(rawSignals);
    const stats = report.statistics || {};

    // 1. Consolidated Banner
    if (isConsolidated) {
      consolidatedBanner.classList.remove("hidden");
      consolidatedReportCount.textContent = `${report.total_reports_count || 1} historical evaluation runs`;
      if (reportSelector) reportSelector.style.opacity = "0.5";
    } else {
      consolidatedBanner.classList.add("hidden");
      if (reportSelector) reportSelector.style.opacity = "1";
    }

    // 2. Project Archetypes / Types
    const ptypes = report.project_types || report.detected_project_types || ["CLI"];
    projectTypesContainer.innerHTML = ptypes
      .map((t) => `<span class="badge badge-archetype">${escapeHtml(t.toUpperCase())}</span>`)
      .join("");

    // 2.5 Tech Stack & System Fingerprint Strip
    renderTechStackSection(report);

    // 3. Fingerprint bar
    const overview = report.repository_overview || {};
    fpTimestamp.textContent = isConsolidated ? "All Runs" : formatTimestamp(report.generated_at);

    const filesCount =
      ph.total_files_analyzed ||
      report.total_files_analyzed ||
      stats.total_files_analyzed ||
      overview.total_files;
    fpFiles.textContent =
      filesCount !== undefined && filesCount !== null
        ? Number(filesCount).toLocaleString()
        : "—";

    const linesCount = stats.total_lines || overview.total_lines;
    fpLines.textContent =
      linesCount !== undefined && linesCount !== null
        ? Number(linesCount).toLocaleString()
        : "—";

    const actualTokensVal =
      (report.total_usage && Number(report.total_usage.total_tokens) > 0
        ? Number(report.total_usage.total_tokens)
        : 0) ||
      (!isConsolidated && Number(stats.total_tokens) > 0 ? Number(stats.total_tokens) : 0);
    const ctxTokensVal =
      ph.context_tokens ||
      report.context_tokens ||
      (report.data && report.data.context_tokens);
    const tokensVal = actualTokensVal || ctxTokensVal;
    const fpTokensLabelEl = fpTokens ? fpTokens.previousElementSibling : null;
    if (fpTokensLabelEl && fpTokensLabelEl.classList.contains("fingerprint-label")) {
      fpTokensLabelEl.textContent = actualTokensVal ? "Total Tokens" : "Context Tokens";
    }
    fpTokens.textContent = tokensVal
      ? `${Number(tokensVal).toLocaleString()} tokens`
      : "—";
    fpTokens.title = actualTokensVal && ctxTokensVal
      ? `Actual LLM tokens: ${actualTokensVal.toLocaleString()} (Context size: ${Number(ctxTokensVal).toLocaleString()})`
      : "";

    if (overview.has_lockfile !== undefined) {
      fpLockfile.textContent = overview.has_lockfile ? "Present (Verified)" : "Missing";
    } else {
      fpLockfile.textContent = "Present (Verified)";
    }
    const chunkDur = Number(report.chunk_duration_seconds || report.data?.chunk_duration_seconds || 0);
    const rawDur = Number(report.duration_seconds || 0);
    const effectiveDur = (rawDur > 0 && rawDur >= chunkDur) ? rawDur : (chunkDur > 0 ? chunkDur : rawDur);
    fpDuration.textContent = effectiveDur > 0
      ? `${effectiveDur.toFixed(1)}s`
      : "—";

    const pmInfo = formatProviderModelDisplay(report);
    if (fpProviderLabel) {
      fpProviderLabel.textContent = pmInfo.label;
    }
    if (fpEngine) {
      fpEngine.textContent = pmInfo.text;
      fpEngine.title = pmInfo.text;
    }

    // 4. KPI Counts (Computed from consolidated signals)
    const demCount = countStatus(signals, "demonstrated");
    const potCount = countStatus(signals, "potential");
    const gapCount = countStatus(signals, "gap");
    const unkCount = countStatus(signals, "unknown");

    kpiDemonstrated.textContent = demCount;
    kpiPotential.textContent = potCount;
    kpiGap.textContent = gapCount;
    kpiUnknown.textContent = unkCount;

    // 5. Stakeholder Perspective Lenses (Formatted with inline code badges & clickable file pills)
    perspectiveExecutive.innerHTML = formatLensText(
      ph.executive_summary ||
      ph.executive_brief ||
      report.executive_summary ||
      report.summary ||
      "Executive brief not available."
    );
    perspectiveRecruiter.innerHTML = formatLensText(
      ph.nontechnical_perspective ||
      ph.recruiter_lens ||
      "Recruiter evaluation not available."
    );
    perspectiveEngineer.innerHTML = formatLensText(
      ph.technical_perspective ||
      ph.engineer_lens ||
      "Technical architect evaluation not available."
    );

    // Attach click listeners on inline file pills
    attachInlineFilePillListeners();

    // Update active lens UI styling
    updateLensCardUI();

    // 5.5 Contributor Filter Populator
    populateContributorFilter(signals, report.repository_overview);

    // 6. Dimension Matrix
    renderDimensionMatrix(signals);

    // 7. Render Signal Cards
    renderSignalsList(signals, isConsolidated);

    // 7.5 Chunk Execution & Token Telemetry Table
    renderChunkTelemetryTable(report, isConsolidated);

    // 8. UI Dashboard Footer
    if (portfolioFooter) {
      const filename = isConsolidated
        ? `Consolidated (${report.total_reports_count || 1} runs)`
        : (activeReportFilename || (reportSelector && reportSelector.value) || report.filename || report.report_filename || "hiring-signals_report.json");
      const genAt = report.generated_at ? new Date(report.generated_at).toLocaleString() : "Unknown";
      const pmMeta = resolveHiringProvidersAndModels(report);
      const provList = pmMeta.providers.length > 0 ? pmMeta.providers : ["gemini"];
      const modList = pmMeta.models.length > 0 ? pmMeta.models : ["default"];
      const provLabel = provList.length > 1 ? "Providers" : "Provider";
      const modLabel = modList.length > 1 ? "Models" : "Model";

      if (footerFileName) footerFileName.textContent = filename;
      if (footerGeneratedAt) footerGeneratedAt.textContent = genAt;
      if (footerProviderLabel) footerProviderLabel.textContent = `${provLabel}:`;
      if (footerEngineName) footerEngineName.textContent = `${provList.join(", ")} (${modList.join(", ")})`;
      if (footerMeta) {
        footerMeta.textContent = `File: ${filename} | Generated: ${genAt} | ${provLabel}: ${provList.join(", ")} | ${modLabel}: ${modList.join(", ")}`;
      }
    }
  }

  function setChunkTelemetryExpanded(expanded) {
    if (!chunkTelemetrySection || !chunkTelemetryTableWrapper || !toggleChunkTelemetryBtn) return;
    chunkTelemetrySection.classList.toggle("is-collapsed", !expanded);
    chunkTelemetryTableWrapper.classList.toggle("hidden", !expanded);
    chunkTelemetryTableWrapper.classList.toggle("is-collapsed", !expanded);
    if (expanded) {
      chunkTelemetryTableWrapper.hidden = false;
      chunkTelemetryTableWrapper.removeAttribute("hidden");
    } else {
      chunkTelemetryTableWrapper.hidden = true;
      chunkTelemetryTableWrapper.setAttribute("hidden", "");
    }
    toggleChunkTelemetryBtn.setAttribute("aria-expanded", expanded ? "true" : "false");
    const icon = toggleChunkTelemetryBtn.querySelector(".collapse-toggle-icon");
    const label = toggleChunkTelemetryBtn.querySelector(".collapse-toggle-label");
    if (icon) icon.textContent = expanded ? "▴" : "▾";
    if (label) label.textContent = expanded ? "Collapse" : "Expand";
  }

  function renderChunkTelemetryTable(report, isConsolidated) {
    if (
      !chunkTelemetrySection ||
      !chunkTelemetryTableHead ||
      !chunkTelemetryTableBody ||
      !chunkTelemetryTableFoot
    ) {
      return;
    }

    const reportMeta = resolveHiringProvidersAndModels(report);
    const hasMultiProviders = reportMeta.providers.length > 1;
    const singleReportProvider = reportMeta.providers.length === 1 ? reportMeta.providers[0] : "";
    const singleReportModel = reportMeta.models.length === 1 ? reportMeta.models[0] : "";

    if (isConsolidated) {
      const runs = Array.isArray(report?.run_telemetry) ? report.run_telemetry : [];
      if (runs.length === 0) {
        chunkTelemetrySection.classList.add("hidden");
        return;
      }
      chunkTelemetrySection.classList.remove("hidden");

      if (chunkTelemetrySubtitle) {
        chunkTelemetrySubtitle.textContent =
          "Per-run wall-clock latency, chunk/signal totals, and aggregate input/output token allocation across historical evaluations";
      }

      chunkTelemetryTableHead.innerHTML = `
        <tr>
          <th>Run</th>
          <th>Model / Provider</th>
          <th class="telemetry-col-center">Signals</th>
          <th class="telemetry-col-duration">Duration</th>
          <th class="telemetry-col-num">Input Tokens</th>
          <th class="telemetry-col-num">Output Tokens</th>
          <th class="telemetry-col-num">Total Tokens</th>
        </tr>
      `;

      const maxDur = Math.max(...runs.map((r) => Number(r.duration_seconds) || 0), 0.1);
      chunkTelemetryTableBody.innerHTML = "";

      let sumChunks = 0;
      let sumSignals = 0;
      let sumDur = 0;
      let sumIn = 0;
      let sumOut = 0;
      let sumTot = 0;

      runs.forEach((run) => {
        const dur = Number(run.duration_seconds) || 0;
        const inTok = Number(run.input_tokens) || 0;
        const outTok = Number(run.output_tokens) || 0;
        const totTok = Number(run.total_tokens) || 0;
        const chunksCnt = Number(run.chunks_count) || 0;
        const sigsCnt = Number(run.signals_count) || 0;

        sumChunks += chunksCnt;
        sumSignals += sigsCnt;
        sumDur += dur;
        sumIn += inTok;
        sumOut += outTok;
        sumTot += totTok;

        const rProvs = Array.isArray(run.providers) ? run.providers.map(cleanMetaStr).filter(Boolean) : [];
        const rMods = Array.isArray(run.models) ? run.models.map(cleanMetaStr).filter(Boolean) : [];
        const modelDisplay = rProvs.length > 0 && rMods.length > 0
          ? `${rProvs.join(", ")} / ${rMods.join(", ")}`
          : (rMods.join(", ") || rProvs.join(", ") || "—");

        const barPct = Math.max(3, Math.min(100, Math.round((dur / maxDur) * 100)));
        const isOutlier = dur >= 20.0;
        const barClass = isOutlier ? "duration-bar-outlier" : "duration-bar-normal";
        const chunksDetail = chunksCnt > 0
          ? `<div class="telemetry-signals-detail">${chunksCnt} ${chunksCnt === 1 ? "chunk" : "chunks"}</div>`
          : "";

        const tr = document.createElement("tr");
        tr.className = "telemetry-row";
        tr.innerHTML = `
          <td>
            <div class="telemetry-primary-label">${escapeHtml(run.label || "Evaluation Run")}</div>
            ${run.report_filename ? `<div class="telemetry-secondary-label">${escapeHtml(run.report_filename)}</div>` : ""}
          </td>
          <td>
            <div class="telemetry-model-name" title="${escapeHtml(modelDisplay)}">${escapeHtml(modelDisplay)}</div>
          </td>
          <td class="telemetry-col-center">
            <span class="telemetry-signals-count">${sigsCnt}</span>
            ${chunksDetail}
          </td>
          <td>
            <div class="duration-cell">
              <span class="duration-value">${dur.toFixed(2)}s</span>
              <div class="duration-bar-track">
                <div class="duration-bar-fill ${barClass}" style="width: ${barPct}%"></div>
              </div>
              ${isOutlier ? '<span class="duration-outlier-pill" title="High latency run (&gt;= 20.0s)">outlier</span>' : ""}
            </div>
          </td>
          <td class="telemetry-num">${inTok.toLocaleString()}</td>
          <td class="telemetry-num">${outTok.toLocaleString()}</td>
          <td class="telemetry-num telemetry-num-total">${totTok.toLocaleString()}</td>
        `;
        chunkTelemetryTableBody.appendChild(tr);
      });

      const chunkSummaryText = sumChunks > 0
        ? ` (${sumChunks} ${sumChunks === 1 ? "chunk" : "chunks"}, ${sumSignals} signals)`
        : ` (${sumSignals} signals)`;

      chunkTelemetryTableFoot.innerHTML = `
        <tr class="telemetry-total-row">
          <td colspan="3">Aggregate Across ${runs.length} ${runs.length === 1 ? "Run" : "Runs"}${escapeHtml(chunkSummaryText)}</td>
          <td class="telemetry-duration-total">${sumDur.toFixed(2)}s total</td>
          <td class="telemetry-num">${sumIn.toLocaleString()}</td>
          <td class="telemetry-num">${sumOut.toLocaleString()}</td>
          <td class="telemetry-num telemetry-num-total">${sumTot.toLocaleString()}</td>
        </tr>
      `;
      return;
    }

    // Individual report mode
    const chunks = Array.isArray(report?.hiring_signals?.chunk_executions)
      ? report.hiring_signals.chunk_executions
      : [];
    if (chunks.length === 0) {
      chunkTelemetrySection.classList.add("hidden");
      return;
    }
    chunkTelemetrySection.classList.remove("hidden");

    if (chunkTelemetrySubtitle) {
      chunkTelemetrySubtitle.textContent =
        "Per-chunk latency, checkpoint resume status, signal deduplication, and input/output token allocation";
    }

    chunkTelemetryTableHead.innerHTML = `
      <tr>
        <th>Chunk</th>
        <th>Model / Status</th>
        <th class="telemetry-col-center">Signals</th>
        <th class="telemetry-col-duration">Duration</th>
        <th class="telemetry-col-num">Input Tokens</th>
        <th class="telemetry-col-num">Output Tokens</th>
        <th class="telemetry-col-num">Total Tokens</th>
      </tr>
    `;

    const maxDur = Math.max(...chunks.map((c) => Number(c.duration_seconds) || 0), 0.1);
    chunkTelemetryTableBody.innerHTML = "";

    let totalFiles = 0;
    let totalDurSum = 0;
    let totalInSum = 0;
    let totalOutSum = 0;
    let totalTokSum = 0;

    chunks.forEach((ce, idx) => {
      const cIdx = ce.chunk_index || idx + 1;
      const cTotal = ce.total_chunks || chunks.length;
      const filesCnt = Number(ce.files_count) || 0;
      const estTok = Number(ce.estimated_tokens) || 0;
      const dur = Number(ce.duration_seconds) || 0;
      const inTok = Number(ce.input_tokens) || 0;
      const outTok = Number(ce.output_tokens) || 0;
      const totTok = Number(ce.total_tokens) || 0;
      const rawCnt = Number(ce.raw_signals_count) || 0;
      const addedCnt = Number(ce.added_signals_count) || 0;
      const dedupCnt = Number(ce.deduplicated_signals_count) || 0;
      const isResumed = Boolean(ce.resumed);

      totalFiles += filesCnt;
      totalDurSum += dur;
      totalInSum += inTok;
      totalOutSum += outTok;
      totalTokSum += totTok;

      const ceProv = cleanMetaStr(ce.provider) || singleReportProvider;
      const ceMod = cleanMetaStr(ce.model) || singleReportModel;
      const modelDisplay = (hasMultiProviders && ceProv && ceMod)
        ? `${ceProv} / ${ceMod}`
        : (ceMod || ceProv || "—");
      const modelTooltip = (ceProv || ceMod)
        ? `Provider: ${ceProv || "unknown"} · Model: ${ceMod || "default"}`
        : "";

      const statusBadge = isResumed
        ? '<span class="chunk-status-pill chunk-status-resumed">Resumed</span>'
        : '<span class="chunk-status-pill chunk-status-live">Live</span>';

      const dedupHtml = dedupCnt > 0
        ? `<div class="telemetry-signals-detail">${rawCnt} raw · ${dedupCnt} dedup</div>`
        : (rawCnt > addedCnt
          ? `<div class="telemetry-signals-detail">${rawCnt} raw</div>`
          : "");

      const barPct = Math.max(3, Math.min(100, Math.round((dur / maxDur) * 100)));
      const isOutlier = dur >= 20.0;
      const barClass = isOutlier ? "duration-bar-outlier" : "duration-bar-normal";
      const fileLabel = `${filesCnt} ${filesCnt === 1 ? "file" : "files"}`;
      const estTitle = estTok > 0 ? `Estimated input context: ${estTok.toLocaleString()} tokens` : "";

      const tr = document.createElement("tr");
      tr.className = "telemetry-row";
      tr.innerHTML = `
        <td>
          <div class="telemetry-primary-label" title="${escapeHtml(estTitle)}">Chunk ${cIdx} / ${cTotal}</div>
          <div class="telemetry-secondary-label">${escapeHtml(fileLabel)}</div>
        </td>
        <td>
          <div class="telemetry-model-status-cell">
            <div class="telemetry-model-name" title="${escapeHtml(modelTooltip)}">${escapeHtml(modelDisplay)}</div>
            ${statusBadge}
          </div>
        </td>
        <td class="telemetry-col-center">
          <span class="telemetry-signals-count">${addedCnt}</span>
          ${dedupHtml}
        </td>
        <td>
          <div class="duration-cell">
            <span class="duration-value">${dur.toFixed(2)}s</span>
            <div class="duration-bar-track">
              <div class="duration-bar-fill ${barClass}" style="width: ${barPct}%"></div>
            </div>
            ${isOutlier ? '<span class="duration-outlier-pill" title="High latency outlier (&gt;= 20.0s)">outlier</span>' : ""}
          </div>
        </td>
        <td class="telemetry-num">${inTok.toLocaleString()}</td>
        <td class="telemetry-num">${outTok.toLocaleString()}</td>
        <td class="telemetry-num telemetry-num-total">${totTok.toLocaleString()}</td>
      `;
      chunkTelemetryTableBody.appendChild(tr);
    });

    const reportDur = Number(report?.duration_seconds || 0);
    const finalDur = (reportDur > 0 && reportDur >= totalDurSum) ? reportDur : totalDurSum;
    const totalUsage = report?.total_usage;
    const finalIn = (totalUsage && Number(totalUsage.input_tokens) > 0) ? Number(totalUsage.input_tokens) : totalInSum;
    const finalOut = (totalUsage && Number(totalUsage.output_tokens) > 0) ? Number(totalUsage.output_tokens) : totalOutSum;
    const finalTot = (totalUsage && Number(totalUsage.total_tokens) > 0) ? Number(totalUsage.total_tokens) : totalTokSum;

    chunkTelemetryTableFoot.innerHTML = `
      <tr class="telemetry-total-row">
        <td colspan="3">Aggregate Telemetry (${chunks.length} ${chunks.length === 1 ? "chunk" : "chunks"}, ${totalFiles} ${totalFiles === 1 ? "file" : "files"})</td>
        <td class="telemetry-duration-total">${finalDur.toFixed(2)}s wall-clock</td>
        <td class="telemetry-num">${finalIn.toLocaleString()}</td>
        <td class="telemetry-num">${finalOut.toLocaleString()}</td>
        <td class="telemetry-num telemetry-num-total">${finalTot.toLocaleString()}</td>
      </tr>
    `;
  }

  function countStatus(signals, statusName) {
    return signals.filter((s) => (s.status || "").toLowerCase() === statusName.toLowerCase()).length;
  }

  function renderDimensionMatrix(signals) {
    if (!dimensionChipsContainer) return;

    // Aggregate counts per dimension
    const dimCounts = new Map();
    signals.forEach((s) => {
      const dim = s.signal_dimension || "Engineering Craft";
      dimCounts.set(dim, (dimCounts.get(dim) || 0) + 1);
    });

    const sortedDims = Array.from(dimCounts.entries()).sort((a, b) => b[1] - a[1]);

    // Update Dropdown selector
    if (dimensionFilterSelect) {
      const curVal = dimensionFilterSelect.value;
      dimensionFilterSelect.innerHTML = `<option value="ALL">All Dimensions (${signals.length})</option>`;
      sortedDims.forEach(([dim, count]) => {
        const opt = document.createElement("option");
        opt.value = dim;
        opt.textContent = `${dim} (${count})`;
        dimensionFilterSelect.appendChild(opt);
      });
      dimensionFilterSelect.value = curVal;
    }

    // Render Dimension Chips
    dimensionChipsContainer.innerHTML = sortedDims
      .map(([dim, count]) => {
        const isActive = activeDimensionFilter === dim;
        return `
          <button type="button" class="dim-chip ${isActive ? "active" : ""}" data-dimension="${escapeHtml(dim)}">
            <span>${escapeHtml(dim)}</span>
            <span class="dim-count">${count}</span>
          </button>
        `;
      })
      .join("");

    // Add click handlers on chips
    dimensionChipsContainer.querySelectorAll(".dim-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const targetDim = chip.getAttribute("data-dimension");
        if (activeDimensionFilter === targetDim) {
          activeDimensionFilter = "ALL";
        } else {
          activeDimensionFilter = targetDim;
        }
        if (dimensionFilterSelect) dimensionFilterSelect.value = activeDimensionFilter;
        renderActiveView();
      });
    });
  }

  // Resolve effective contributors with deterministic fallback to repository overview
  function getEffectiveContributorsForSignal(sig, report) {
    if (!sig) return [];
    if (Array.isArray(sig.contributors) && sig.contributors.length > 0) {
      return sig.contributors;
    }
    if (Array.isArray(sig.evidence_details) && sig.evidence_details.length > 0) {
      const aggMap = new Map();
      sig.evidence_details.forEach((ed) => {
        if (Array.isArray(ed.contributors)) {
          ed.contributors.forEach((c) => {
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
    if (sig.primary_contributor) {
      return [{
        name: sig.primary_contributor,
        ownership_percentage: 100,
        commit_count: 1,
      }];
    }
    const r = report || (currentMode === "consolidated" && consolidatedReportData ? consolidatedReportData : activeReportData);
    const repoContribs = r?.repository_overview?.contributors;
    if (Array.isArray(repoContribs) && repoContribs.length > 0) {
      return repoContribs.map((c) => ({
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

  // Contributor Combobox & Modal UI Helpers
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
      contributorOptionsList.querySelectorAll(".contributor-checkbox").forEach((cb) => {
        const name = cb.getAttribute("data-name");
        cb.checked = selectedContributors.has(name);
        const optRow = cb.closest(".multiselect-option");
        if (optRow) {
          optRow.classList.toggle("selected", selectedContributors.has(name));
        }
      });
    }

    if (contributorFilterSelect) {
      if (selectedContributors.size === 0) {
        contributorFilterSelect.value = "all";
        activeContributorFilter = "all";
      } else {
        Array.from(contributorFilterSelect.options).forEach((opt) => {
          opt.selected = selectedContributors.has(opt.value);
        });
        activeContributorFilter = Array.from(selectedContributors)[0];
      }
    }
  }

  function selectSingleContributor(name) {
    selectedContributors.clear();
    if (name && name !== "all") {
      selectedContributors.add(name);
      activeContributorFilter = name;
    } else {
      activeContributorFilter = "all";
    }
    updateContributorComboboxUI();
    renderActiveView();
  }

  function openContributorsModal(title, contributors) {
    if (!contributorsModal) return;
    if (contributorsModalTitle) contributorsModalTitle.textContent = title || "Contributors worked in this signal";
    if (contributorsModalBody) {
      contributorsModalBody.innerHTML = "";
      (contributors || []).forEach((c, index) => {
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

  function populateContributorFilter(signals, repoOverview) {
    if (!contributorFilterSelect) return;
    const previous = activeContributorFilter || contributorFilterSelect.value;
    contributorFilterSelect.innerHTML = '<option value="all">All Contributors</option>';

    if (contributorOptionsList) {
      contributorOptionsList.innerHTML = "";
    }

    const commitShares = {};
    if (repoOverview && Array.isArray(repoOverview.contributors)) {
      repoOverview.contributors.forEach((c) => {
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
    (signals || []).forEach((sig) => {
      const eff = getEffectiveContributorsForSignal(sig, activeReportData);
      const seenForSig = new Set();
      eff.forEach((c) => {
        if (c && c.name) seenForSig.add(c.name);
      });
      seenForSig.forEach((name) => {
        contribCounts[name] = (contribCounts[name] || 0) + 1;
      });
    });

    Object.keys(commitShares).forEach((name) => {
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

    contribNames.forEach((name) => {
      const count = contribCounts[name];
      const share = commitShares[name];
      let shareStr = "";
      if (share && share.commit_percentage !== undefined && share.commit_percentage > 0) {
        shareStr = ` • ${share.commit_percentage}% repo`;
      }
      const label = `${name} (${count} signal${count === 1 ? '' : 's'}${shareStr})`;
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = label;
      contributorFilterSelect.appendChild(opt);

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
        badgeSpan.textContent = `${count} signal${count === 1 ? '' : 's'}${shareStr}`;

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
          renderActiveView();
        });

        cb.addEventListener("change", (e) => {
          e.stopPropagation();
          if (cb.checked) {
            selectedContributors.add(name);
          } else {
            selectedContributors.delete(name);
          }
          updateContributorComboboxUI();
          renderActiveView();
        });

        contributorOptionsList.appendChild(optionRow);
      }
    });

    if (previous && Array.from(contributorFilterSelect.options).some((o) => o.value === previous)) {
      contributorFilterSelect.value = previous;
      activeContributorFilter = previous;
    } else if (selectedContributors.size === 0) {
      contributorFilterSelect.value = "all";
      activeContributorFilter = "all";
    }
    updateContributorComboboxUI();
  }

  function renderCandidateFootprintBanner(signals, selectedContributor, filteredSignals) {
    if (!candidateFootprintBanner) return;
    if (!selectedContributor || selectedContributor === "all") {
      candidateFootprintBanner.classList.add("hidden");
      candidateFootprintBanner.innerHTML = "";
      return;
    }

    const report = currentMode === "consolidated" && consolidatedReportData ? consolidatedReportData : activeReportData;
    const overview = report ? report.repository_overview : null;
    let contribMeta = null;
    if (overview && Array.isArray(overview.contributors)) {
      contribMeta = overview.contributors.find(
        (c) => c.name && c.name.toLowerCase() === selectedContributor.toLowerCase()
      );
    }

    const candSignals = filteredSignals || [];
    const demCount = candSignals.filter((s) => (s.status || "").toLowerCase() === "demonstrated").length;
    const potCount = candSignals.filter((s) => (s.status || "").toLowerCase() === "potential").length;
    const gapCount = candSignals.filter((s) => (s.status || "").toLowerCase() === "gap").length;
    const unkCount = candSignals.filter((s) => (s.status || "").toLowerCase() === "unknown").length;

    // Dimensions where candidate has demonstrated strengths
    const demonstratedDims = Array.from(
      new Set(
        candSignals
          .filter((s) => (s.status || "").toLowerCase() === "demonstrated")
          .map((s) => s.signal_dimension || "Engineering Craft")
      )
    );

    let emailHtml = "";
    if (contribMeta && contribMeta.email) {
      emailHtml = `<span class="candidate-email font-mono">&lt;${escapeHtml(contribMeta.email)}&gt;</span>`;
    }

    let statsHtml = "";
    if (contribMeta) {
      const commitPct = contribMeta.commit_percentage !== undefined ? `${contribMeta.commit_percentage}%` : "—";
      const commitsCnt = contribMeta.commits_count !== undefined ? contribMeta.commits_count : "—";
      const filesCnt = contribMeta.files_touched_count !== undefined ? contribMeta.files_touched_count : "—";
      let dateRangeStr = "";
      if (contribMeta.first_commit_date || contribMeta.latest_commit_date) {
        const d1 = contribMeta.first_commit_date ? contribMeta.first_commit_date.split("T")[0] : "";
        const d2 = contribMeta.latest_commit_date ? contribMeta.latest_commit_date.split("T")[0] : "";
        dateRangeStr = d1 && d2 ? (d1 === d2 ? d1 : `${d1} to ${d2}`) : (d1 || d2);
      }

      statsHtml = `
        <div class="candidate-stats-grid">
          <div class="cand-stat-item">
            <span class="cand-stat-label">Commit Share</span>
            <span class="cand-stat-value">${commitPct} <small class="text-muted">(${commitsCnt} commits)</small></span>
          </div>
          <div class="cand-stat-item">
            <span class="cand-stat-label">Files Authored</span>
            <span class="cand-stat-value">${filesCnt} files</span>
          </div>
          ${dateRangeStr ? `
            <div class="cand-stat-item">
              <span class="cand-stat-label">Active Period</span>
              <span class="cand-stat-value">${escapeHtml(dateRangeStr)}</span>
            </div>
          ` : ""}
          ${contribMeta.latest_commit_sha ? `
            <div class="cand-stat-item">
              <span class="cand-stat-label">Latest Commit</span>
              <span class="cand-stat-value font-mono">${escapeHtml(contribMeta.latest_commit_sha)}</span>
            </div>
          ` : ""}
        </div>
      `;
    }

    let dimBadgesHtml = "";
    if (demonstratedDims.length > 0) {
      dimBadgesHtml = `
        <div class="candidate-dims-row">
          <span class="candidate-dims-label">Demonstrated Dimensions:</span>
          <div class="candidate-dims-chips">
            ${demonstratedDims.map((d) => `<span class="cand-dim-badge">${escapeHtml(d)}</span>`).join("")}
          </div>
        </div>
      `;
    }

    candidateFootprintBanner.innerHTML = `
      <div class="candidate-footprint-card">
        <div class="candidate-footprint-header">
          <div class="candidate-identity">
            <span class="candidate-avatar">👤</span>
            <div class="candidate-title-block">
              <div class="candidate-name-row">
                <h4 class="candidate-name">${escapeHtml(selectedContributor)}</h4>
                ${emailHtml}
                <span class="candidate-signal-count-badge">${candSignals.length} Attributed Signal${candSignals.length === 1 ? "" : "s"}</span>
              </div>
              <p class="candidate-subtitle">Candidate Contribution &amp; Observable Hiring Footprint</p>
            </div>
          </div>
          <button type="button" id="clear-candidate-filter-btn" class="reset-candidate-btn" title="Clear Candidate Filter">
            ✕ Clear Filter
          </button>
        </div>

        ${statsHtml}

        <div class="candidate-kpi-row">
          <div class="cand-kpi cand-kpi-dem">
            <span class="cand-kpi-icon">✓</span>
            <span class="cand-kpi-count">${demCount}</span>
            <span class="cand-kpi-label">Demonstrated</span>
          </div>
          <div class="cand-kpi cand-kpi-pot">
            <span class="cand-kpi-icon">◈</span>
            <span class="cand-kpi-count">${potCount}</span>
            <span class="cand-kpi-label">Potential</span>
          </div>
          <div class="cand-kpi cand-kpi-gap">
            <span class="cand-kpi-icon">!</span>
            <span class="cand-kpi-count">${gapCount}</span>
            <span class="cand-kpi-label">Gaps</span>
          </div>
          <div class="cand-kpi cand-kpi-unk">
            <span class="cand-kpi-icon">?</span>
            <span class="cand-kpi-count">${unkCount}</span>
            <span class="cand-kpi-label">Unverified</span>
          </div>
        </div>

        ${dimBadgesHtml}
      </div>
    `;

    const clearBtn = document.getElementById("clear-candidate-filter-btn");
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        selectedContributors.clear();
        if (contributorFilterSelect) contributorFilterSelect.value = "all";
        activeContributorFilter = "all";
        updateContributorComboboxUI();
        renderActiveView();
      });
    }

    candidateFootprintBanner.classList.remove("hidden");
  }

  function renderSignalsList(signals, isConsolidated) {
    if (!signalsContainer) return;

    // Filter signals
    let filtered = signals.filter((sig) => {
      // 1. Status Filter
      if (activeStatusFilter !== "ALL") {
        const st = (sig.status || "").toUpperCase();
        if (st !== activeStatusFilter) return false;
      }

      // 2. Dimension Filter
      if (activeDimensionFilter !== "ALL") {
        if ((sig.signal_dimension || "") !== activeDimensionFilter) return false;
      }

      // 3. Stakeholder Lens Preset Filter
      if (activeLens === "executive") {
        const execDims = new Set([
          "Architecture",
          "Security & Privacy",
          "Product Thinking",
          "Engineering Craft",
        ]);
        const isGap = (sig.status || "").toLowerCase() === "gap";
        if (!isGap && !execDims.has(sig.signal_dimension)) return false;
      } else if (activeLens === "recruiter") {
        const recruiterDims = new Set([
          "Documentation",
          "Product Thinking",
          "Portfolio Presentation",
          "Team Readiness",
          "Repository Organization",
          "Engineering Judgment",
          "Tooling & DevEx",
        ]);
        const isGap = (sig.status || "").toLowerCase() === "gap";
        if (!isGap && !recruiterDims.has(sig.signal_dimension)) return false;
      } else if (activeLens === "architect") {
        const architectDims = new Set([
          "Architecture",
          "Engineering Craft",
          "Testing Discipline",
          "Security & Privacy",
          "Reliability & Operations",
          "API Quality",
          "Data Architecture",
          "Performance",
          "CI/CD & Delivery",
          "Domain & Project Type",
          "AI/LLM Engineering",
        ]);
        if (!architectDims.has(sig.signal_dimension)) return false;
      }

      // 3.5 Contributor Filter
      if (selectedContributors.size > 0) {
        const eff = getEffectiveContributorsForSignal(sig, activeReportData);
        const matchesList = eff.some((c) => c && c.name && selectedContributors.has(c.name));
        if (!matchesList) return false;
      } else if (activeContributorFilter && activeContributorFilter !== "all") {
        const cand = activeContributorFilter.toLowerCase();
        const eff = getEffectiveContributorsForSignal(sig, activeReportData);
        const matchesList = eff.some((c) => c && c.name && c.name.toLowerCase() === cand);
        if (!matchesList) return false;
      }

      // 4. Search Query
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        const eff = getEffectiveContributorsForSignal(sig, activeReportData);
        const text = [
          sig.title,
          sig.summary,
          sig.hiring_relevance,
          sig.recommendation,
          sig.signal_dimension,
          (sig.models || []).join(" "),
          (sig.providers || []).join(" "),
          sig.primary_contributor || "",
          ...(eff.map((c) => `${c.name} ${c.email || ""}`)),
          ...(sig.evidence || []),
          ...((sig.evidence_details || []).map((d) => d.excerpt || "")),
        ]
          .join(" ")
          .toLowerCase();

        if (!text.includes(q)) return false;
      }

      return true;
    });

    // Sort signals
    filtered.sort((a, b) => {
      if (sortCriteria === "tech-depth") {
        const evA = (a.evidence || []).length;
        const evB = (b.evidence || []).length;
        if (evA !== evB) return evB - evA;
        return (b.confidence || 0) - (a.confidence || 0);
      }
      if (sortCriteria === "readiness") {
        const isDocA =
          a.signal_dimension === "Documentation" ||
          a.signal_dimension === "Portfolio Presentation";
        const isDocB =
          b.signal_dimension === "Documentation" ||
          b.signal_dimension === "Portfolio Presentation";
        if (isDocA && !isDocB) return -1;
        if (!isDocA && isDocB) return 1;
        const isGapA = (a.status || "").toLowerCase() === "gap";
        const isGapB = (b.status || "").toLowerCase() === "gap";
        if (isGapA && !isGapB) return -1;
        if (!isGapA && isGapB) return 1;
        return (b.confidence || 0) - (a.confidence || 0);
      }
      if (sortCriteria === "status-strength") {
        const rank = { demonstrated: 1, potential: 2, gap: 3, unknown: 4 };
        const ra = rank[(a.status || "").toLowerCase()] || 5;
        const rb = rank[(b.status || "").toLowerCase()] || 5;
        if (ra !== rb) return ra - rb;
        return (b.confidence || 0) - (a.confidence || 0);
      }
      if (sortCriteria === "status-gap") {
        const rank = { gap: 1, potential: 2, demonstrated: 3, unknown: 4 };
        const ra = rank[(a.status || "").toLowerCase()] || 5;
        const rb = rank[(b.status || "").toLowerCase()] || 5;
        if (ra !== rb) return ra - rb;
        return (b.confidence || 0) - (a.confidence || 0);
      }
      if (sortCriteria === "confidence") {
        return (b.confidence || 0) - (a.confidence || 0);
      }
      if (sortCriteria === "dimension") {
        return (a.signal_dimension || "").localeCompare(b.signal_dimension || "");
      }
      return 0;
    });

    // Render Candidate Footprint Banner if a contributor is selected
    let effSelectedCand = "all";
    if (selectedContributors.size === 1) {
      effSelectedCand = Array.from(selectedContributors)[0];
    } else if (selectedContributors.size > 1) {
      effSelectedCand = Array.from(selectedContributors).join(", ");
    } else if (activeContributorFilter && activeContributorFilter !== "all") {
      effSelectedCand = activeContributorFilter;
    }
    renderCandidateFootprintBanner(signals, effSelectedCand, filtered);

    if (filtered.length === 0) {
      signalsContainer.innerHTML = "";
      emptyState.classList.remove("hidden");
      return;
    }

    emptyState.classList.add("hidden");

    signalsContainer.innerHTML = filtered
      .map((sig) => buildSignalCardHtml(sig, isConsolidated))
      .join("");

    if (isCompactView) {
      signalsContainer.classList.add("compact-card-view");
    } else {
      signalsContainer.classList.remove("compact-card-view");
    }

    // Attach card click expansion in compact view
    signalsContainer.querySelectorAll(".signal-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (
          isCompactView &&
          !e.target.closest("button") &&
          !e.target.closest("a") &&
          !e.target.closest("summary")
        ) {
          card.classList.toggle("expanded-card");
        }
      });
    });

    // Attach click listeners on contributor buttons and name links
    signalsContainer.querySelectorAll(".contributor-label-btn, .contributor-more-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const sigTitle = btn.getAttribute("data-sig-title");
        const sig = (signals || []).find((s) => s.title.replace(/^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*/i, "").trim() === sigTitle);
        if (sig) {
          const eff = getEffectiveContributorsForSignal(sig, activeReportData);
          openContributorsModal("Contributors worked in this signal", eff);
        }
      });
    });

    signalsContainer.querySelectorAll(".contributor-pill, .contributor-name-link").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.stopPropagation();
        const candName = link.getAttribute("data-contributor");
        if (candName) {
          selectSingleContributor(candName);
        }
      });
    });
  }

  function buildSignalCardHtml(sig, isConsolidated) {
    const status = (sig.status || "demonstrated").toLowerCase();
    const cleanTitle = sig.title.replace(/^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*/i, "").trim();

    let statusLabel = "✓ DEMONSTRATED STRENGTH";
    let statusClass = "status-badge-demonstrated";
    let cardClass = "signal-card-demonstrated";

    if (status === "potential") {
      statusLabel = "◈ POTENTIAL SIGNAL";
      statusClass = "status-badge-potential";
      cardClass = "signal-card-potential";
    } else if (status === "gap") {
      statusLabel = "! PORTFOLIO GAP";
      statusClass = "status-badge-gap";
      cardClass = "signal-card-gap";
    } else if (status === "unknown") {
      statusLabel = "? UNVERIFIED";
      statusClass = "status-badge-unknown";
      cardClass = "signal-card-unknown";
    }

    const confPct = Math.round((sig.confidence || 1.0) * 100);

    // Multi-report verified badge for consolidated view
    let verifiedBadge = "";
    if (isConsolidated && sig.occurrence_count && sig.total_reports_count) {
      const runsTitle = sig.report_labels ? `Runs: ${sig.report_labels.join(", ")}` : "";
      verifiedBadge = `
        <span class="verification-badge" title="${escapeHtml(runsTitle)}">
          Verified in ${sig.occurrence_count} / ${sig.total_reports_count} reports
        </span>
      `;
    }

    // Evidence badges
    const evidenceList = sig.evidence || [];
    const evidenceBadgesHtml = evidenceList
      .slice(0, 8)
      .map((loc) => `<span class="evidence-badge">${escapeHtml(loc)}</span>`)
      .join("");

    const currentReport = (currentMode === "consolidated" && consolidatedReportData)
      ? consolidatedReportData
      : activeReportData;
    const sigProvenance = resolveSignalProvenance(sig, currentReport);
    let modelRowHtml = "";
    if (sigProvenance.pairs.length > 0) {
      const displayVals = sigProvenance.pairs.map((p) => (
        (sigProvenance.hasMultiProviders && p.provider) ? `${p.provider} / ${p.model}` : p.model
      ));
      const tooltipParts = sigProvenance.pairs.map((p) => (
        p.provider ? `Provider: ${p.provider} · Model: ${p.model}` : `Model: ${p.model}`
      ));
      const modelLabel = displayVals.length > 1 ? "Models" : "Model";
      modelRowHtml = `
        <div class="finding-model-row">
          <span class="finding-model-badge" title="${escapeHtml(tooltipParts.join(" | "))}">
            <span class="model-badge-label">${modelLabel}</span>
            <span class="model-badge-value">${escapeHtml(displayVals.join(", "))}</span>
          </span>
        </div>
      `;
    }

    const effContribs = getEffectiveContributorsForSignal(sig, currentReport);
    let contribRowHtml = "";
    if (effContribs && effContribs.length > 0) {
      const isSingle = effContribs.length === 1;
      const primary = effContribs[0];
      if (isSingle) {
        contribRowHtml = `
          <div class="finding-contributor-row">
            <button type="button" class="contributor-label-btn" data-sig-title="${escapeHtml(cleanTitle)}" title="View contributor details">
              Contributor
            </button>
            <div class="contributor-names-inline">
              <button type="button" class="contributor-name-link" data-contributor="${escapeHtml(primary.name)}" title="Click to filter signals by ${escapeHtml(primary.name)} (${primary.ownership_percentage ?? 100}%)">
                ${escapeHtml(primary.name)}
              </button>
            </div>
          </div>
        `;
      } else {
        const moreCount = effContribs.length - 1;
        contribRowHtml = `
          <div class="finding-contributor-row">
            <button type="button" class="contributor-label-btn" data-sig-title="${escapeHtml(cleanTitle)}" title="View all ${effContribs.length} contributors">
              Contributors
            </button>
            <div class="contributor-names-inline">
              <button type="button" class="contributor-name-link" data-contributor="${escapeHtml(primary.name)}" title="Click to filter signals by ${escapeHtml(primary.name)} (${primary.ownership_percentage ?? 100}%)">
                ${escapeHtml(primary.name)}
              </button>
              <span class="contributor-separator">,</span>
              <button type="button" class="contributor-more-btn" data-sig-title="${escapeHtml(cleanTitle)}" title="Click to view all ${effContribs.length} contributors">
                ${moreCount}+
              </button>
            </div>
          </div>
        `;
      }
    }

    // Collapsible Code Snippets if evidence_details present
    let detailsHtml = "";
    if (sig.evidence_details && sig.evidence_details.length > 0) {
      const snippets = sig.evidence_details
        .filter((d) => d.excerpt)
        .map((d) => {
          const locStr = d.location || d.path || "Repository Code";
          return `
            <div class="evidence-code-item" style="margin-bottom: 0.5rem;">
              <div class="evidence-file-header" style="font-size: 0.72rem; font-weight: 700; color: var(--text-muted); margin-bottom: 0.25rem; display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; flex-wrap: wrap;">
                <span>${escapeHtml(locStr)}</span>
              </div>
              <pre class="evidence-snippet">${escapeHtml(d.excerpt)}</pre>
            </div>
          `;
        })
        .join("");

      if (snippets) {
        detailsHtml = `
          <details class="evidence-accordion">
            <summary class="evidence-summary-btn">
              View Verified Repository Code Excerpts (${sig.evidence_details.length})
            </summary>
            <div style="padding: 0.75rem;">
              ${snippets}
            </div>
          </details>
        `;
      }
    }

    return `
      <article class="signal-card ${cardClass}">
        <div class="signal-card-header">
          <div class="signal-title-area">
            <div class="signal-badges-row">
              <span class="status-badge ${statusClass}">${statusLabel}</span>
              <span class="dim-pill">${escapeHtml(sig.signal_dimension || "Engineering Craft")}</span>
              <span class="confidence-pill">${confPct}% confidence</span>
              ${verifiedBadge}
            </div>
            ${modelRowHtml}
            ${contribRowHtml}
            <h3 class="signal-title">${escapeHtml(cleanTitle)}</h3>
          </div>
        </div>

        <div class="signal-content-grid">
          <!-- What Repo Demonstrates -->
          <div class="signal-section-block">
            <span class="signal-section-label">What the Repository Demonstrates</span>
            <p class="signal-summary-text">${escapeHtml(sig.summary || cleanTitle)}</p>
          </div>

          <!-- Why Hiring Teams Care -->
          <div class="signal-section-block">
            <span class="signal-section-label">Why Hiring Teams Care</span>
            <div class="signal-relevance-box">
              ${escapeHtml(sig.hiring_relevance || "Provides observable engineering evidence for candidate evaluation.")}
            </div>
          </div>

          <!-- Interview Talking Point / Recommendation -->
          <div class="signal-section-block">
            <span class="signal-section-label">${status === "demonstrated" ? "Interview Talking Point" : "Actionable Polish Opportunity"}</span>
            <div class="signal-recommendation-box">
              ${escapeHtml(sig.recommendation || (status === "demonstrated" ? "Highlight this craft signal in technical interviews." : "Address this gap to strengthen portfolio presentation."))}
            </div>
          </div>
        </div>

        <!-- Evidence List & Code Excerpts -->
        ${evidenceList.length > 0 ? `
          <div class="evidence-section">
            <span class="evidence-header evidence-section-header">Verified Evidence in Repository</span>
            <div class="evidence-badges">${evidenceBadgesHtml}</div>
            ${detailsHtml}
          </div>
        ` : ""}
      </article>
    `;
  }

  // Event Listeners
  function setupEventListeners() {
    // 1. View Mode (Individual vs Consolidated)
    if (viewModeSelector) {
      viewModeSelector.addEventListener("change", (e) => {
        currentMode = e.target.value;
        renderActiveView();
      });
    }

    // 2. Report Selector
    if (reportSelector) {
      reportSelector.addEventListener("change", (e) => {
        const filename = e.target.value;
        if (filename) {
          loadIndividualReport(filename);
        }
      });
    }

    // 3. Status Filter Pills
    statusFilterPills.forEach((pill) => {
      pill.addEventListener("click", () => {
        statusFilterPills.forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        activeStatusFilter = pill.getAttribute("data-status");
        renderActiveView();
      });
    });

    // 4. KPI Card clicks
    Object.entries(kpiCards).forEach(([statusKey, el]) => {
      if (el) {
        el.addEventListener("click", () => {
          activeStatusFilter = statusKey;
          statusFilterPills.forEach((p) => {
            if (p.getAttribute("data-status") === statusKey) {
              p.classList.add("active");
            } else {
              p.classList.remove("active");
            }
          });
          renderActiveView();
        });
      }
    });

    // 5. Dimension Reset button
    if (dimResetBtn) {
      dimResetBtn.addEventListener("click", () => {
        activeDimensionFilter = "ALL";
        if (dimensionFilterSelect) dimensionFilterSelect.value = "ALL";
        renderActiveView();
      });
    }

    // 6. Dimension dropdown
    if (dimensionFilterSelect) {
      dimensionFilterSelect.addEventListener("change", (e) => {
        activeDimensionFilter = e.target.value;
        renderActiveView();
      });
    }

    // 6.5 Contributor dropdown & Combobox Events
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

    document.addEventListener("click", (e) => {
      if (contributorFilterContainer && !contributorFilterContainer.contains(e.target)) {
        if (contributorDropdownMenu && !contributorDropdownMenu.classList.contains("hidden")) {
          contributorDropdownMenu.classList.add("hidden");
          if (contributorDropdownBtn) contributorDropdownBtn.setAttribute("aria-expanded", "false");
        }
      }
    });

    if (contributorSearchInput) {
      contributorSearchInput.addEventListener("input", (e) => {
        const q = (e.target.value || "").toLowerCase().trim();
        if (!contributorOptionsList) return;
        contributorOptionsList.querySelectorAll(".multiselect-option").forEach((opt) => {
          const name = (opt.getAttribute("data-name") || "").toLowerCase();
          const text = opt.textContent.toLowerCase();
          opt.style.display = (!q || name.includes(q) || text.includes(q)) ? "" : "none";
        });
      });
    }

    if (contributorSelectAllBtn) {
      contributorSelectAllBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (!contributorOptionsList) return;
        contributorOptionsList.querySelectorAll(".multiselect-option").forEach((opt) => {
          if (opt.style.display !== "none") {
            const name = opt.getAttribute("data-name");
            if (name) selectedContributors.add(name);
          }
        });
        updateContributorComboboxUI();
        renderActiveView();
      });
    }

    const handleClearContributors = (e) => {
      if (e) e.stopPropagation();
      selectedContributors.clear();
      if (contributorFilterSelect) contributorFilterSelect.value = "all";
      activeContributorFilter = "all";
      if (contributorSearchInput) {
        contributorSearchInput.value = "";
        if (contributorOptionsList) {
          contributorOptionsList.querySelectorAll(".multiselect-option").forEach((opt) => opt.style.display = "");
        }
      }
      if (contributorDropdownMenu && !contributorDropdownMenu.classList.contains("hidden")) {
        contributorDropdownMenu.classList.add("hidden");
        if (contributorDropdownBtn) contributorDropdownBtn.setAttribute("aria-expanded", "false");
      }
      updateContributorComboboxUI();
      renderActiveView();
    };

    if (contributorClearBtn) contributorClearBtn.addEventListener("click", handleClearContributors);
    if (contributorDropdownClearBtn) contributorDropdownClearBtn.addEventListener("click", handleClearContributors);

    if (contributorFilterSelect) {
      contributorFilterSelect.addEventListener("change", (e) => {
        activeContributorFilter = e.target.value;
        if (e.target.value === "all") {
          selectedContributors.clear();
        } else {
          selectedContributors.clear();
          Array.from(contributorFilterSelect.selectedOptions).forEach((opt) => {
            if (opt.value && opt.value !== "all") selectedContributors.add(opt.value);
          });
        }
        updateContributorComboboxUI();
        renderActiveView();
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
        if (exportPdfDropdown && !exportPdfDropdown.classList.contains("hidden")) {
          exportPdfDropdown.classList.add("hidden");
          if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
        }
      }
    });

    // 7. Search Input
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        searchQuery = e.target.value;
        if (!activeStackFilterQuery || activeStackFilterQuery.toLowerCase() !== searchQuery.toLowerCase()) {
          activeStackFilterQuery = null;
          document.querySelectorAll(".stack-filter-pill").forEach((p) => p.classList.remove("active"));
        }
        renderActiveView();
      });
    }

    // 8. Sort Select
    if (sortSelect) {
      sortSelect.addEventListener("change", (e) => {
        sortCriteria = e.target.value;
        renderActiveView();
      });
    }

    // 9. Copy Report Markdown
    if (copyMarkdownBtn) {
      copyMarkdownBtn.addEventListener("click", copyMarkdownReport);
    }

    // 10. Lens Preset Cards
    Object.entries(lensCards).forEach(([lensKey, card]) => {
      if (!card) return;
      card.addEventListener("click", (e) => {
        if (e.target.closest(".section-info-btn")) return;
        setLensFilter(lensKey);
      });
      card.addEventListener("keydown", (e) => {
        if (e.target.closest(".section-info-btn")) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          setLensFilter(lensKey);
        }
      });
    });

    // 11. Clear Lens Preset Filter
    if (clearLensBtn) {
      clearLensBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        activeLens = null;
        updateLensCardUI();
        renderActiveView();
      });
    }

    // 12. Toggle Compact / Detailed View
    if (toggleDensityBtn) {
      toggleDensityBtn.addEventListener("click", () => {
        isCompactView = !isCompactView;
        if (signalsContainer) {
          signalsContainer.classList.toggle("compact-card-view", isCompactView);
        }
        if (densityBtnLabel) {
          densityBtnLabel.textContent = isCompactView ? "Detailed View" : "Compact View";
        }
      });
    }

    // 13. Toggle Expand / Collapse All Code Excerpts
    if (toggleExcerptsBtn) {
      toggleExcerptsBtn.addEventListener("click", () => {
        allExcerptsExpanded = !allExcerptsExpanded;
        document.querySelectorAll("details.evidence-accordion").forEach((d) => {
          if (allExcerptsExpanded) {
            d.setAttribute("open", "true");
          } else {
            d.removeAttribute("open");
          }
        });
        if (excerptsBtnLabel) {
          excerptsBtnLabel.textContent = allExcerptsExpanded
            ? "Collapse All Code"
            : "Expand All Code";
        }
      });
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

    // 13.5 Chunk Telemetry Collapse Toggle
    if (toggleChunkTelemetryBtn) {
      toggleChunkTelemetryBtn.addEventListener("click", () => {
        const isCurrentlyExpanded = toggleChunkTelemetryBtn.getAttribute("aria-expanded") === "true";
        setChunkTelemetryExpanded(!isCurrentlyExpanded);
      });
    }

    // 14. 2-Option PDF Export Dropdown & Handlers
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
        exportPortfolioPdf({ includeTelemetry: false });
      });
    }

    if (exportPdfWithTelemetryBtn) {
      exportPdfWithTelemetryBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (exportPdfDropdown) {
          exportPdfDropdown.classList.add("hidden");
          if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");
        }
        exportPortfolioPdf({ includeTelemetry: true });
      });
    }

    document.addEventListener("click", (e) => {
      if (
        exportPdfDropdown &&
        exportPdfMenuBtn &&
        !exportPdfDropdown.contains(e.target) &&
        !exportPdfMenuBtn.contains(e.target)
      ) {
        exportPdfDropdown.classList.add("hidden");
        exportPdfMenuBtn.setAttribute("aria-expanded", "false");
      }
    });

    async function exportPortfolioPdf({ includeTelemetry = false } = {}) {
      closeDocModal();
      if (exportPdfDropdown) exportPdfDropdown.classList.add("hidden");
      if (exportPdfMenuBtn) exportPdfMenuBtn.setAttribute("aria-expanded", "false");

      const projectName = (manifestData && manifestData.project_name) || "portfolio-hiring-signals";
      const rawRunName = (activeReportData && (activeReportData.report_filename || activeReportData.filename)) || "";
      const currentRunName = rawRunName
        ? rawRunName.replace(/\.json$/i, "")
        : `${projectName}_hiring_signals`;
      const exportTitle = currentMode === "consolidated"
        ? `${projectName}_consolidated_hiring_signals`
        : currentRunName;

      const originalBtnHtml = exportPdfMenuBtn ? exportPdfMenuBtn.innerHTML : "";
      if (exportPdfMenuBtn) {
        exportPdfMenuBtn.innerHTML = `
          <svg class="w-4 h-4 animate-spin shrink-0" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor">
            <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
            <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z"></path>
          </svg>
          <span>Generating PDF...</span>
        `;
        exportPdfMenuBtn.disabled = true;
      }

      const hasTelemetryData = Boolean(
        chunkTelemetrySection &&
        !chunkTelemetrySection.classList.contains("hidden") &&
        !chunkTelemetrySection.hasAttribute("hidden")
      );
      const shouldIncludeTelemetry = Boolean(includeTelemetry) && hasTelemetryData;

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

        // Sync live details open/closed state to clone (WYSIWYG)
        const liveDetails = document.querySelectorAll("details");
        const cloneDetails = clone.querySelectorAll("details");
        liveDetails.forEach((ld, idx) => {
          if (cloneDetails[idx]) {
            if (ld.open) {
              cloneDetails[idx].setAttribute("open", "");
            } else {
              cloneDetails[idx].removeAttribute("open");
            }
          }
        });

        // Handle Chunk Execution & Token Telemetry section in PDF clone
        const cloneTelemetrySec = clone.querySelector("#chunk-telemetry-section");
        const cloneTelemetryWrap = clone.querySelector("#chunk-telemetry-table-wrapper");
        if (shouldIncludeTelemetry && cloneTelemetrySec) {
          cloneTelemetrySec.classList.remove("hidden", "is-collapsed");
          cloneTelemetrySec.removeAttribute("hidden");
          if (cloneTelemetryWrap) {
            cloneTelemetryWrap.classList.remove("hidden", "is-collapsed");
            cloneTelemetryWrap.hidden = false;
            cloneTelemetryWrap.removeAttribute("hidden");
            cloneTelemetryWrap.style.display = "";
          }
        } else if (cloneTelemetrySec) {
          cloneTelemetrySec.remove();
        }

        clone.querySelectorAll("script").forEach((s) => s.remove());
        clone.querySelectorAll(`
          header, .header-bar, .top-header, .portfolio-header,
          #portfolio-controls-bar, .header-controls,
          #section-doc-modal, .doc-modal-backdrop,
          #dimension-matrix-section, .dimension-matrix-section,
          .toast-notice,
          #stakeholder-lenses-section, .stakeholder-lenses-section,
          .stakeholder-lenses-wrapper, .perspectives-grid,
          .lenses-section, .perspective-card, .lens-card,
          #toggle-chunk-telemetry-btn,
          footer, .dashboard-footer, .portfolio-footer, #portfolio-footer
        `).forEach((el) => el.remove());

        const htmlSnapshot = "<!DOCTYPE html>\n" + clone.outerHTML;

        const response = await fetch("/api/export-pdf", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            html: htmlSnapshot,
            filename: `${exportTitle}.pdf`,
            footer_label: "Hiring Signals • Generated by ERBoard",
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
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" class="text-emerald-500">
              <polyline points="20 6 9 17 4 12"></polyline>
            </svg>
            <span>PDF Downloaded</span>
          `;
          setTimeout(cleanup, 2000);
        } else {
          cleanup();
        }
        showToast(`Exported ${exportTitle}.pdf successfully`);
      } else {
        if (exportPdfMenuBtn) {
          exportPdfMenuBtn.innerHTML = originalBtnHtml;
          exportPdfMenuBtn.disabled = false;
        }
        const wasDark = document.documentElement.classList.contains("dark");
        const prevTheme = document.documentElement.getAttribute("data-theme");
        const prevIncludeTelemetry = document.body
          ? document.body.classList.contains("print-include-telemetry")
          : false;
        const prevTelemetryExpanded = toggleChunkTelemetryBtn
          ? toggleChunkTelemetryBtn.getAttribute("aria-expanded") === "true"
          : false;

        document.documentElement.classList.remove("dark");
        document.documentElement.setAttribute("data-theme", "light");
        document.documentElement.classList.add("light-print-mode");
        if (document.body) {
          document.body.classList.remove("dark");
          document.body.setAttribute("data-theme", "light");
          document.body.classList.add("light-print-mode");
          document.body.classList.toggle("print-include-telemetry", shouldIncludeTelemetry);
        }
        if (shouldIncludeTelemetry) {
          setChunkTelemetryExpanded(true);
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
          if (shouldIncludeTelemetry) {
            setChunkTelemetryExpanded(prevTelemetryExpanded);
          }
          cleanup();
          window.removeEventListener("afterprint", printCleanup);
        };
        window.addEventListener("afterprint", printCleanup);
        setTimeout(printCleanup, 1500);
      }
    }

    window.addEventListener("afterprint", () => {
      document.body.classList.remove("print-include-telemetry");
      if (!allExcerptsExpanded) {
        document
          .querySelectorAll("details.evidence-accordion")
          .forEach((d) => d.removeAttribute("open"));
      }
    });

    // 15. Theme Toggle
    if (themeToggleBtn) {
      themeToggleBtn.addEventListener("click", toggleTheme);
    }
  }

  // Markdown Report Generator
  function copyMarkdownReport() {
    const report = currentMode === "consolidated" && consolidatedReportData ? consolidatedReportData : activeReportData;
    if (!report) {
      showToast("No report data available to copy.");
      return;
    }

    const ph = report.hiring_signals || {};
    const signals = ph.signals || [];
    const isConsolidated = currentMode === "consolidated";

    const isCandidateFiltered = activeContributorFilter && activeContributorFilter !== "all";
    let targetSignals = signals;
    if (isCandidateFiltered) {
      const cand = activeContributorFilter.toLowerCase();
      targetSignals = signals.filter((sig) => {
        const eff = getEffectiveContributorsForSignal(sig, report);
        return eff.some((c) => c.name && c.name.toLowerCase() === cand);
      });
    }

    const lines = [];
    lines.push(`# Portfolio & Hiring Signals Assessment: ${report.repository || "Repository"}`);
    lines.push(`**Evaluation Mode:** ${isConsolidated ? "Consolidated Multi-Report Synthesis" : "Individual Evaluation"}`);
    lines.push(`**Generated:** ${report.generated_at || new Date().toISOString()}`);
    if (isCandidateFiltered) {
      lines.push(`**Filtered Candidate:** ${activeContributorFilter}`);
    }
    lines.push("");

    if (isCandidateFiltered) {
      lines.push(`## Candidate Footprint: ${activeContributorFilter}`);
      const ov = report.repository_overview || {};
      let contribMeta = null;
      if (ov && Array.isArray(ov.contributors)) {
        contribMeta = ov.contributors.find((c) => c.name && c.name.toLowerCase() === activeContributorFilter.toLowerCase());
      }
      if (contribMeta) {
        if (contribMeta.email) lines.push(`- **Candidate Email:** ${contribMeta.email}`);
        if (contribMeta.commit_percentage !== undefined) lines.push(`- **Commit Share:** ${contribMeta.commit_percentage}% (${contribMeta.commits_count} commits)`);
        if (contribMeta.files_touched_count !== undefined) lines.push(`- **Files Authored:** ${contribMeta.files_touched_count} files`);
        if (contribMeta.first_commit_date || contribMeta.latest_commit_date) {
          lines.push(`- **Active Range:** ${contribMeta.first_commit_date || ""} to ${contribMeta.latest_commit_date || ""}`);
        }
      }
      const demCount = countStatus(targetSignals, "demonstrated");
      const potCount = countStatus(targetSignals, "potential");
      const gapCount = countStatus(targetSignals, "gap");
      const unkCount = countStatus(targetSignals, "unknown");
      lines.push(`- **Attributed Signal Breakdown:** ${demCount} Demonstrated · ${potCount} Potential · ${gapCount} Gaps · ${unkCount} Unverified`);
      const demDims = Array.from(
        new Set(
          targetSignals
            .filter((s) => (s.status || "").toLowerCase() === "demonstrated")
            .map((s) => s.signal_dimension || "Engineering Craft")
        )
      );
      if (demDims.length > 0) {
        lines.push(`- **Demonstrated Dimensions:** ${demDims.join(", ")}`);
      }
      lines.push("");
    }

    lines.push("## Summary Scorecard");
    lines.push(`- **✓ Demonstrated Strengths:** ${ph.demonstrated_count || countStatus(signals, "demonstrated")}`);
    lines.push(`- **◈ Potential Signals:** ${ph.potential_count || countStatus(signals, "potential")}`);
    lines.push(`- **! Actionable Polish Gaps:** ${ph.gap_count || countStatus(signals, "gap")}`);
    lines.push(`- **? Unverified Dimensions:** ${ph.unknown_count || countStatus(signals, "unknown")}`);
    lines.push("");

    // Tech Stack & Verification Footprint
    lines.push("## Tech Stack & Verification Footprint");
    const ov = report.repository_overview || {};
    let langs = ov.languages && ov.languages.length > 0 ? ov.languages : inferLanguagesFromSignals(report);
    if (langs.length === 0) langs = ["Polyglot / Generic"];
    lines.push(`- **Languages:** ${langs.join(", ")}`);
    const fws = ov.frameworks && ov.frameworks.length > 0 ? ov.frameworks : ["Standard Library / Native"];
    lines.push(`- **Frameworks & Libraries:** ${fws.join(", ")}`);
    const pkgs = ov.package_managers && ov.package_managers.length > 0 ? ov.package_managers.join(", ") : "None detected";
    const lockfiles = [...new Set((ov.lockfiles || []).map((l) => String(l).split("/").pop().trim()).filter(Boolean))];
    const lockDesc = (ov.has_lockfile || lockfiles.length > 0)
      ? `✓ Verified (${lockfiles.length > 0 ? lockfiles.join(", ") : "present"})`
      : "! No Lockfile";
    lines.push(`- **Supply Chain:** ${pkgs} · ${lockDesc}`);
    const branch = ov.git_branch || "main";
    const commit = ov.git_commit ? ov.git_commit.substring(0, 7) : "";
    const gitInfo = commit ? `Git: ${branch} @ ${commit}` : `Git: ${branch}`;
    const testFiles = `${ov.test_files_count || 0} Test Files`;
    const ciFiles = `${ov.ci_files_count || 0} CI Workflows`;
    const infraFiles = `${ov.infrastructure_files_count || 0} Infra Files`;
    lines.push(`- **Verification:** ${[testFiles, ciFiles, infraFiles, gitInfo].join(" · ")}`);
    lines.push("");

    lines.push("## Stakeholder Perspective Lenses");
    lines.push(`### 🎯 Executive Hiring Brief`);
    lines.push(
      ph.executive_summary ||
      ph.executive_brief ||
      report.executive_summary ||
      report.summary ||
      "Not available."
    );
    lines.push("");
    lines.push(`### 🤝 Recruiter & Hiring Manager Lens`);
    lines.push(
      ph.nontechnical_perspective || ph.recruiter_lens || "Not available."
    );
    lines.push("");
    lines.push(`### ⚙️ Senior Engineer & Architect Lens`);
    lines.push(
      ph.technical_perspective || ph.engineer_lens || "Not available."
    );
    lines.push("");

    lines.push("## Identified Signals");
    targetSignals.forEach((sig, idx) => {
      const st = (sig.status || "demonstrated").toUpperCase();
      const cleanTitle = sig.title.replace(/^\[.*?\]\s*/i, "").trim();
      lines.push(`### ${idx + 1}. [${st}] ${cleanTitle} (${sig.signal_dimension || "Engineering Craft"})`);
      lines.push(`- **Confidence:** ${Math.round((sig.confidence || 1.0) * 100)}%`);
      if (isConsolidated && sig.occurrence_count) {
        lines.push(`- **Verification:** Observed in ${sig.occurrence_count} / ${sig.total_reports_count} reports`);
      }
      const eff = getEffectiveContributorsForSignal(sig, report);
      if (eff.length > 0) {
        const c0 = eff[0];
        const pct = c0.ownership_percentage !== undefined ? ` (${c0.ownership_percentage}%)` : "";
        const sha = c0.latest_commit_sha ? ` [commit ${c0.latest_commit_sha}]` : "";
        lines.push(`- **Attributed Contributor:** ${c0.name}${pct}${sha}`);
      }
      lines.push(`- **What It Demonstrates:** ${sig.summary || cleanTitle}`);
      lines.push(`- **Hiring Relevance:** ${sig.hiring_relevance || "Provides observable engineering evidence."}`);
      lines.push(`- **Recommendation / Talking Point:** ${sig.recommendation || "Highlight in interview."}`);
      if (sig.evidence && sig.evidence.length > 0) {
        lines.push(`- **Evidence:** \`${sig.evidence.join("`, `")}\``);
      }
      lines.push("");
    });

    const markdownText = lines.join("\n");
    navigator.clipboard
      .writeText(markdownText)
      .then(() => {
        showToast("Copied Hiring Report (Markdown) to clipboard!");
        if (copyMarkdownBtn) {
          const span = copyMarkdownBtn.querySelector("span");
          const origText = span ? span.textContent : "Copy Markdown (MD)";
          if (span) span.textContent = "Copied Markdown (MD)!";
          copyMarkdownBtn.classList.add("btn-copied");
          setTimeout(() => {
            if (span) span.textContent = origText;
            copyMarkdownBtn.classList.remove("btn-copied");
          }, 1500);
        }
      })
      .catch((err) => {
        console.error("Clipboard copy failed:", err);
        showToast("Failed to copy to clipboard.");
      });
  }

  const copyMarkdownDossier = copyMarkdownReport;

  // Formatting Helpers
  function formatTimestamp(isoStr) {
    if (!isoStr) return "—";
    try {
      const d = new Date(isoStr);
      if (isNaN(d.getTime())) return isoStr;
      return d.toLocaleString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return isoStr;
    }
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
            ${doc.what_it_represents.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}
          </ul>
        </div>
      `;
    }

    if (doc.formula_or_logic) {
      const formulaItems = Array.isArray(doc.formula_or_logic)
        ? doc.formula_or_logic.map((item) => `<div>${escapeHtml(item)}</div>`).join("")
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
            ${doc.what_it_does.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}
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

  document.addEventListener("click", async (event) => {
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
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeDocModal();
    }
  });
})();
