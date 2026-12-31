(() => {
  "use strict";

  const state = {
    user: null,
    csrf: "",
    opportunities: [],
    offset: 0,
    limit: 12,
    query: "",
    profile: null,
    authMode: "register",
    currentPanel: "overview",
    applications: [],
    matches: [],
    postAuthPanel: "overview",
  };
  const $ = (selector, scope = document) => scope.querySelector(selector);
  const $$ = (selector, scope = document) => [...scope.querySelectorAll(selector)];
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
    if (!["GET", "HEAD"].includes((options.method || "GET").toUpperCase())) headers.set("X-CSRF-Token", state.csrf);
    const response = await fetch(path, { credentials: "same-origin", ...options, headers });
    if (response.status === 204) return null;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Something went wrong. Please try again.");
    return data;
  }

  async function refreshCsrf() {
    state.csrf = (await api("/api/csrf")).csrf_token;
  }

  function toast(message, kind = "success") {
    const node = document.createElement("div");
    node.className = `toast toast-${kind}`;
    node.textContent = message;
    $("#toast-region").append(node);
    window.setTimeout(() => node.remove(), 4200);
  }

  function setWorkspace(enabled, panel = "overview") {
    document.body.classList.toggle("workspace-open", enabled);
    $("#dashboard-screen").hidden = !enabled;
    if (!enabled) {
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    showPanel(panel);
    $("#dashboard-screen").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function showAuth(mode = "register", nextPanel = "overview") {
    if (state.user) {
      setWorkspace(true, nextPanel);
      return;
    }
    state.authMode = mode;
    state.postAuthPanel = nextPanel;
    $("#auth-error").textContent = "";
    $("#auth-modal").hidden = false;
    updateAuthModal();
    window.setTimeout(() => $('#auth-form input[name="email"]').focus(), 0);
  }

  function updateAuthModal() {
    const registering = state.authMode === "register";
    $("#auth-title").innerHTML = registering ? "Find your<br><em>next step.</em>" : "Welcome<br><em>back.</em>";
    $("#auth-description").textContent = registering
      ? "Create a profile to save opportunities and get honest, skill-based matches."
      : "Sign in to pick up where you left off.";
    $("#auth-submit").innerHTML = registering ? 'Create my account <span aria-hidden="true">↗</span>' : 'Log in <span aria-hidden="true">↗</span>';
    $$(".auth-tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.authMode === state.authMode));
    $('#auth-form input[name="password"]').autocomplete = registering ? "new-password" : "current-password";
  }

  function showPanel(panel) {
    const names = {
      overview: ["A good place to begin.", "OVERVIEW"],
      matches: ["Your next opportunity.", "YOUR MATCHES"],
      saved: ["Keep your momentum.", "SAVED & APPLIED"],
      roadmap: ["Small steps add up.", "LEARNING PLAN"],
      profile: ["Make your experience visible.", "YOUR PROFILE"],
      assistant: ["Ask the next good question.", "CAREER COACH"],
      admin: ["The opportunity desk.", "ADMIN"],
    };
    if (panel === "admin" && state.user?.role !== "admin") panel = "overview";
    state.currentPanel = panel;
    $$(".workspace-panel").forEach((element) => { element.hidden = element.dataset.workspacePanel !== panel; });
    $$(".side-link[data-panel]").forEach((element) => element.classList.toggle("active", element.dataset.panel === panel));
    $("#workspace-title").textContent = (names[panel] || names.overview)[0];
    $("#panel-kicker").textContent = (names[panel] || names.overview)[1];
    if (panel === "matches") loadMatches();
    if (panel === "saved") loadApplications();
    if (panel === "roadmap") loadRoadmap();
    if (panel === "profile") fillProfileForm();
    if (panel === "assistant") loadAssistantHistory();
    if (panel === "admin") loadAdminListings();
    if (panel === "overview") loadOverview();
  }

  function openPanel(panel) {
    if (!state.user) return showAuth();
    setWorkspace(true, panel);
  }

  function updateUser(user) {
    state.user = user;
    state.profile = user?.profile || null;
    $(".signed-nav").hidden = !user;
    $("#login-button").hidden = !!user;
    $("#signup-button").hidden = !!user;
    $("#admin-nav").hidden = user?.role !== "admin";
    if (user) {
      $("#sidebar-email").textContent = user.email;
      $("#sidebar-name").textContent = state.profile?.full_name || "Your profile";
      $("#profile-avatar").textContent = (state.profile?.full_name || user.email).slice(0, 1).toUpperCase();
      $("#welcome-title").innerHTML = `${state.profile?.full_name ? `Welcome,<br>${escapeHtml(state.profile.full_name.split(" ")[0])}.` : "Make room<br>for your"} <em>${state.profile?.full_name ? "you’re here." : "potential."}</em>`;
    }
  }

  function formatDate(dateString) {
    if (!dateString) return "Date not provided";
    const date = new Date(dateString);
    return Number.isNaN(date.getTime()) ? escapeHtml(dateString) : date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  }

  function opportunityCard(job, compact = false, trackerStatus = "") {
    const score = job.match?.score;
    const skills = (job.match?.matched_skills || []).slice(0, 3);
    const gaps = (job.match?.missing_skills || []).slice(0, 3);
    const status = trackerStatus ? `<span class="status-pill status-${escapeHtml(trackerStatus)}">${escapeHtml(trackerStatus)}</span>` : "";
    return `<article class="opportunity-card ${compact ? "compact-card" : ""}" data-id="${job.id}">
      <div class="job-top"><span class="job-type">${escapeHtml(job.opportunity_type || "Opportunity")}</span><span class="job-category">${escapeHtml(job.category || "Other")}</span>${status}</div>
      <div class="company-row"><span class="company-monogram">${escapeHtml((job.company || "?").slice(0, 1).toUpperCase())}</span><span>${escapeHtml(job.company)}</span><span class="verified-badge">✓ VERIFIED</span></div>
      <h3>${escapeHtml(job.title)}</h3><p class="job-description">${escapeHtml(job.description)}</p>
      <div class="job-facts"><span>⌖ ${escapeHtml(job.location || "India")} · ${escapeHtml(job.work_mode || "Remote")}</span><span>${job.paid ? `₹${Number(job.stipend_min || 0).toLocaleString("en-IN")}–${Number(job.stipend_max || 0).toLocaleString("en-IN")} / mo` : "Unpaid"}</span></div>
      ${score != null ? `<div class="match-row"><span class="match-ring">${score}<small>%</small></span><span><strong>Skill readiness</strong><small>${escapeHtml(job.match.explanation || "Based on your profile")}</small></span><span class="score-breakdown">Skills ${job.match.breakdown.skills} · Experience ${job.match.breakdown.experience}</span></div>
      <div class="skill-chips">${skills.map((skill) => `<span class="chip chip-match">✓ ${escapeHtml(skill)}</span>`).join("")}${gaps.map((skill) => `<span class="chip chip-gap">+ ${escapeHtml(skill)}</span>`).join("")}</div>
      <p class="eligibility-note">Eligibility: ${escapeHtml(job.match.eligibility)}${job.match.eligibility === "review" ? " · check the education requirements" : ""}</p>` : ""}
      <div class="job-footer"><span class="source-note">Source: <a href="${escapeHtml(job.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(job.source_name)}</a><small>Verified ${formatDate(job.verified_at)}</small></span><div class="job-actions">
        <button class="bookmark-button" data-action="save" aria-label="${trackerStatus === "saved" ? "Update saved listing" : "Save listing"}" title="Save opportunity">⌑</button>
        <a class="button button-small button-dark" href="${escapeHtml(job.application_url)}" target="_blank" rel="noopener noreferrer" data-action="apply" data-id="${job.id}">Apply ↗</a>
      </div></div>
    </article>`;
  }

  function renderOpportunities(items, target = "#opportunity-grid", compact = false) {
    const container = $(target);
    if (!items.length) {
      const matching = target === "#match-results";
      container.innerHTML = `<div class="empty-state"><span class="empty-asterisk">✳</span><h3>${matching ? "No strong matches yet." : "No verified opportunities yet."}</h3><p>${matching ? "No verified opportunity currently meets the 60% readiness threshold. Add evidence to your profile or check again when new listings are reviewed." : "We don’t invent listings. Check back when an administrator has reviewed and published a real source."}</p><button class="text-link" data-empty-action>${matching ? "Add more profile evidence ↗" : "Explore how matching works ↗"}</button></div>`;
      const action = $("[data-empty-action]", container);
      if (action) action.addEventListener("click", () => matching ? openPanel("profile") : document.querySelector("#how-it-works").scrollIntoView({ behavior: "smooth" }));
      return;
    }
    container.innerHTML = items.map((job) => opportunityCard(job, compact)).join("");
    $$(".opportunity-card", container).forEach((card) => {
      const saveButton = $('[data-action="save"]', card);
      saveButton?.addEventListener("click", async () => {
        if (!state.user) return showAuth();
        await saveOpportunity(Number(card.dataset.id), "saved");
      });
      $("#delete-account").addEventListener("click", async () => {
        if (!window.confirm("Permanently delete your account, resume text, profile, saved listings, and chat history? This cannot be undone.")) return;
        try {
          await api("/api/account", { method: "DELETE" });
          updateUser(null); state.profile = null;
          await refreshCsrf();
          setWorkspace(false);
          toast("Your account and stored data have been deleted.");
        } catch (error) { toast(error.message, "error"); }
      });
      $('[data-action="apply"]', card)?.addEventListener("click", async (event) => {
        if (!state.user) {
          event.preventDefault();
          showAuth();
          return;
        }
        try {
          await api("/api/applications", { method: "POST", body: JSON.stringify({ opportunity_id: Number(card.dataset.id), status: "applied" }) });
          toast("Application saved to your tracker.");
        } catch (error) {
          toast(error.message, "error");
        }
      });
    });
  }

  async function loadStats() {
    const stats = await api("/api/stats");
    $("#stat-opportunities").textContent = Number(stats.opportunities).toLocaleString("en-IN");
    $("#stat-companies").textContent = Number(stats.companies).toLocaleString("en-IN");
    $("#stat-domains").textContent = Number(stats.domains).toLocaleString("en-IN");
  }

  function queryParams() {
    const params = new URLSearchParams();
    if (state.query) params.set("q", state.query);
    if ($("#filter-category").value) params.set("category", $("#filter-category").value);
    if ($("#filter-mode").value) params.set("work_mode", $("#filter-mode").value);
    if ($("#filter-location").value.trim()) params.set("location", $("#filter-location").value.trim());
    if ($("#filter-type").value) params.set("opportunity_type", $("#filter-type").value);
    if ($("#filter-education").value) params.set("required_education", $("#filter-education").value);
    if ($("#filter-stipend").value) params.set("min_stipend", $("#filter-stipend").value);
    if ($("#filter-duration").value) params.set("max_duration_months", $("#filter-duration").value);
    if ($("#filter-experience").value) params.set("max_experience_months", $("#filter-experience").value);
    if ($("#filter-paid").checked) params.set("paid", "true");
    params.set("offset", String(state.offset));
    params.set("limit", String(state.limit));
    return params;
  }

  async function loadOpportunities(reset = true) {
    if (reset) {
      state.offset = 0;
      state.opportunities = [];
    }
    const grid = $("#opportunity-grid");
    if (!state.opportunities.length) grid.innerHTML = '<div class="loading-state"><span class="loader"></span><span>Finding opportunities…</span></div>';
    try {
      const result = await api(`/api/opportunities?${queryParams()}`);
      state.opportunities = reset ? result.items : [...state.opportunities, ...result.items];
      renderOpportunities(state.opportunities);
      $("#results-count").textContent = `${state.opportunities.length} verified ${state.opportunities.length === 1 ? "opportunity" : "opportunities"}`;
      $("#load-more").hidden = result.items.length < state.limit;
      state.offset = state.opportunities.length;
    } catch (error) {
      grid.innerHTML = `<div class="empty-state"><h3>Couldn’t load opportunities.</h3><p>${escapeHtml(error.message)}</p><button class="button button-outline" id="retry-opportunities">Try again</button></div>`;
      $("#retry-opportunities")?.addEventListener("click", () => loadOpportunities());
    }
  }

  async function saveOpportunity(id, status) {
    try {
      await api("/api/applications", { method: "POST", body: JSON.stringify({ opportunity_id: id, status }) });
      toast(status === "saved" ? "Saved to your list." : "Application status updated.");
      if (state.currentPanel === "saved") loadApplications();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function loadMatches() {
    const target = $("#match-results");
    target.innerHTML = '<div class="loading-state"><span class="loader"></span><span>Matching your profile…</span></div>';
    try {
      const result = await api("/api/matches");
      state.matches = result.items;
      $("#nav-match-count").textContent = result.items.length;
      $("#snapshot-score").textContent = result.items.length ? `${result.items[0].match.score}%` : "—";
      $("#snapshot-copy").textContent = result.items.length
        ? `${result.items[0].title} · ${result.items[0].company}`
        : (result.message || "No roles meet your current readiness threshold yet.");
      renderOpportunities(result.items, "#match-results");
      if (result.message && !result.items.length) $("#match-results .empty-state p").textContent = result.message;
    } catch (error) {
      target.innerHTML = `<div class="empty-state"><h3>Couldn’t calculate matches.</h3><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  async function loadOverview() {
    if (!state.user) return;
    try {
      const [opportunities, matches] = await Promise.all([
        api("/api/opportunities?limit=3"),
        api("/api/matches"),
      ]);
      state.matches = matches.items;
      $("#nav-match-count").textContent = matches.items.length;
      $("#snapshot-score").textContent = matches.items.length ? `${matches.items[0].match.score}%` : "—";
      $("#snapshot-copy").textContent = matches.items.length
        ? `${matches.items[0].title} · ${matches.items[0].company}`
        : (matches.message || "No roles meet your current readiness threshold yet.");
      const list = $("#overview-opportunities");
      if (!opportunities.items.length) {
        list.innerHTML = '<p class="soft-empty">Verified roles will appear here when available.</p>';
        return;
      }
      list.innerHTML = opportunities.items.map((job) => `<a class="overview-job" href="${escapeHtml(job.application_url)}" target="_blank" rel="noopener noreferrer"><span><strong>${escapeHtml(job.title)}</strong><small>${escapeHtml(job.company)} · ${escapeHtml(job.location)}</small></span><span aria-hidden="true">↗</span></a>`).join("");
    } catch (error) {
      $("#overview-opportunities").innerHTML = `<p class="soft-empty">${escapeHtml(error.message)}</p>`;
    }
  }

  async function loadApplications() {
    const target = $("#application-results");
    target.innerHTML = '<div class="loading-state"><span class="loader"></span><span>Loading your list…</span></div>';
    try {
      const result = await api("/api/applications");
      state.applications = result.items;
      if (!result.items.length) {
        target.innerHTML = '<div class="empty-state"><span class="empty-asterisk">⌑</span><h3>Your list starts with one.</h3><p>Save a role that catches your eye or track an application from the opportunity page.</p><button class="button button-outline" id="go-discover">Browse verified listings</button></div>';
        $("#go-discover").onclick = () => { setWorkspace(false); document.querySelector("#discover").scrollIntoView({ behavior: "smooth" }); };
        return;
      }
      target.innerHTML = result.items.map((item) => `${opportunityCard(item, false, item.application_status)}<div class="tracker-control" data-id="${item.id}"><label>Update status <select aria-label="Application status"><option ${item.application_status === "saved" ? "selected" : ""}>saved</option><option ${item.application_status === "applied" ? "selected" : ""}>applied</option><option ${item.application_status === "assessment" ? "selected" : ""}>assessment</option><option ${item.application_status === "interview" ? "selected" : ""}>interview</option><option ${item.application_status === "selected" ? "selected" : ""}>selected</option><option ${item.application_status === "rejected" ? "selected" : ""}>rejected</option></select></label></div>`).join("");
      $$(".tracker-control select", target).forEach((select) => select.addEventListener("change", (event) => saveOpportunity(Number(event.target.closest(".tracker-control").dataset.id), event.target.value)));
    } catch (error) {
      target.innerHTML = `<div class="empty-state"><h3>Couldn’t load your tracker.</h3><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  async function loadRoadmap() {
    const target = $("#roadmap-results");
    target.innerHTML = '<div class="loading-state"><span class="loader"></span><span>Making a practical plan…</span></div>';
    try {
      const plan = await api("/api/roadmap");
      if (plan.message) {
        target.innerHTML = `<div class="empty-state"><span class="empty-asterisk">↗</span><h3>A plan starts with your profile.</h3><p>${escapeHtml(plan.message)}</p><button class="button button-outline" data-open-panel="profile">Add your skills</button></div>`;
        return;
      }
      target.innerHTML = `<div class="roadmap-header"><span>30 DAYS · ABOUT ${plan.daily_hours} HOURS / DAY</span><h2>Learn a little.<br>Build something <em>real.</em></h2><p>Suggested from skill gaps in your strongest verified matches. Curated official documentation, not invented courses.</p></div>
      ${plan.weekly_plan.map((week) => `<article class="roadmap-week"><span class="week-number">WEEK ${String(week.week).padStart(2, "0")}</span><div><h3>${escapeHtml(week.focus)}</h3><ul>${week.tasks.map((task) => `<li>${escapeHtml(task)}</li>`).join("")}</ul><a href="${escapeHtml(week.resource)}" target="_blank" rel="noopener noreferrer">Open free resource ↗</a></div><span class="week-mark">0${week.week}</span></article>`).join("")}`;
    } catch (error) {
      target.innerHTML = `<div class="empty-state"><h3>Couldn’t build your roadmap.</h3><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  function fillProfileForm() {
    if (!state.profile) return;
    const form = $("#profile-form");
    form.elements.full_name.value = state.profile.full_name || "";
    form.elements.education.value = (state.profile.education || []).join("\n");
    form.elements.skills.value = (state.profile.skills || []).map((item) => `${item.name}${item.level && item.level !== "Beginner" ? ` · ${item.level}` : ""}`).join("\n");
    form.elements.projects.value = (state.profile.projects || []).join("\n");
    form.elements.experience_details.value = (state.profile.experience_details || []).join("\n");
    form.elements.certifications.value = (state.profile.certifications || []).join("\n");
    form.elements.interests.value = (state.profile.interests || []).join(", ");
    form.elements.locations.value = (state.profile.locations || []).join(", ");
    form.elements.experience_months.value = state.profile.experience_months || 0;
    $$('input[name="work_modes"]', form).forEach((item) => { item.checked = (state.profile.work_modes || []).includes(item.value); });
    const fields = [state.profile.full_name, ...(state.profile.education || []), ...(state.profile.skills || []), ...(state.profile.projects || [])].filter(Boolean);
    const completion = Math.min(100, Math.round(fields.length / 12 * 100));
    $("#completion-value").textContent = `${completion}%`;
    $("#completion-bar").style.width = `${completion}%`;
    $("#completion-copy").textContent = completion > 75 ? "You’re giving your matches a useful picture of your experience." : "A few details make recommendations more useful.";
    $("#sidebar-name").textContent = state.profile.full_name || "Your profile";
    $("#profile-avatar").textContent = (state.profile.full_name || state.user.email).slice(0, 1).toUpperCase();
  }

  async function refreshProfile() {
    const result = await api("/api/profile");
    state.profile = result;
    if (state.user) updateUser({ ...state.user, profile: result });
    fillProfileForm();
  }

  async function loadAssistantHistory() {
    const target = $("#chat-history");
    try {
      const result = await api("/api/assistant/history");
      if (!result.items.length) {
        target.innerHTML = '<div class="chat-welcome"><span class="assistant-spark">✳</span><h3>Let’s make the next move clearer.</h3><p>Ask what to learn next, how your skills connect to a role, or how to make a project easier to understand.</p><div class="prompt-chips"><button>What skills should I focus on?</button><button>How can I improve my resume?</button><button>Help me find a realistic next step</button></div></div>';
        $$(".prompt-chips button", target).forEach((button) => button.addEventListener("click", () => { $("#assistant-message").value = button.textContent; $("#assistant-message").focus(); }));
      } else {
        target.innerHTML = result.items.map((item) => `<div class="chat-message ${item.role === "assistant" ? "coach-message" : "student-message"}"><span>${item.role === "assistant" ? "AI INTERNSHIP FINDER COACH" : "YOU"}</span><p>${escapeHtml(item.content).replace(/\n/g, "<br>")}</p></div>`).join("");
        target.scrollTop = target.scrollHeight;
      }
    } catch (error) {
      target.innerHTML = `<div class="empty-state"><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  async function loadAdminListings() {
    const target = $("#admin-listings");
    target.innerHTML = '<div class="loading-state"><span class="loader"></span><span>Loading listing desk…</span></div>';
    try {
      const [result, users, metrics] = await Promise.all([
        api("/api/admin/opportunities"),
        api("/api/admin/users"),
        api("/api/admin/metrics"),
      ]);
      $("#admin-metrics").innerHTML = Object.entries({
        "Active students": metrics.active_students,
        "Applications tracked": metrics.applications_tracked,
        "Assistant messages": metrics.assistant_messages,
        "Pending review": metrics.pending_listings,
        "Published listings": metrics.published_listings,
      }).map(([label, value]) => `<article><span>${escapeHtml(label)}</span><strong>${Number(value).toLocaleString("en-IN")}</strong></article>`).join("");
      $("#admin-users").innerHTML = users.items.length ? users.items.map((account) => `<article class="admin-row"><div><span class="admin-status ${account.active ? "published" : "pending"}">${account.active ? "active" : "suspended"} · ${escapeHtml(account.role)}</span><h3>${escapeHtml(account.email)}</h3><p>Joined ${formatDate(account.created_at)}</p></div>${account.id !== state.user.id ? `<button class="button button-small button-outline" data-user-id="${account.id}" data-active="${account.active}">${account.active ? "Suspend access" : "Restore access"}</button>` : '<span class="mono-caption">CURRENT ADMIN</span>'}</article>`).join("") : '<p class="soft-empty">No accounts have registered yet.</p>';
      $$("[data-user-id]", $("#admin-users")).forEach((button) => button.addEventListener("click", async () => {
        const active = button.dataset.active !== "true";
        try { await api(`/api/admin/users/${button.dataset.userId}`, { method: "PATCH", body: JSON.stringify({ active }) }); toast(active ? "Account access restored." : "Account suspended."); loadAdminListings(); }
        catch (error) { toast(error.message, "error"); }
      }));
      if (!result.items.length) {
        target.innerHTML = '<div class="empty-state"><span class="empty-asterisk">⌖</span><h3>No listings in the desk.</h3><p>Add an opportunity from a source you can verify. Nothing is prefilled or invented.</p></div>';
        return;
      }
      target.innerHTML = result.items.map((item) => `<article class="admin-row" data-id="${item.id}"><div><span class="admin-status ${item.status}">${escapeHtml(item.status)}${item.verified ? " · verified" : ""}</span><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.company)} · <a href="${escapeHtml(item.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.source_name)}</a> · added ${formatDate(item.created_at)}</p></div><div class="admin-row-actions"><button class="button button-small button-outline" data-admin-edit>Edit</button>${item.status === "published" && item.verified ? '<button class="button button-small button-outline" data-admin-verify>Unpublish</button>' : '<button class="button button-small button-dark" data-admin-verify>Verify &amp; publish</button>'}<button class="delete-button" data-admin-delete aria-label="Delete listing">×</button></div></article>`).join("");
      $$(".admin-row", target).forEach((row) => {
        const item = result.items.find((entry) => entry.id === Number(row.dataset.id));
        $("[data-admin-verify]", row).addEventListener("click", async () => {
          try {
            const publish = !(item.verified && item.status === "published");
            await api(`/api/admin/opportunities/${item.id}`, { method: "PATCH", body: JSON.stringify({ verified: publish, status: publish ? "published" : "pending" }) });
            toast(publish ? "Listing verified and published." : "Listing unpublished.");
            loadAdminListings(); loadStats(); loadOpportunities();
          } catch (error) { toast(error.message, "error"); }
        });
        $("[data-admin-edit]", row).addEventListener("click", () => editOpportunity(item));
        $("[data-admin-delete]", row).addEventListener("click", async () => {
          if (!window.confirm(`Delete “${item.title}” from the listing desk?`)) return;
          try { await api(`/api/admin/opportunities/${item.id}`, { method: "DELETE" }); toast("Listing deleted."); loadAdminListings(); loadStats(); loadOpportunities(); }
          catch (error) { toast(error.message, "error"); }
        });
      });
    } catch (error) {
      target.innerHTML = `<div class="empty-state"><h3>Couldn’t load the listing desk.</h3><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  function editOpportunity(item) {
    const form = $("#opportunity-form");
    form.dataset.editId = item.id;
    $("#opportunity-dialog-title").textContent = "Edit opportunity";
    form.elements.title.value = item.title;
    form.elements.company.value = item.company;
    form.elements.category.value = item.category;
    form.elements.description.value = item.description;
    form.elements.required_skills.value = (item.required_skills || []).join(", ");
    form.elements.location.value = item.location;
    form.elements.work_mode.value = item.work_mode;
    form.elements.opportunity_type.value = item.opportunity_type;
    form.elements.required_education.value = item.required_education || "";
    form.elements.state.value = item.state || "";
    form.elements.experience_months.value = item.experience_months || 0;
    form.elements.duration_months.value = item.duration_months || 0;
    form.elements.stipend_min.value = item.stipend_min || 0;
    form.elements.stipend_max.value = item.stipend_max || 0;
    form.elements.paid.checked = !!item.paid;
    form.elements.application_url.value = item.application_url;
    form.elements.source_name.value = item.source_name;
    form.elements.source_url.value = item.source_url;
    form.elements.deadline.value = item.deadline || "";
    form.querySelector('[type="submit"]').innerHTML = 'Save changes <span aria-hidden="true">↗</span>';
    $("#opportunity-modal").hidden = false;
  }

  function splitLines(value) { return value.split(/\n|,/).map((part) => part.trim()).filter(Boolean); }

  $$(".search-form").forEach((form) => form.addEventListener("submit", (event) => {
    event.preventDefault();
    state.query = new FormData(form).get("q").trim();
    $("#hero-query").value = state.query;
    $("#discovery-query").value = state.query;
    loadOpportunities();
    document.querySelector("#discover").scrollIntoView({ behavior: "smooth" });
  }));
  $("#filter-category").addEventListener("change", () => loadOpportunities());
  $("#filter-mode").addEventListener("change", () => loadOpportunities());
  $("#filter-location").addEventListener("change", () => loadOpportunities());
  $("#filter-type").addEventListener("change", () => loadOpportunities());
  $("#filter-education").addEventListener("change", () => loadOpportunities());
  $("#filter-stipend").addEventListener("change", () => loadOpportunities());
  $("#filter-duration").addEventListener("change", () => loadOpportunities());
  $("#filter-experience").addEventListener("change", () => loadOpportunities());
  $("#filter-paid").addEventListener("change", () => loadOpportunities());
  $("#clear-filters").addEventListener("click", () => {
    state.query = ""; $("#hero-query").value = ""; $("#discovery-query").value = "";
    $("#filter-category").value = ""; $("#filter-mode").value = ""; $("#filter-location").value = ""; $("#filter-paid").checked = false;
    $("#filter-type").value = ""; $("#filter-education").value = ""; $("#filter-stipend").value = ""; $("#filter-duration").value = ""; $("#filter-experience").value = "";
    loadOpportunities();
  });
  $("#load-more").addEventListener("click", () => loadOpportunities(false));

  $("#login-button").addEventListener("click", () => showAuth("login"));
  $("#signup-button").addEventListener("click", () => showAuth("register"));
  $("#cta-start").addEventListener("click", () => showAuth("register"));
  $("#cta-upload").addEventListener("click", () => showAuth("register", "profile"));
  $("#signal-start").addEventListener("click", () => state.user ? openPanel("profile") : showAuth("register"));
  $("#workspace-upload").addEventListener("click", () => openPanel("profile"));
  $$(".side-link[data-panel]").forEach((button) => button.addEventListener("click", () => showPanel(button.dataset.panel)));
  $$("[data-open-panel]").forEach((button) => button.addEventListener("click", () => openPanel(button.dataset.openPanel)));
  $$(".auth-tab").forEach((button) => button.addEventListener("click", () => { state.authMode = button.dataset.authMode; updateAuthModal(); }));
  $$("[data-close-modal]").forEach((button) => button.addEventListener("click", () => { button.closest(".modal-backdrop").hidden = true; }));
  $$(".modal-backdrop").forEach((modal) => modal.addEventListener("click", (event) => { if (event.target === modal) modal.hidden = true; }));
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") $$(".modal-backdrop:not([hidden])").forEach((modal) => { modal.hidden = true; }); });

  $("#auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    $("#auth-error").textContent = "";
    const formData = new FormData(form);
    try {
      const result = await api(`/api/auth/${state.authMode}`, {
        method: "POST",
        body: JSON.stringify({ email: formData.get("email"), password: formData.get("password") }),
      });
      await refreshCsrf();
      const me = await api("/api/me");
      updateUser(me);
      $("#auth-modal").hidden = true;
      form.reset();
      toast(state.authMode === "register" ? "Your profile is ready. Add a few skills to get started." : "Welcome back.");
      setWorkspace(true, state.postAuthPanel);
      await Promise.all([loadApplications(), loadStats()]);
    } catch (error) {
      $("#auth-error").textContent = error.message;
    }
  });

  $("#logout-button").addEventListener("click", async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
      updateUser(null);
      state.profile = null; state.matches = []; state.applications = [];
      await refreshCsrf();
      setWorkspace(false);
      toast("You’re signed out.");
    } catch (error) { toast(error.message, "error"); }
  });

  $("#profile-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const lines = (value) => value.split("\n").map((line) => line.trim()).filter(Boolean);
    const skills = lines(form.elements.skills.value).map((line) => {
      const [name, level = "Beginner"] = line.split(/[·|]/).map((value) => value.trim());
      return { name, level: ["Beginner", "Intermediate", "Advanced"].includes(level) ? level : "Beginner" };
    });
    const modes = $$('input[name="work_modes"]:checked', form).map((input) => input.value);
    const payload = {
      full_name: form.elements.full_name.value.trim(),
      education: lines(form.elements.education.value),
      skills,
      projects: lines(form.elements.projects.value),
      experience_details: lines(form.elements.experience_details.value),
      certifications: lines(form.elements.certifications.value),
      interests: splitLines(form.elements.interests.value),
      locations: splitLines(form.elements.locations.value),
      experience_months: Number(form.elements.experience_months.value || 0),
      work_modes: modes,
    };
    try {
      state.profile = await api("/api/profile", { method: "PUT", body: JSON.stringify(payload) });
      updateUser({ ...state.user, profile: state.profile });
      fillProfileForm();
      toast("Profile saved. Your match scores are ready to refresh.");
      loadMatches();
      loadOverview();
    } catch (error) { toast(error.message, "error"); }
  });

  async function uploadResume(file) {
    if (!state.user) return showAuth();
    const results = $("#resume-analysis");
    results.textContent = "Reading your resume…";
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await api("/api/resume", { method: "POST", body: form });
      results.innerHTML = `<h4>Resume review · ${result.confidence}% heuristic extraction confidence</h4><p>Skills we found: ${result.skills.map((item) => escapeHtml(item.name)).join(", ") || "No known skills detected"}.</p>${result.education.length ? `<p>Education evidence: ${result.education.map(escapeHtml).join(" · ")}</p>` : ""}${result.experience.length ? `<p>Experience notes: ${result.experience.map(escapeHtml).join(" · ")}</p>` : ""}${result.certifications.length ? `<p>Certification notes: ${result.certifications.map(escapeHtml).join(" · ")}</p>` : ""}<ul>${result.suggestions.map((suggestion) => `<li>${escapeHtml(suggestion)}</li>`).join("")}</ul>`;
      await refreshProfile();
      toast("Resume analyzed. Review the extracted information in your profile.");
    } catch (error) {
      results.textContent = error.message;
      toast(error.message, "error");
    }
  }
  $("#resume-input").addEventListener("change", (event) => { const [file] = event.target.files; if (file) uploadResume(file); event.target.value = ""; });
  const drop = $("#resume-drop");
  ["dragenter", "dragover"].forEach((name) => drop.addEventListener(name, (event) => { event.preventDefault(); drop.classList.add("dragging"); }));
  ["dragleave", "drop"].forEach((name) => drop.addEventListener(name, (event) => { event.preventDefault(); drop.classList.remove("dragging"); }));
  drop.addEventListener("drop", (event) => { const [file] = event.dataTransfer.files; if (file) uploadResume(file); });

  $("#assistant-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("#assistant-message");
    const message = input.value.trim();
    if (!message) return;
    input.value = "";
    const history = $("#chat-history");
    const welcome = $(".chat-welcome", history);
    welcome?.remove();
    history.insertAdjacentHTML("beforeend", `<div class="chat-message student-message"><span>YOU</span><p>${escapeHtml(message)}</p></div><div class="chat-message coach-message pending-message"><span>AI INTERNSHIP FINDER COACH</span><p><span class="loader"></span>Thinking…</p></div>`);
    history.scrollTop = history.scrollHeight;
    try {
      const result = await api("/api/assistant", { method: "POST", body: JSON.stringify({ message, consent_external_ai: $("#external-ai-consent").checked }) });
      $(".pending-message", history)?.remove();
      history.insertAdjacentHTML("beforeend", `<div class="chat-message coach-message"><span>AI INTERNSHIP FINDER COACH · ${result.mode === "llm" ? "AI" : "GUIDED"}</span><p>${escapeHtml(result.content).replace(/\n/g, "<br>")}</p></div>`);
      $("#assistant-mode").textContent = result.mode === "llm" ? "AI COACH" : "GUIDED MODE";
    } catch (error) {
      $(".pending-message", history)?.remove();
      history.insertAdjacentHTML("beforeend", `<div class="chat-message coach-message"><span>AI INTERNSHIP FINDER COACH</span><p>${escapeHtml(error.message)}</p></div>`);
    }
    history.scrollTop = history.scrollHeight;
  });

  $("#admin-add").addEventListener("click", () => {
    const form = $("#opportunity-form");
    form.reset(); delete form.dataset.editId;
    $("#opportunity-dialog-title").textContent = "Add an opportunity";
    form.querySelector('[type="submit"]').innerHTML = 'Save as pending <span aria-hidden="true">↗</span>';
    $("#listing-error").textContent = "";
    $("#opportunity-modal").hidden = false;
  });
  $("#opportunity-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const payload = Object.fromEntries(data.entries());
    payload.required_skills = payload.required_skills.split(",").map((skill) => skill.trim()).filter(Boolean);
    payload.status = "pending"; payload.verified = false; payload.paid = form.elements.paid.checked;
    for (const field of ["experience_months", "duration_months", "stipend_min", "stipend_max"]) payload[field] = Number(payload[field] || 0);
    delete payload.required_skills_text;
    const id = form.dataset.editId;
    const url = id ? `/api/admin/opportunities/${id}` : "/api/admin/opportunities";
    const method = id ? "PATCH" : "POST";
    try {
      await api(url, { method, body: JSON.stringify(payload) });
      $("#opportunity-modal").hidden = true; form.reset(); delete form.dataset.editId;
      toast(id ? "Opportunity updated." : "Listing saved as pending review.");
      loadAdminListings(); loadStats(); loadOpportunities();
    } catch (error) { $("#listing-error").textContent = error.message; }
  });
  $("#csv-input").addEventListener("change", async (event) => {
    const [file] = event.target.files; event.target.value = "";
    if (!file) return;
    const body = new FormData(); body.append("file", file);
    try {
      const result = await api("/api/admin/import", { method: "POST", body });
      toast(`Imported ${result.imported} listing${result.imported === 1 ? "" : "s"}; ${result.errors.length} row(s) need attention.`);
      if (result.errors.length) console.warn("CSV import row errors", result.errors);
      loadAdminListings();
    } catch (error) { toast(error.message, "error"); }
  });

  $("#theme-toggle").addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("ai-internship-finder-theme", dark ? "dark" : "light");
    $("#theme-toggle").setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  });
  const savedTheme = localStorage.getItem("ai-internship-finder-theme");
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  $("#menu-toggle").addEventListener("click", (event) => {
    const expanded = event.currentTarget.getAttribute("aria-expanded") === "true";
    event.currentTarget.setAttribute("aria-expanded", String(!expanded));
    $(".primary-nav").classList.toggle("nav-open", !expanded);
  });
  $$(".primary-nav a, .brand").forEach((link) => link.addEventListener("click", (event) => {
    const destination = link.dataset.nav;
    if (destination === "dashboard") {
      event.preventDefault();
      openPanel("overview");
    } else if (destination === "home") {
      if (state.user) { event.preventDefault(); setWorkspace(false); }
    } else if (state.user && destination === "discover") {
      event.preventDefault(); setWorkspace(false); document.querySelector("#discover").scrollIntoView({ behavior: "smooth" });
    }
    $(".primary-nav").classList.remove("nav-open");
    $("#menu-toggle").setAttribute("aria-expanded", "false");
  }));
  $("#year").textContent = new Date().getFullYear();

  async function boot() {
    try {
      await refreshCsrf();
      await loadStats();
      await loadOpportunities();
      try {
        const me = await api("/api/me");
        if (!me.authenticated) return;
        updateUser(me);
        if (me.profile) await refreshProfile();
        await loadApplications();
        setWorkspace(true, me.role === "admin" ? "admin" : "overview");
      } catch (error) {
        if (!error.message.includes("Sign in") && !error.message.includes("session")) console.warn(error);
      }
    } catch (error) {
      $("#opportunity-grid").innerHTML = `<div class="empty-state"><h3>AI Internship Finder is taking a moment.</h3><p>${escapeHtml(error.message)}</p><button class="button button-outline" id="reload-app">Reload</button></div>`;
      $("#reload-app").addEventListener("click", () => location.reload());
    }
  }
  boot();
})();
