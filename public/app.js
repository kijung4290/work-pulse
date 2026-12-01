(() => {
  const state = {
    view: "overview",
    scope: "daily",
    date: "",
    categories: [],
    smtpPresets: {},
    settings: null,
    report: null,
    selectedHour: null,
    paused: false,
    updatePollTimer: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  let toastTimer = null;
  function showToast(msg, isError = false) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.toggle("error", isError);
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || data.message || `요청 실패 (${res.status})`);
    }
    return data;
  }

  function switchView(viewName) {
    state.view = viewName;
    $$(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    $$(".view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    if (viewName === "mail") {
      loadEmailPreview();
      loadMailLogs();
    } else if (viewName === "settings") {
      loadRules();
    }
  }

  // --- Status & Live Ticker ---
  async function refreshStatus() {
    try {
      const data = await api("/api/status");
      state.categories = data.categories || [];
      state.smtpPresets = data.smtp_presets || {};
      state.paused = Boolean(data.paused);

      if (!state.date) {
        state.date = data.today;
        $("#datePicker").value = data.today;
      }

      renderLive(data.live, data.paused);
      renderSchedulerStatus(data.scheduler);
      renderUpdater(data.updater, data.data_dir);
      populateCategorySelects();
    } catch (err) {
      console.error(err);
    }
  }

  function renderLive(live, paused) {
    const dot = $("#railPulseDot");
    const stateLbl = $("#railStateLabel");
    const appEl = $("#railLiveApp");
    const btnToggle = $("#btnToggleTracking");
    const tag = $("#tickerTag");
    const ticker = $("#tickerText");

    dot.classList.remove("paused", "idle");
    tag.classList.remove("paused");

    if (paused || live?.status === "paused") {
      dot.classList.add("paused");
      tag.classList.add("paused");
      stateLbl.textContent = "기록 일시정지됨";
      appEl.textContent = "재개하면 자동으로 업무를 기록합니다";
      btnToggle.textContent = "기록 재개하기";
      tag.textContent = "PAUSED";
      ticker.textContent = "현재 백그라운드 업무 기록이 일시정지되어 있습니다.";
      return;
    }

    btnToggle.textContent = "기록 일시정지";
    if (live?.status === "idle") {
      dot.classList.add("idle");
      stateLbl.textContent = "자리 비움 감지";
      appEl.textContent = live.work_item || "키보드/마우스 입력 없음";
      tag.textContent = "IDLE";
      ticker.textContent = `자리 비움 상태 (${live.idle_sec || 0}초 입력 없음)`;
    } else if (live?.status === "excluded") {
      stateLbl.textContent = "민감 창 보호 중";
      appEl.textContent = "기록 제외 규칙 적용됨";
      tag.textContent = "SAFE";
      ticker.textContent = "개인정보 보호 필터가 적용된 창이어서 기록하지 않고 있습니다.";
    } else if (live?.app_display) {
      stateLbl.textContent = "업무 기록 중";
      appEl.textContent = `${live.app_display} · ${live.category}`;
      tag.textContent = "LIVE";
      ticker.textContent = `지금 작업 중: [${live.category}] ${live.app_display} — ${live.work_item}`;
    } else {
      stateLbl.textContent = "업무 기록 중";
      appEl.textContent = "활성 창 감지 중…";
      tag.textContent = "LIVE";
      ticker.textContent = "백그라운드에서 현재 사용 중인 프로그램을 감지하고 있습니다…";
    }
  }

  function renderSchedulerStatus(sched) {
    const rail = $("#railScheduleInfo");
    const bar = $("#nextRunInfo");
    if (!sched || !sched.enabled) {
      rail.textContent = "예약 메일: 꺼짐";
      bar.textContent = "다음 예약 발송: 비활성화됨 (예약 켜기를 활성화하고 저장해 주세요)";
      return;
    }
    const scopeKo = sched.scope === "weekly" ? "주간" : "일간";
    const nextTxt = sched.next_run || "예정 없음";
    rail.textContent = `예약 메일(${scopeKo}): ${nextTxt}`;
    bar.innerHTML = `다음 자동 발송 예정: <strong class="mono">${esc(nextTxt)}</strong> (${scopeKo} 보고서)` +
      (sched.last_error ? ` · <span style="color:#DC2626">최근 오류: ${esc(sched.last_error)}</span>` : "");
  }

  function renderUpdater(upd, dataDir) {
    if (!upd) return;
    $("#railVersionText").textContent = `v${upd.current_version}`;
    $("#updCurrentVer").textContent = `v${upd.current_version}`;
    if (dataDir) $("#updDataDir").textContent = dataDir;
    $("#updRepoLink").textContent = upd.repository;
    $("#updRepoLink").href = upd.repo_url;
    $("#updStatusText").textContent = upd.status_text || "";

    const hasUpdate = Boolean(upd.update_available);
    $("#railUpdateBadge").classList.toggle("hidden", !hasUpdate);
    $("#updateBanner").classList.toggle("hidden", !hasUpdate);
    $("#btnInstallUpdate").classList.toggle("hidden", !(hasUpdate && upd.can_auto_install));

    if (hasUpdate) {
      $("#updateBannerTitle").textContent = `새 버전 v${upd.latest_version} 출시`;
      $("#updateBannerSub").textContent = upd.can_auto_install
        ? "GitHub 릴리스에서 설치 파일을 내려받아 자동으로 업데이트합니다."
        : "GitHub 릴리스 페이지에서 새 버전을 확인할 수 있습니다.";
      $("#linkBannerRelease").href = upd.release_url || upd.repo_url;
      $("#btnBannerInstall").classList.toggle("hidden", !upd.can_auto_install);
    }

    const track = $("#updProgressTrack");
    const fill = $("#updProgressFill");
    if (upd.downloading) {
      track.classList.remove("hidden");
      fill.style.width = `${upd.progress || 0}%`;
    } else {
      track.classList.add("hidden");
    }
  }

  function populateCategorySelects() {
    const selects = ["#timelineCatFilter", "#ruleCategory", "#modalRuleCategory"];
    selects.forEach((sel) => {
      const el = $(sel);
      if (!el || el.dataset.populated === "1") return;
      const keepFirst = sel === "#timelineCatFilter";
      if (!keepFirst) el.innerHTML = "";
      state.categories.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = c.id;
        el.appendChild(opt);
      });
      el.dataset.populated = "1";
    });
  }

  // --- Report Data & Overview Rendering ---
  async function loadReport() {
    if (!state.date) return;
    try {
      const data = await api(`/api/report?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`);
      state.report = data;
      renderOverview(data.analysis);
      renderTimeline(data.timeline);
      if (state.view === "mail") {
        loadEmailPreview();
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderOverview(a) {
    const scopeKo = state.scope === "weekly" ? "최근 7일 주간 업무 브리프" : "일간 업무 브리프";
    const dateRange = a.start_date === a.end_date ? a.start_date : `${a.start_date} ~ ${a.end_date}`;
    $("#briefPeriodEyebrow").textContent = `${scopeKo} · ${dateRange}`;
    $("#briefHeadline").textContent = a.summary_headline;

    $("#briefBullets").innerHTML = (a.summary_bullets || [])
      .map((b) => `<li>${esc(b)}</li>`)
      .join("");

    $("#kpiActive").textContent = a.total_active_text;
    $("#kpiWindow").textContent = a.first_active === "-" ? "-" : `${a.first_active} ~ ${a.last_active}`;
    $("#kpiFocus").textContent = `${a.focus_ratio}%`;
    $("#kpiIdle").textContent = a.total_idle_text;

    renderHourlyRibbon(a.hourly, a.categories);
    renderCategoryBars(a.categories);
    renderProgramBars(a.programs);
    renderTopWorkTable(a.top_work_items);
    renderFocusBlocks(a.focus_blocks);
  }

  function renderHourlyRibbon(hourly, categories) {
    const legend = $("#categoryLegend");
    legend.innerHTML = (categories || []).slice(0, 6).map((c) => `
      <span class="legend-chip">
        <span class="legend-swatch" style="background:${esc(c.color)}"></span>
        <span>${esc(c.category)}</span>
      </span>
    `).join("");

    const ribbon = $("#hourlyRibbon");
    ribbon.innerHTML = "";
    const maxSec = Math.max(1800, ...hourly.map((h) => h.active_sec || 0));

    let defaultSelected = state.selectedHour;
    if (defaultSelected === null) {
      const peak = [...hourly].sort((x, y) => y.active_sec - x.active_sec)[0];
      defaultSelected = peak && peak.active_sec > 0 ? peak.hour : new Date().getHours();
    }

    hourly.forEach((h) => {
      const col = document.createElement("div");
      col.className = "hour-col" + (h.hour === defaultSelected ? " selected" : "");
      col.dataset.hour = String(h.hour);

      const segsHtml = (h.segments || []).map((seg) => {
        const pct = Math.max(4, Math.min(100, (seg.seconds / maxSec) * 100));
        return `<div class="hour-seg" style="height:${pct}%;background:${esc(seg.color)}"></div>`;
      }).join("");

      col.innerHTML = `
        <div class="hour-bar-track">${segsHtml}</div>
        <span class="hour-lbl">${String(h.hour).padStart(2, "0")}</span>
      `;

      const inspect = () => {
        state.selectedHour = h.hour;
        $$(".hour-col").forEach((c) => c.classList.toggle("selected", Number(c.dataset.hour) === h.hour));
        updateRibbonInspector(h);
      };
      col.addEventListener("mouseenter", inspect);
      col.addEventListener("click", inspect);
      ribbon.appendChild(col);
    });

    const target = hourly.find((h) => h.hour === defaultSelected) || hourly[9];
    if (target) updateRibbonInspector(target);
  }

  function updateRibbonInspector(h) {
    $("#inspHour").textContent = `${String(h.hour).padStart(2, "0")}:00 ~ ${String((h.hour + 1) % 24).padStart(2, "0")}:00`;
    if (!h.active_sec) {
      $("#inspText").textContent = "이 시간대에는 기록된 PC 작업이 없습니다.";
      return;
    }
    const segDesc = (h.segments || [])
      .slice(0, 3)
      .map((s) => `${s.category}(${Math.max(1, Math.round(s.seconds / 60))}분)`)
      .join(" · ");
    const docTxt = h.top_item ? ` — 주요 작업: 「${h.top_item}」` : "";
    $("#inspText").textContent = `총 ${h.duration_text} 작업 · ${segDesc}${docTxt}`;
  }

  function renderCategoryBars(cats) {
    const wrap = $("#categoryList");
    if (!cats || !cats.length) {
      wrap.innerHTML = '<div class="empty-state">아직 집계된 업무 유형이 없습니다.</div>';
      return;
    }
    wrap.innerHTML = cats.map((c) => {
      const topTxt = (c.top_items || []).map((i) => i.title).join(", ");
      return `
        <div class="bar-row">
          <div class="bar-row-top">
            <span class="bar-name">
              <span class="legend-swatch" style="background:${esc(c.color)}"></span>
              ${esc(c.category)}
            </span>
            <span class="bar-val mono">${esc(c.duration_text)} <span>(${c.percent}%)</span></span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${Math.max(3, c.percent)}%;background:${esc(c.color)}"></div>
          </div>
          ${topTxt ? `<div class="bar-sub">주요: ${esc(topTxt)}</div>` : ""}
        </div>
      `;
    }).join("");
  }

  function renderProgramBars(progs) {
    const wrap = $("#programList");
    if (!progs || !progs.length) {
      wrap.innerHTML = '<div class="empty-state">아직 기록된 프로그램 사용 내역이 없습니다.</div>';
      return;
    }
    wrap.innerHTML = progs.slice(0, 8).map((p) => `
      <div class="bar-row">
        <div class="bar-row-top">
          <span class="bar-name">${esc(p.app_display)} <span class="cat-chip">${esc(p.category)}</span></span>
          <span class="bar-val mono">${esc(p.duration_text)} <span>(${p.percent}%)</span></span>
        </div>
        <div class="bar-track">
          <div class="bar-fill" style="width:${Math.max(3, p.percent)}%;background:${esc(p.color)}"></div>
        </div>
      </div>
    `).join("");
  }

  function renderTopWorkTable(items) {
    const body = $("#topWorkBody");
    if (!items || !items.length) {
      body.innerHTML = '<tr><td colspan="5" class="empty-state">기록된 주요 작업 문서가 아직 없습니다.</td></tr>';
      return;
    }
    body.innerHTML = items.map((w, idx) => `
      <tr>
        <td class="mono muted">${idx + 1}</td>
        <td class="work-title-cell" title="${esc(w.work_item)}">${esc(w.work_item)}</td>
        <td>${esc(w.app_display)}</td>
        <td><span class="cat-chip"><span class="cat-dot" style="background:${esc(w.color)}"></span>${esc(w.category)}</span></td>
        <td class="num mono"><strong>${esc(w.duration_text)}</strong></td>
      </tr>
    `).join("");
  }

  function renderFocusBlocks(blocks) {
    const wrap = $("#focusBlockList");
    if (!blocks || !blocks.length) {
      wrap.innerHTML = '<div class="empty-state">연속 집중 구간이 3분 이상 쌓이면 자동으로 표시됩니다.</div>';
      return;
    }
    wrap.innerHTML = blocks.map((b) => `
      <div class="focus-item" style="border-left-color:${esc(b.color)}">
        <div class="focus-item-head">
          <span class="mono">${esc(b.start_time)} ~ ${esc(b.end_time)}</span>
          <strong>${esc(b.duration_text)}</strong>
        </div>
        <div class="focus-item-title">${esc(b.main_item)}</div>
        <div class="card-sub">${esc(b.category)}</div>
      </div>
    `).join("");
  }

  // --- Timeline View ---
  function renderTimeline(timeline) {
    const body = $("#timelineBody");
    const q = ($("#timelineSearch").value || "").trim().toLowerCase();
    const catFilter = $("#timelineCatFilter").value;
    const showIdle = $("#chkShowIdle").checked;

    const filtered = (timeline || []).filter((s) => {
      if (!showIdle && s.is_idle) return false;
      if (catFilter && s.category !== catFilter) return false;
      if (q) {
        const hay = `${s.app_display} ${s.app_name} ${s.work_item} ${s.window_title} ${s.category}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (!filtered.length) {
      body.innerHTML = '<tr><td colspan="6" class="empty-state">조건에 맞는 활동 기록이 없습니다.</td></tr>';
      return;
    }

    body.innerHTML = filtered.slice(0, 250).map((s) => {
      const durText = s.duration_sec >= 60
        ? `${Math.floor(s.duration_sec / 60)}분 ${s.duration_sec % 60}초`
        : `${s.duration_sec}초`;
      const actionBtn = s.is_idle
        ? ""
        : `<button type="button" class="btn-secondary btn-sm btn-reclassify" data-app="${esc(s.app_name)}" data-title="${esc(s.work_item)}" data-cat="${esc(s.category)}">분류 변경</button>`;
      return `
        <tr>
          <td class="mono">${esc(s.start_time)} ~ ${esc(s.end_time)}</td>
          <td class="mono">${esc(durText)}</td>
          <td><strong>${esc(s.app_display)}</strong></td>
          <td><span class="cat-chip">${esc(s.category)}</span></td>
          <td class="work-title-cell" title="${esc(s.window_title || s.work_item)}">${esc(s.work_item)}</td>
          <td>${actionBtn}</td>
        </tr>
      `;
    }).join("");

    $$(".btn-reclassify").forEach((btn) => {
      btn.addEventListener("click", () => {
        openRuleModal(btn.dataset.app, btn.dataset.title, btn.dataset.cat);
      });
    });
  }

  // --- Rule Modal ---
  let modalContext = { app: "", title: "" };
  function openRuleModal(appName, workItem, currentCat) {
    modalContext = { app: appName, title: workItem };
    $("#ruleModalDesc").textContent = `「${workItem}」 (${appName}) 항목을 앞으로 원하는 업무 유형으로 자동 분류합니다.`;
    $("#modalRuleType").value = "title";
    $("#modalRulePattern").value = workItem;
    $("#modalRuleCategory").value = currentCat || state.categories[0]?.id || "문서·기안 작성";
    $("#ruleModal").classList.remove("hidden");
  }

  $("#modalRuleType").addEventListener("change", () => {
    $("#modalRulePattern").value = $("#modalRuleType").value === "app" ? modalContext.app : modalContext.title;
  });
  $("#btnModalCancel").addEventListener("click", () => $("#ruleModal").classList.add("hidden"));
  $("#btnModalSave").addEventListener("click", async () => {
    try {
      await api("/api/rules", {
        method: "POST",
        body: JSON.stringify({
          match_type: $("#modalRuleType").value,
          pattern: $("#modalRulePattern").value,
          category: $("#modalRuleCategory").value,
        }),
      });
      $("#ruleModal").classList.add("hidden");
      showToast("분류 규칙을 저장하고 기존 기록에 반영했습니다.");
      await loadReport();
      await loadRules();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // --- Settings Load & Save ---
  async function loadSettings() {
    const data = await api("/api/settings");
    const s = data.settings;
    state.settings = s;

    // Profile & Tracking
    $("#profName").value = s.profile?.user_name || "";
    $("#profDept").value = s.profile?.department || "";
    $("#profPc").value = s.profile?.pc_label || "";
    $("#trackIdleMin").value = Math.max(1, Math.round((s.tracking?.idle_threshold_sec || 180) / 60));
    $("#trackPollSec").value = s.tracking?.poll_interval_sec || 2;
    $("#chkAutoStart").checked = Boolean(s.tracking?.auto_start);
    $("#chkRecordTitles").checked = Boolean(s.tracking?.record_window_titles ?? true);

    // Privacy
    $("#chkMaskPii").checked = Boolean(s.privacy?.mask_pii_in_titles ?? true);
    $("#privApps").value = (s.privacy?.excluded_apps || []).join("\n");
    $("#privKeywords").value = (s.privacy?.excluded_keywords || []).join("\n");

    // Schedule
    const sc = s.schedule || {};
    $("#schedEnabled").checked = Boolean(sc.enabled);
    $("#schedTime").value = sc.send_time || "17:50";
    $("#schedScope").value = sc.scope || "daily";
    $("#schedSkipEmpty").checked = Boolean(sc.skip_if_no_activity ?? true);
    const daySet = new Set(sc.days || [0, 1, 2, 3, 4]);
    $$(".day-pill").forEach((btn) => {
      btn.classList.toggle("active", daySet.has(Number(btn.dataset.day)));
    });

    // Mail
    const m = s.mail || {};
    selectSmtpPreset(m.preset || "gmail", false);
    $("#mailHost").value = m.smtp_host || "";
    $("#mailPort").value = m.smtp_port || 587;
    $("#mailSecurity").value = m.security || "starttls";
    $("#mailUser").value = m.username || "";
    $("#mailPass").value = "";
    $("#pwSavedBadge").classList.toggle("hidden", !m.has_password);
    $("#mailTo").value = m.to_emails || "";
    $("#mailFromName").value = m.from_name || "워크펄스 업무 리포트";
    $("#mailIncludeDetails").checked = Boolean(m.include_window_details ?? true);
  }

  function selectSmtpPreset(presetKey, overwriteFields = true) {
    $$(".preset-btn").forEach((b) => b.classList.toggle("active", b.dataset.preset === presetKey));
    const p = state.smtpPresets[presetKey] || state.smtpPresets.gmail || {};
    $("#smtpGuideBox").textContent = p.guide || "SMTP 서버 정보를 입력해 주세요.";
    if (overwriteFields && presetKey !== "custom") {
      $("#mailHost").value = p.smtp_host || "";
      $("#mailPort").value = p.smtp_port || 587;
      $("#mailSecurity").value = p.security || "starttls";
    }
  }

  async function saveMailSettings() {
    const activePreset = $(".preset-btn.active")?.dataset.preset || "custom";
    const days = $$(".day-pill.active").map((b) => Number(b.dataset.day));
    const mailPatch = {
      preset: activePreset,
      smtp_host: $("#mailHost").value.trim(),
      smtp_port: Number($("#mailPort").value) || 587,
      security: $("#mailSecurity").value,
      username: $("#mailUser").value.trim(),
      from_email: $("#mailUser").value.trim(),
      from_name: $("#mailFromName").value.trim() || "워크펄스 업무 리포트",
      to_emails: $("#mailTo").value.trim(),
      include_window_details: $("#mailIncludeDetails").checked,
    };
    const rawPw = $("#mailPass").value;
    if (rawPw) mailPatch.password = rawPw;

    const schedPatch = {
      enabled: $("#schedEnabled").checked,
      send_time: $("#schedTime").value || "17:50",
      days,
      scope: $("#schedScope").value,
      skip_if_no_activity: $("#schedSkipEmpty").checked,
    };

    const res = await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ mail: mailPatch, schedule: schedPatch }),
    });
    $("#mailPass").value = "";
    $("#pwSavedBadge").classList.toggle("hidden", !res.settings?.mail?.has_password);
    renderSchedulerStatus(res.scheduler);
    showToast("메일 및 예약 설정을 저장했습니다.");
    loadEmailPreview();
  }

  async function loadEmailPreview() {
    try {
      const scope = $("#schedScope")?.value || state.scope;
      const data = await api(`/api/report/email-preview?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(scope)}`);
      $("#previewSubject").textContent = `제목: ${data.subject}`;
      $("#emailPreviewFrame").srcdoc = data.html_body;
    } catch (err) {
      $("#previewSubject").textContent = `미리보기 오류: ${err.message}`;
    }
  }

  async function loadMailLogs() {
    try {
      const data = await api("/api/mail/logs");
      const body = $("#mailLogsBody");
      const logs = data.logs || [];
      if (!logs.length) {
        body.innerHTML = '<tr><td colspan="4" class="empty-state">아직 메일 발송 이력이 없습니다.</td></tr>';
        return;
      }
      const statusLabel = { sent: "발송 완료", failed: "실패", skipped: "건너뜀" };
      const scopeLabel = { daily: "일간", weekly: "주간", test: "테스트" };
      body.innerHTML = logs.map((l) => `
        <tr>
          <td class="mono">${esc(l.sent_at)}</td>
          <td>${esc(scopeLabel[l.scope] || l.scope)}</td>
          <td>
            <div style="font-weight:600">${esc(l.subject)}</div>
            <div class="card-sub">${esc(l.recipients)}${l.error_message ? ` · ${esc(l.error_message)}` : ""}</div>
          </td>
          <td><span class="status-pill ${esc(l.status)}">${esc(statusLabel[l.status] || l.status)}</span></td>
        </tr>
      `).join("");
    } catch (err) {
      console.error(err);
    }
  }

  // --- Custom Rules ---
  async function loadRules() {
    try {
      const data = await api("/api/rules");
      const wrap = $("#rulesList");
      const rules = data.rules || [];
      if (!rules.length) {
        wrap.innerHTML = '<div class="empty-state">등록된 사용자 정의 규칙이 없습니다.</div>';
        return;
      }
      wrap.innerHTML = rules.map((r) => `
        <div class="rule-item">
          <div>
            <span class="cat-chip">${r.match_type === "app" ? "프로그램" : "창 키워드"}</span>
            <strong class="mono" style="margin:0 6px;">${esc(r.pattern)}</strong>
            <span>→ <strong>${esc(r.category)}</strong></span>
          </div>
          <button type="button" class="btn-danger-ghost btn-sm btn-del-rule" data-id="${r.id}">삭제</button>
        </div>
      `).join("");

      $$(".btn-del-rule").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await api(`/api/rules/${btn.dataset.id}`, { method: "DELETE" });
          showToast("규칙을 삭제했습니다.");
          loadRules();
        });
      });
    } catch (err) {
      console.error(err);
    }
  }

  function splitList(text) {
    return (text || "")
      .split(/[\n,]/)
      .map((s) => s.trim())
      .filter(Boolean);
  }

  // --- Event Wiring ---
  $$(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  $("#btnRailUpdate").addEventListener("click", () => switchView("settings"));

  $$(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.scope = btn.dataset.scope;
      $$(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.scope === state.scope));
      loadReport();
    });
  });

  $("#datePicker").addEventListener("change", (e) => {
    state.date = e.target.value;
    state.selectedHour = null;
    loadReport();
  });

  $("#btnExportCsv").addEventListener("click", () => {
    window.location.href = `/api/export/csv?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`;
  });

  $("#btnToggleTracking").addEventListener("click", async () => {
    try {
      const res = await api("/api/tracking/toggle", {
        method: "POST",
        body: JSON.stringify({ paused: !state.paused }),
      });
      state.paused = res.paused;
      renderLive(res.live, res.paused);
      showToast(res.paused ? "업무 기록을 일시정지했습니다." : "업무 기록을 재개했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  async function triggerSendNow(scope) {
    try {
      showToast("업무 보고서 메일을 발송하고 있습니다…");
      const res = await api("/api/mail/send-now", {
        method: "POST",
        body: JSON.stringify({ scope, date: state.date }),
      });
      showToast(`보고서 발송 완료 (${res.date_range})`);
      loadMailLogs();
    } catch (err) {
      showToast(err.message, true);
      loadMailLogs();
    }
  }

  $("#btnQuickSendMail").addEventListener("click", () => triggerSendNow(state.scope));
  $("#btnSendNowMail").addEventListener("click", async () => {
    await saveMailSettings();
    await triggerSendNow($("#schedScope").value);
  });

  $("#btnTestMail").addEventListener("click", async () => {
    try {
      await saveMailSettings();
      showToast("테스트 메일을 발송하는 중…");
      await api("/api/mail/test", { method: "POST" });
      showToast("테스트 메일이 발송되었습니다. 메일함을 확인해 주세요.");
      loadMailLogs();
    } catch (err) {
      showToast(err.message, true);
      loadMailLogs();
    }
  });

  $("#btnSaveMail").addEventListener("click", () => {
    saveMailSettings().catch((err) => showToast(err.message, true));
  });

  $$(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => selectSmtpPreset(btn.dataset.preset, true));
  });

  $$(".day-pill").forEach((btn) => {
    btn.addEventListener("click", () => btn.classList.toggle("active"));
  });

  $("#schedScope").addEventListener("change", () => loadEmailPreview());
  $("#btnRefreshPreview").addEventListener("click", () => loadEmailPreview());

  $("#timelineSearch").addEventListener("input", () => renderTimeline(state.report?.timeline || []));
  $("#timelineCatFilter").addEventListener("change", () => renderTimeline(state.report?.timeline || []));
  $("#chkShowIdle").addEventListener("change", () => renderTimeline(state.report?.timeline || []));

  $("#btnClearDate").addEventListener("click", async () => {
    if (!confirm(`${state.date} 날짜의 기록을 모두 삭제할까요? 되돌릴 수 없습니다.`)) return;
    await api(`/api/sessions/${encodeURIComponent(state.date)}`, { method: "DELETE" });
    showToast(`${state.date} 기록을 삭제했습니다.`);
    loadReport();
  });

  $("#btnSaveGeneral").addEventListener("click", async () => {
    try {
      const res = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          profile: {
            user_name: $("#profName").value.trim(),
            department: $("#profDept").value.trim(),
            pc_label: $("#profPc").value.trim() || "내 업무 PC",
          },
          tracking: {
            idle_threshold_sec: Math.max(60, (Number($("#trackIdleMin").value) || 3) * 60),
            poll_interval_sec: Math.max(1, Math.min(10, Number($("#trackPollSec").value) || 2)),
            auto_start: $("#chkAutoStart").checked,
            record_window_titles: $("#chkRecordTitles").checked,
          },
        }),
      });
      showToast(res.autostart_message || "일반 설정을 저장했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnSavePrivacy").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          privacy: {
            mask_pii_in_titles: $("#chkMaskPii").checked,
            excluded_apps: splitList($("#privApps").value),
            excluded_keywords: splitList($("#privKeywords").value),
          },
        }),
      });
      showToast("개인정보 보호 필터를 저장했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnAddRule").addEventListener("click", async () => {
    try {
      await api("/api/rules", {
        method: "POST",
        body: JSON.stringify({
          match_type: $("#ruleType").value,
          pattern: $("#rulePattern").value,
          category: $("#ruleCategory").value,
        }),
      });
      $("#rulePattern").value = "";
      showToast("분류 규칙을 추가하고 기존 기록에 반영했습니다.");
      loadRules();
      loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  async function checkUpdatesNow() {
    try {
      $("#updStatusText").textContent = "GitHub 릴리스 확인 중…";
      const data = await api("/api/updates/check", { method: "POST" });
      renderUpdater(data.updater);
      showToast(data.updater.status_text || "업데이트 확인을 마쳤습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function installUpdateNow() {
    try {
      const data = await api("/api/updates/install", { method: "POST" });
      renderUpdater(data.updater);
      showToast("설치 파일을 내려받는 중입니다. 완료되면 자동 재시작됩니다.");
      clearInterval(state.updatePollTimer);
      state.updatePollTimer = setInterval(async () => {
        try {
          const res = await api("/api/updates");
          renderUpdater(res.updater);
          if (!res.updater.downloading) clearInterval(state.updatePollTimer);
        } catch {
          clearInterval(state.updatePollTimer);
        }
      }, 600);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  $("#btnCheckUpdate").addEventListener("click", checkUpdatesNow);
  $("#btnInstallUpdate").addEventListener("click", installUpdateNow);
  $("#btnBannerInstall").addEventListener("click", installUpdateNow);

  $("#btnQuitApp").addEventListener("click", async () => {
    if (!confirm("백그라운드 업무 기록과 메일 예약 발송까지 모두 종료할까요?")) return;
    await api("/api/app/quit", { method: "POST" });
    showToast("워크펄스를 종료합니다…");
  });

  // --- Bootstrap ---
  async function boot() {
    await refreshStatus();
    await loadSettings();
    await loadReport();
    await loadRules();

    // 실시간 라이브 상태 3초 주기 갱신, 보고서 20초 주기 갱신
    setInterval(refreshStatus, 3000);
    setInterval(() => {
      if (state.view === "overview" || state.view === "timeline") {
        loadReport();
      }
    }, 20000);
  }

  boot();
})();
