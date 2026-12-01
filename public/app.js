(() => {
  const state = {
    view: "overview",
    scope: "daily",
    date: "",
    today: "",
    categories: [],
    smtpPresets: {},
    settings: null,
    report: null,
    reflection: { mood: 0, done_well: "", tomorrow_first: "", offline_activities: [] },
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
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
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

  function shiftDate(dateStr, deltaDays) {
    const [y, m, d] = dateStr.split("-").map(Number);
    const dt = new Date(y, m - 1, d + deltaDays);
    const yyyy = dt.getFullYear();
    const mm = String(dt.getMonth() + 1).padStart(2, "0");
    const dd = String(dt.getDate()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd}`;
  }

  function switchView(viewName, subTab = null) {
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
      if (subTab) switchSettingsTab(subTab);
      loadRules();
    }
  }

  function switchBreakdownTab(tabName) {
    $$("[data-bktab]").forEach((btn) => btn.classList.toggle("active", btn.dataset.bktab === tabName));
    $$(".bk-panel").forEach((p) => p.classList.toggle("active", p.id === `bk-${tabName}`));
  }

  function switchSettingsTab(tabName) {
    $$("[data-stab]").forEach((btn) => btn.classList.toggle("active", btn.dataset.stab === tabName));
    $$(".stab-panel").forEach((p) => p.classList.toggle("active", p.id === `stab-${tabName}`));
  }

  // --- Status & Live Indicator ---
  async function refreshStatus() {
    try {
      const data = await api("/api/status");
      state.categories = data.categories || [];
      state.smtpPresets = data.smtp_presets || {};
      state.paused = Boolean(data.paused);
      state.today = data.today;

      if (!state.date) {
        state.date = data.today;
        $("#datePicker").value = data.today;
      }

      renderLive(data.live, data.paused);
      renderSchedulerStatus(data.scheduler);
      renderUpdater(data.updater, data.data_dir);
      populateCategorySelects();
      populateCoreCategoryChecks();
    } catch (err) {
      console.error(err);
    }
  }

  function renderLive(live, paused) {
    const dot = $("#railPulseDot");
    const stateLbl = $("#railStateLabel");
    const appEl = $("#railLiveApp");
    const btnToggle = $("#btnToggleTracking");

    dot.classList.remove("paused", "idle");

    if (paused || live?.status === "paused") {
      dot.classList.add("paused");
      stateLbl.textContent = "잠시 멈춤";
      appEl.textContent = "기록을 멈춰 두었습니다";
      btnToggle.textContent = "재개";
      return;
    }

    btnToggle.textContent = "멈추기";
    if (live?.status === "idle") {
      dot.classList.add("idle");
      stateLbl.textContent = "휴식 · 오프라인";
      appEl.textContent = live.work_item || "PC 미사용 중";
    } else if (live?.status === "excluded") {
      stateLbl.textContent = "민감 창 보호 중";
      appEl.textContent = "기록 제외 규칙 적용됨";
    } else if (live?.app_display) {
      stateLbl.textContent = "흐름 기록 중";
      appEl.textContent = `${live.app_display} · ${live.work_item}`;
    } else {
      stateLbl.textContent = "흐름 기록 중";
      appEl.textContent = "현재 창 확인 중…";
    }
  }

  function renderSchedulerStatus(sched) {
    const rail = $("#railScheduleInfo");
    const bar = $("#nextRunInfo");
    if (!sched || !sched.enabled) {
      rail.textContent = "회고 메일: 꺼짐";
      bar.textContent = "다음 예약 발송: 비활성화됨 (예약 켜기를 활성화하고 저장해 주세요)";
      return;
    }
    const scopeKo = sched.scope === "weekly" ? "주간" : "일간";
    const nextTxt = sched.next_run || "예정 없음";
    rail.textContent = `메일(${scopeKo}): ${nextTxt.slice(5)}`;
    bar.innerHTML = `다음 자동 발송 예정: <strong class="mono">${esc(nextTxt)}</strong> (${scopeKo} 돌아보기)` +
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
      $("#updateBannerTitle").textContent = `새 버전 v${upd.latest_version}이 나왔어요`;
      $("#updateBannerSub").textContent = upd.can_auto_install
        ? "클릭 한 번으로 기존 기록을 유지한 채 안전하게 업데이트합니다."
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

  function populateCoreCategoryChecks() {
    const wrap = $("#coreCategoryChecks");
    if (!wrap || wrap.dataset.populated === "1" || !state.categories.length) return;
    const activeCore = new Set(state.settings?.goals?.core_categories || [
      "문서·기안 작성", "표·예산·데이터", "행정·업무 시스템", "개발·자동화"
    ]);
    wrap.innerHTML = state.categories.map((c) => `
      <label class="core-cat-toggle">
        <input type="checkbox" class="chk-core-cat" value="${esc(c.id)}" ${activeCore.has(c.id) ? "checked" : ""}>
        <span class="cat-dot" style="background:${esc(c.color)}"></span>
        <span>${esc(c.id)}</span>
      </label>
    `).join("");
    wrap.dataset.populated = "1";
  }

  // --- Report Data & Overview ---
  async function loadReport() {
    if (!state.date) return;
    try {
      const data = await api(`/api/report?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`);
      state.report = data;
      renderOverview(data.analysis);
      renderReflection(data.reflection);
      renderTimeline(data.timeline);
      if (state.view === "mail") {
        loadEmailPreview();
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderOverview(a) {
    const scopeKo = state.scope === "weekly" ? "최근 7일 돌아보기" : "오늘의 업무 돌아보기";
    const dateRange = a.start_date === a.end_date ? a.start_date : `${a.start_date} ~ ${a.end_date}`;
    $("#briefPeriodEyebrow").textContent = `${scopeKo} · ${dateRange}`;
    $("#briefHeadline").textContent = a.summary_headline;

    const compPill = $("#comparisonPill");
    if (a.comparison?.summary_line) {
      compPill.textContent = a.comparison.summary_line;
      compPill.classList.remove("hidden");
    } else {
      compPill.classList.add("hidden");
    }

    // Compact summary sub metadata line
    const subItems = [];
    if (a.first_active && a.first_active !== "-") {
      subItems.push(`업무 시간대 ${a.first_active} ~ ${a.last_active}`);
    }
    if (a.total_idle_sec >= 60) {
      subItems.push(`휴식·오프라인 ${a.total_idle_text}`);
    }
    if (a.top_work_items?.length) {
      subItems.push(`가장 오래 본 작업: ${a.top_work_items[0].work_item} (${a.top_work_items[0].duration_text})`);
    }
    $("#summarySubRow").innerHTML = subItems.map((s) => `<span>${esc(s)}</span>`).join("");

    // 4 Calm KPIs
    const gc = a.goal_check || {};
    const rh = a.rhythm || {};
    const eng = a.engagement || {};

    $("#kpiGoalTarget").textContent = `목표 ${gc.goal_target_text || "-"}`;
    $("#kpiGoalPct").textContent = `${gc.goal_progress_pct ?? 0}%`;
    $("#kpiGoalBar").style.width = `${Math.min(100, gc.goal_progress_pct || 0)}%`;
    const offSub = gc.offline_total_min > 0 ? ` + 오프라인 ${gc.offline_total_text}` : "";
    $("#kpiTotalWork").textContent = `PC ${a.total_active_text}${offSub}`;

    $("#kpiRhythmGrade").textContent = rh.rhythm_grade || "-";
    $("#kpiDeepWork").textContent = `깊은 집중(20분+) ${rh.deep_work_text || "0분"}`;

    $("#kpiGoldenHour").textContent = rh.golden_hour_text || "-";
    $("#kpiSwitches").textContent = `평균 집중 ${rh.avg_focus_text || "-"} · 전환 ${rh.switches_per_hour ?? 0}회/h`;

    $("#kpiEngagePct").textContent = eng.active_input_ratio != null ? `${eng.active_input_ratio}%` : "-";
    $("#kpiCoreRatio").textContent = `핵심 업무 ${gc.core_ratio_pct ?? 0}% (목표 ${gc.core_ratio_goal_pct ?? 65}%)`;

    // Coaching Tips & Top Focus Blocks
    const tips = a.coaching_tips || [];
    $("#coachingList").innerHTML = tips.length
      ? tips.map((t) => `<li>${esc(t)}</li>`).join("")
      : '<li class="muted">활동이 쌓이면 나만의 업무 리듬 팁을 보여드려요.</li>';

    renderHourlyRibbon(a.hourly, a.categories);
    renderCategoryBars(a.categories);
    renderProgramBars(a.programs);
    renderTopWorkTable(a.top_work_items);
    renderFocusBlocks(a.focus_blocks);
  }

  // --- Reflection & Offline ---
  function renderReflection(ref) {
    const r = ref || { mood: 0, done_well: "", tomorrow_first: "", offline_activities: [], updated_at: "" };
    state.reflection = {
      mood: Number(r.mood || 0),
      done_well: r.done_well || "",
      tomorrow_first: r.tomorrow_first || "",
      offline_activities: Array.isArray(r.offline_activities) ? [...r.offline_activities] : [],
    };
    $$(".mood-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.mood) === state.reflection.mood));
    $("#refDoneWell").value = state.reflection.done_well;
    $("#refTomorrowFirst").value = state.reflection.tomorrow_first;
    $("#refSavedStamp").textContent = r.updated_at ? `저장됨 ${r.updated_at.slice(11, 16)}` : "";
    renderOfflineChips();
  }

  function renderOfflineChips() {
    const wrap = $("#offlineChips");
    const list = state.reflection.offline_activities || [];
    if (!list.length) {
      wrap.innerHTML = '<span class="card-sub">위 버튼으로 회의·상담 시간을 한 번에 더할 수 있어요.</span>';
      return;
    }
    wrap.innerHTML = list.map((item, idx) => `
      <span class="offline-chip">
        <span>${esc(item.kind)} · ${esc(item.title)} (${item.minutes}분)</span>
        <button type="button" class="btn-del-off" data-idx="${idx}" aria-label="삭제">×</button>
      </span>
    `).join("");

    $$(".btn-del-off").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.reflection.offline_activities.splice(Number(btn.dataset.idx), 1);
        renderOfflineChips();
      });
    });
  }

  async function saveReflectionNow() {
    state.reflection.done_well = $("#refDoneWell").value.trim();
    state.reflection.tomorrow_first = $("#refTomorrowFirst").value.trim();
    const res = await api(`/api/reflection/${encodeURIComponent(state.date)}`, {
      method: "PUT",
      body: JSON.stringify(state.reflection),
    });
    renderReflection(res.reflection);
    showToast("오늘의 셀프 회고를 저장했습니다.");
    await loadReport();
  }

  // --- Ribbon, Bars, Tables ---
  function renderHourlyRibbon(hourly, categories) {
    const legend = $("#categoryLegend");
    legend.innerHTML = (categories || []).slice(0, 5).map((c) => `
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
    const swTxt = h.switches ? ` · 전환 ${h.switches}회` : "";
    const docTxt = h.top_item ? ` — ${h.top_item}` : "";
    $("#inspText").textContent = `${h.duration_text}${swTxt} · ${segDesc}${docTxt}`;
  }

  function renderCategoryBars(cats) {
    const wrap = $("#categoryList");
    if (!cats || !cats.length) {
      wrap.innerHTML = '<div class="empty-state">아직 집계된 업무 유형이 없습니다.</div>';
      return;
    }
    wrap.innerHTML = cats.map((c) => {
      const topTxt = (c.top_items || []).map((i) => i.title).join(", ");
      const coreTag = c.is_core ? '<span class="core-badge">핵심</span>' : "";
      return `
        <div class="bar-row">
          <div class="bar-row-top">
            <span class="bar-name">
              <span class="legend-swatch" style="background:${esc(c.color)}"></span>
              ${esc(c.category)}${coreTag}
            </span>
            <span class="bar-val mono">${esc(c.duration_text)} <span>(${c.percent}%)</span></span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${Math.max(3, c.percent)}%;background:${esc(c.color)}"></div>
          </div>
          ${topTxt ? `<div class="bar-sub">${esc(topTxt)}</div>` : ""}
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
      body.innerHTML = '<tr><td colspan="4" class="empty-state">기록된 주요 작업 문서가 아직 없습니다.</td></tr>';
      return;
    }
    body.innerHTML = items.slice(0, 10).map((w, idx) => `
      <tr>
        <td class="mono muted">${idx + 1}</td>
        <td class="work-title-cell" title="${esc(w.work_item)}">${esc(w.work_item)} <span class="muted" style="font-size:11.5px;">· ${esc(w.app_display)}</span></td>
        <td><span class="cat-chip"><span class="cat-dot" style="background:${esc(w.color)}"></span>${esc(w.category)}</span></td>
        <td class="num mono"><strong>${esc(w.duration_text)}</strong></td>
      </tr>
    `).join("");
  }

  function renderFocusBlocks(blocks) {
    const wrap = $("#focusBlockList");
    if (!blocks || !blocks.length) {
      wrap.innerHTML = '<div class="empty-state">연속 집중 구간이 쌓이면 표시됩니다.</div>';
      return;
    }
    wrap.innerHTML = blocks.slice(0, 3).map((b) => `
      <div class="focus-item" style="border-left-color:${esc(b.color)}">
        <div class="focus-item-head">
          <span class="mono">${esc(b.start_time)} ~ ${esc(b.end_time)} · ${esc(b.category)}</span>
          <strong>${esc(b.duration_text)}</strong>
        </div>
        <div class="focus-item-title" title="${esc(b.main_item)}">${esc(b.main_item)}</div>
      </div>
    `).join("");
  }

  // --- Timeline ---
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
      body.innerHTML = '<tr><td colspan="6" class="empty-state">조건에 맞는 기록이 없습니다.</td></tr>';
      return;
    }

    body.innerHTML = filtered.slice(0, 250).map((s) => {
      const durText = s.duration_sec >= 60
        ? `${Math.floor(s.duration_sec / 60)}분 ${s.duration_sec % 60}초`
        : `${s.duration_sec}초`;
      const reclassBtn = s.is_idle
        ? ""
        : `<button type="button" class="btn-secondary btn-sm btn-reclassify" data-app="${esc(s.app_name)}" data-title="${esc(s.work_item)}" data-cat="${esc(s.category)}">분류</button>`;
      const delBtn = `<button type="button" class="btn-danger-ghost btn-sm btn-del-session" data-id="${s.id}">삭제</button>`;
      return `
        <tr>
          <td class="mono">${esc(s.start_time)} ~ ${esc(s.end_time)}</td>
          <td class="mono">${esc(durText)}</td>
          <td><strong>${esc(s.app_display)}</strong></td>
          <td><span class="cat-chip">${esc(s.category)}</span></td>
          <td class="work-title-cell" title="${esc(s.window_title || s.work_item)}">${esc(s.work_item)}</td>
          <td><div class="row-actions">${reclassBtn}${delBtn}</div></td>
        </tr>
      `;
    }).join("");

    $$(".btn-reclassify").forEach((btn) => {
      btn.addEventListener("click", () => {
        openRuleModal(btn.dataset.app, btn.dataset.title, btn.dataset.cat);
      });
    });

    $$(".btn-del-session").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/sessions/item/${btn.dataset.id}`, { method: "DELETE" });
        showToast("해당 기록 1건을 삭제했습니다.");
        loadReport();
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
      showToast("분류 규칙을 저장하고 즉시 반영했습니다.");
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

    $("#goalFocusMin").value = s.goals?.daily_focus_goal_min ?? 240;
    $("#goalCorePct").value = s.goals?.core_ratio_goal_pct ?? 65;
    const coreWrap = $("#coreCategoryChecks");
    if (coreWrap) {
      coreWrap.dataset.populated = "0";
      populateCoreCategoryChecks();
    }

    $("#profName").value = s.profile?.user_name || "";
    $("#profDept").value = s.profile?.department || "";
    $("#trackIdleMin").value = Math.max(1, Math.round((s.tracking?.idle_threshold_sec || 180) / 60));
    $("#trackPollSec").value = s.tracking?.poll_interval_sec || 2;
    $("#chkAutoStart").checked = Boolean(s.tracking?.auto_start);
    $("#chkRecordTitles").checked = Boolean(s.tracking?.record_window_titles ?? true);

    $("#chkMaskPii").checked = Boolean(s.privacy?.mask_pii_in_titles ?? true);
    $("#privApps").value = (s.privacy?.excluded_apps || []).join("\n");
    $("#privKeywords").value = (s.privacy?.excluded_keywords || []).join("\n");

    const sc = s.schedule || {};
    $("#schedEnabled").checked = Boolean(sc.enabled);
    $("#schedTime").value = sc.send_time || "17:50";
    $("#schedScope").value = sc.scope || "daily";
    $("#schedSkipEmpty").checked = Boolean(sc.skip_if_no_activity ?? true);
    const daySet = new Set(sc.days || [0, 1, 2, 3, 4]);
    $$(".day-pill").forEach((btn) => {
      btn.classList.toggle("active", daySet.has(Number(btn.dataset.day)));
    });

    const m = s.mail || {};
    selectSmtpPreset(m.preset || "gmail", false);
    $("#mailHost").value = m.smtp_host || "";
    $("#mailPort").value = m.smtp_port || 587;
    $("#mailSecurity").value = m.security || "starttls";
    $("#mailUser").value = m.username || "";
    $("#mailPass").value = "";
    $("#pwSavedBadge").classList.toggle("hidden", !m.has_password);
    $("#mailTo").value = m.to_emails || "";
    $("#mailFromName").value = m.from_name || "워크펄스 하루 회고";
    $("#mailIncludeDetails").checked = Boolean(m.include_window_details ?? true);
  }

  function selectSmtpPreset(presetKey, overwriteFields = true) {
    $$(".preset-btn").forEach((b) => b.classList.toggle("active", b.dataset.preset === presetKey));
    const p = state.smtpPresets[presetKey] || state.smtpPresets.gmail || {};
    $("#smtpGuideBox").textContent = p.guide || "SMTP 서버 정보를 입력해 주세요.";
    const adv = $("#smtpAdvancedDetails");
    if (adv) {
      adv.open = presetKey === "custom";
    }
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
      from_name: $("#mailFromName").value.trim() || "워크펄스 하루 회고",
      to_emails: $("#mailTo").value.trim() || $("#mailUser").value.trim(),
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
    showToast("메일 · 예약 설정을 저장했습니다.");
    loadEmailPreview();
  }

  async function loadEmailPreview() {
    try {
      const scope = $("#schedScope")?.value || state.scope;
      const data = await api(`/api/report/email-preview?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(scope)}`);
      $("#previewSubject").textContent = data.subject;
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
  $$("[data-bktab]").forEach((btn) => {
    btn.addEventListener("click", () => switchBreakdownTab(btn.dataset.bktab));
  });
  $$("[data-stab]").forEach((btn) => {
    btn.addEventListener("click", () => switchSettingsTab(btn.dataset.stab));
  });

  $("#btnRailUpdate").addEventListener("click", () => switchView("settings", "updates"));

  $$(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.scope = btn.dataset.scope;
      $$(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.scope === state.scope));
      loadReport();
    });
  });

  function setDateAndReload(newDate) {
    state.date = newDate;
    $("#datePicker").value = newDate;
    state.selectedHour = null;
    loadReport();
  }

  $("#datePicker").addEventListener("change", (e) => {
    if (e.target.value) setDateAndReload(e.target.value);
  });
  $("#btnPrevDay").addEventListener("click", () => {
    if (state.date) setDateAndReload(shiftDate(state.date, -1));
  });
  $("#btnNextDay").addEventListener("click", () => {
    if (state.date) setDateAndReload(shiftDate(state.date, 1));
  });
  $("#btnToday").addEventListener("click", () => {
    if (state.today) setDateAndReload(state.today);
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
      showToast(res.paused ? "업무 기록을 잠시 멈췄습니다." : "업무 기록을 다시 시작했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Reflection & 1-click offline presets
  $$(".mood-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const m = Number(btn.dataset.mood);
      state.reflection.mood = state.reflection.mood === m ? 0 : m;
      $$(".mood-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.mood) === state.reflection.mood));
    });
  });

  $$(".quick-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.reflection.offline_activities.push({
        kind: btn.dataset.kind,
        title: btn.dataset.title,
        minutes: Number(btn.dataset.min) || 30,
      });
      renderOfflineChips();
    });
  });

  $("#btnAddOffline").addEventListener("click", () => {
    const title = $("#offTitle").value.trim();
    const minutes = Math.max(1, Number($("#offMinutes").value) || 0);
    const kind = $("#offKind").value;
    if (!title) {
      showToast("오프라인 업무 내용을 입력해 주세요.", true);
      return;
    }
    state.reflection.offline_activities.push({ kind, title, minutes });
    $("#offTitle").value = "";
    renderOfflineChips();
  });

  $("#btnSaveReflection").addEventListener("click", () => {
    saveReflectionNow().catch((err) => showToast(err.message, true));
  });

  async function triggerSendNow(scope) {
    try {
      showToast("하루 회고 메일을 보내고 있습니다…");
      const res = await api("/api/mail/send-now", {
        method: "POST",
        body: JSON.stringify({ scope, date: state.date }),
      });
      showToast(`회고 메일 발송 완료 (${res.date_range})`);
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
    if (!confirm(`${state.date} 날짜의 PC 기록을 모두 삭제할까요? 되돌릴 수 없습니다.`)) return;
    await api(`/api/sessions/${encodeURIComponent(state.date)}`, { method: "DELETE" });
    showToast(`${state.date} 기록을 삭제했습니다.`);
    loadReport();
  });

  $("#btnSaveGoals").addEventListener("click", async () => {
    try {
      const coreCats = $$(".chk-core-cat:checked").map((el) => el.value);
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          goals: {
            daily_focus_goal_min: Math.max(30, Number($("#goalFocusMin").value) || 240),
            core_ratio_goal_pct: Math.max(10, Math.min(100, Number($("#goalCorePct").value) || 65)),
            core_categories: coreCats,
          },
        }),
      });
      showToast("나의 업무 목표를 저장했습니다.");
      await loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnSaveProfile").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          profile: {
            user_name: $("#profName").value.trim(),
            department: $("#profDept").value.trim(),
          },
        }),
      });
      showToast("내 정보를 저장했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnSaveTrackingPrivacy").addEventListener("click", async () => {
    try {
      const res = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          tracking: {
            idle_threshold_sec: Math.max(60, (Number($("#trackIdleMin").value) || 3) * 60),
            poll_interval_sec: Math.max(1, Math.min(10, Number($("#trackPollSec").value) || 2)),
            auto_start: $("#chkAutoStart").checked,
            record_window_titles: $("#chkRecordTitles").checked,
          },
          privacy: {
            mask_pii_in_titles: $("#chkMaskPii").checked,
            excluded_apps: splitList($("#privApps").value),
            excluded_keywords: splitList($("#privKeywords").value),
          },
        }),
      });
      showToast(res.autostart_message || "실행 · 개인정보 설정을 저장했습니다.");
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
    if (!confirm("백그라운드 업무 기록과 회고 메일 예약을 모두 종료할까요?")) return;
    await api("/api/app/quit", { method: "POST" });
    showToast("워크펄스를 종료합니다…");
  });

  async function boot() {
    await refreshStatus();
    await loadSettings();
    await loadReport();
    await loadRules();

    setInterval(refreshStatus, 3000);
    setInterval(() => {
      if (state.view === "overview" || state.view === "timeline") {
        const activeId = document.activeElement?.id || "";
        if (!["refDoneWell", "refTomorrowFirst", "offTitle"].includes(activeId)) {
          loadReport();
        }
      }
    }, 20000);
  }

  boot();
})();
