(() => {
  const state = {
    view: "overview",
    scope: "daily",
    date: "",
    today: "",
    month: "",
    categories: [],
    tags: [],
    smtpPresets: {},
    settings: null,
    report: null,
    monthly: null,
    selectedMonthDay: null,
    selectedMonthDayObj: null,
    calDiaryMood: 0,
    calDiaryOffline: [],
    reflection: { mood: 0, done_well: "", tomorrow_first: "", offline_activities: [] },
    reflectionDirty: false,
    reflectionDate: "",
    morningBrief: null,
    activeIdleReturn: null,
    focus: null,
    selectedHour: null,
    timelineHourFilter: null,
    selectedSessionIds: new Set(),
    worklogFormat: "plain",
    worklogFilename: "workpulse_worklog.txt",
    paused: false,
    themePref: "light",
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
    const headers = opts.rawBody ? (opts.headers || {}) : { "Content-Type": "application/json", ...(opts.headers || {}) };
    const res = await fetch(path, { ...opts, headers });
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

  function shiftMonth(monthStr, deltaMonths) {
    const [y, m] = monthStr.split("-").map(Number);
    const dt = new Date(y, m - 1 + deltaMonths, 1);
    return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
  }

  function formatMMSS(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  // --- Theme Management ---
  function applyTheme(pref) {
    state.themePref = pref || "light";
    let resolved = state.themePref;
    if (resolved === "system") {
      resolved = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    document.documentElement.dataset.theme = resolved === "dark" ? "dark" : "light";
    try {
      localStorage.setItem("workpulse_theme", state.themePref);
    } catch {}
    const btn = $("#btnThemeToggle");
    if (btn) btn.textContent = resolved === "dark" ? "☀" : "☾";
    $$("[data-theme-opt]").forEach((b) => {
      b.classList.toggle("active", b.dataset.themeOpt === state.themePref);
    });
  }

  async function saveThemePref(pref) {
    applyTheme(pref);
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ ui: { theme: pref } }),
      });
    } catch {}
  }

  // --- Navigation ---
  function switchView(viewName, subTab = null) {
    state.view = viewName;
    $$(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    $$(".view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    if (viewName === "trends") {
      loadMonthly();
      if (state.trendsMode === "feed") loadDiaryFeed();
    } else if (viewName === "mail") {
      loadEmailPreview();
      loadMailLogs();
    } else if (viewName === "settings") {
      if (subTab) switchSettingsTab(subTab);
      loadRules();
      loadTagsConfig();
      renderCustomCategoriesList();
      loadDbStats();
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

  // --- Status, Live Indicator, Focus & Nudges ---
  async function refreshStatus() {
    try {
      const data = await api("/api/status");
      const prevCatSig = state.categories.map((c) => c.id).join("|");
      state.categories = data.categories || [];
      state.tags = data.tags || [];
      state.smtpPresets = data.smtp_presets || {};
      const prevToday = state.today;
      state.paused = Boolean(data.paused);
      state.today = data.today;
      state.focus = data.focus || null;

      if (!state.date) {
        state.date = data.today;
        $("#datePicker").value = data.today;
      } else if (prevToday && data.today && prevToday !== data.today && state.date === prevToday && !state.reflectionDirty) {
        // 자정을 넘긴 경우 오늘 날짜로 자동 전환
        state.date = data.today;
        $("#datePicker").value = data.today;
        state.selectedHour = null;
        state.timelineHourFilter = null;
        if (state.month === prevToday.slice(0, 7)) {
          state.month = data.today.slice(0, 7);
        }
        loadReport();
        if (state.view === "trends") loadMonthly();
      }
      if (!state.month && data.today) {
        state.month = data.today.slice(0, 7);
      }

      renderLive(data.live, data.paused);
      renderFocusWidget(data.focus);
      renderNudges(data.nudges);
      renderSchedulerStatus(data.scheduler);
      renderUpdater(data.updater, data.data_dir);

      const newCatSig = state.categories.map((c) => c.id).join("|");
      if (prevCatSig !== newCatSig) {
        populateCategorySelects(true);
        populateCoreCategoryChecks(true);
        renderCustomCategoriesList();
      } else {
        populateCategorySelects(false);
        populateCoreCategoryChecks(false);
      }
    } catch (err) {
      console.error(err);
    }
  }

  function renderLive(live, paused) {
    const dot = $("#railPulseDot");
    const stateLbl = $("#railStateLabel");
    const appEl = $("#railLiveApp");
    const btnToggle = $("#btnToggleTracking");
    const timedRow = $("#timedPauseRow");

    dot.classList.remove("paused", "idle");

    if (paused || live?.status === "paused") {
      dot.classList.add("paused");
      const untilTxt = live?.paused_until_text ? ` (~${live.paused_until_text})` : "";
      stateLbl.textContent = `잠시 멈춤${untilTxt}`;
      appEl.textContent = live?.paused_until_text
        ? `${live.paused_until_text}에 자동으로 기록을 재개합니다`
        : "기록을 멈춰 두었습니다";
      btnToggle.textContent = "재개";
      timedRow?.classList.add("hidden");
      return;
    }

    btnToggle.textContent = "멈추기";
    timedRow?.classList.remove("hidden");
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

  function renderFocusWidget(focus) {
    if (!focus) return;
    const card = $("#focusRailCard");
    const idleBox = $("#focusIdleControls");
    const activeBox = $("#focusActiveControls");
    $("#focusTodayCount").textContent = `오늘 ${focus.today_completed_count || 0}회`;

    if (focus.active) {
      card.classList.add("active");
      idleBox.classList.add("hidden");
      activeBox.classList.remove("hidden");
      $("#focusCountdown").textContent = formatMMSS(focus.remaining_sec);
      $("#focusActiveLabel").textContent = focus.label || "집중 세션";
      $("#focusProgressBar").style.width = `${Math.min(100, focus.progress_pct || 0)}%`;
      $("#focusActiveMeta").textContent = focus.last_nudge_msg
        ? `방해 ${focus.distractions}회 · 집중 흐름을 지켜보세요`
        : `방해 ${focus.distractions || 0}회 · 목표 ${focus.planned_min}분`;
    } else {
      card.classList.remove("active");
      idleBox.classList.remove("hidden");
      activeBox.classList.add("hidden");
    }
  }

  function renderLastWork(lw, dismissed) {
    const banner = $("#lastWorkBanner");
    if (!lw || dismissed) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    $("#lastWorkTimeTag").textContent = `${lw.source_date} ${lw.ended_at} 종료 기준 · 전날 마지막 업무`;
    $("#lastWorkTitle").textContent = `「${lw.work_item}」`;
    $("#lastWorkMeta").textContent = `${lw.app_display} · ${lw.category} · ${lw.duration_text}`;

    const others = (lw.recent_items || []).slice(1, 3);
    $("#lastWorkRecent").innerHTML = others.length
      ? others.map((it) => `
          <span class="cat-chip">직전(~${esc(it.end_time)}) ${esc(it.work_item)} · ${esc(it.duration_text)}</span>
        `).join("")
      : "";

    const jumpBtn = $("#btnJumpLastWork");
    if (jumpBtn) jumpBtn.dataset.date = lw.source_date;
  }

  function renderMorningBrief(brief) {
    state.morningBrief = brief || null;
    const banner = $("#morningBriefBanner");
    if (!brief || !brief.text) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    $("#morningBriefDateTag").textContent = `${brief.source_date}에 남겨둔 오늘 첫 할 일`;
    $("#morningBriefText").textContent = brief.text;
    const chk = $("#chkMorningBriefDone");
    chk.checked = Boolean(brief.done);
    chk.closest(".morning-check").classList.toggle("done", Boolean(brief.done));
  }

  function renderNudges(nudges) {
    if (!nudges) return;

    // 1) 자리 비움 복귀 오프라인 업무 제안
    const idleList = nudges.idle_returns || [];
    const idleBanner = $("#idleReturnBanner");
    if (idleList.length > 0) {
      const top = idleList[0];
      state.activeIdleReturn = top;
      idleBanner.classList.remove("hidden");
      $("#idleReturnTitle").textContent =
        `${top.start_time}~${top.end_time} (${top.minutes}분) 자리 비움이 있었어요. 회의나 상담이었나요?`;
    } else {
      state.activeIdleReturn = null;
      idleBanner.classList.add("hidden");
    }

    // 2) 눈 휴식·스트레칭 웰빙 알림
    const brk = nudges.break_alert;
    const brkBanner = $("#breakAlertBanner");
    if (brk && brk.active) {
      brkBanner.classList.remove("hidden");
      $("#breakAlertText").textContent = brk.message;
    } else {
      brkBanner.classList.add("hidden");
    }

    // 3) 예약 메일 전 10초 회고 리마인더
    const rem = nudges.reflection_reminder;
    const remBanner = $("#reflectionReminderBanner");
    if (rem && rem.message) {
      remBanner.classList.remove("hidden");
      $("#reflectionReminderText").textContent = rem.message;
    } else {
      remBanner.classList.add("hidden");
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

  function populateCategorySelects(force = false) {
    const selects = ["#timelineCatFilter", "#ruleCategory", "#modalRuleCategory", "#batchCategorySelect"];
    selects.forEach((sel) => {
      const el = $(sel);
      if (!el || (!force && el.dataset.populated === "1")) return;
      const prevVal = el.value;
      const keepFirst = sel === "#timelineCatFilter";
      if (keepFirst) {
        el.innerHTML = '<option value="">전체 업무 분류</option>';
      } else {
        el.innerHTML = "";
      }
      state.categories.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = c.id;
        el.appendChild(opt);
      });
      if (prevVal && Array.from(el.options).some((o) => o.value === prevVal)) {
        el.value = prevVal;
      }
      el.dataset.populated = "1";
    });
  }

  function populateCoreCategoryChecks(force = false) {
    const wrap = $("#coreCategoryChecks");
    if (!wrap || (!force && wrap.dataset.populated === "1") || !state.categories.length) return;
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

  function markReflectionDirty() {
    state.reflectionDirty = true;
    state.reflectionDate = state.date;
    const stamp = $("#refSavedStamp");
    if (stamp) {
      stamp.textContent = "미저장 변경 있음";
      stamp.classList.add("dirty");
    }
  }

  // --- Report Data & Overview ---
  async function loadReport(opts = {}) {
    const { preserveDraft = false } = opts;
    if (!state.date) return;
    try {
      const data = await api(`/api/report?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`);
      state.report = data;
      const keepSelection = preserveDraft && state.selectedSessionIds.size > 0;
      if (keepSelection) {
        const validIds = new Set((data.timeline || []).map((s) => s.id));
        Array.from(state.selectedSessionIds).forEach((id) => {
          if (!validIds.has(id)) state.selectedSessionIds.delete(id);
        });
      } else {
        state.selectedSessionIds.clear();
      }
      renderLastWork(data.last_work, data.last_work_dismissed);
      renderMorningBrief(data.morning_brief);
      renderOverview(data.analysis);
      renderFocusHistory(data.focus_sessions, data.focus_summary);
      if (!(preserveDraft && state.reflectionDirty && state.reflectionDate === state.date)) {
        renderReflection(data.reflection, data.carryover);
      }
      if (!keepSelection) {
        renderTimeline(data.timeline);
      } else {
        updateBatchBar();
      }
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

    const tips = a.coaching_tips || [];
    $("#coachingList").innerHTML = tips.length
      ? tips.map((t) => `<li>${esc(t)}</li>`).join("")
      : '<li class="muted">활동이 쌓이면 나만의 업무 리듬 팁을 보여드려요.</li>';

    renderHourlyRibbon(a.hourly, a.categories);
    renderInterruptionDrivers(a.interruption_drivers, rh.interruption_count || 0);
    renderCategoryBars(a.categories);
    renderTagBars(a.tags);
    renderProgramBars(a.programs);
    renderWebServices(a.web_services, a.web_total_text, a.web_total_sec || 0, a.total_active_sec || 0);
    renderTopWorkTable(a.top_work_items);
    renderFocusBlocks(a.focus_blocks);
  }

  // --- Monthly Trends & Calendar Heatmap ---
  async function loadMonthly() {
    const targetMonth = state.month || (state.today ? state.today.slice(0, 7) : "");
    if (!targetMonth) return;
    try {
      const data = await api(`/api/monthly?month=${encodeURIComponent(targetMonth)}`);
      state.monthly = data.monthly;
      renderMonthly(data.monthly);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  const WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"];

  function renderMonthly(m) {
    if (!m) return;
    const s = m.summary || {};
    $("#monthTitleLabel").textContent = `${m.label} · 달력별 내 일기록`;
    $("#monthLabelChip").textContent = m.label;

    $("#mKpiTotal").textContent = s.total_work_text || "0분";
    $("#mKpiDeep").textContent = `깊은 집중(20분+) ${s.total_deep_text || "0분"}`;
    $("#mKpiGoalDays").textContent = `${s.goal_met_days ?? 0}일`;
    $("#mKpiStreak").textContent = `최장 연속 기록 ${s.best_streak ?? 0}일`;
    $("#mKpiMood").textContent = s.avg_mood != null ? `${s.avg_mood} / 5` : "-";
    $("#mKpiRefDays").textContent = `일기·회고 작성 ${s.reflection_days ?? 0}일`;
    $("#mKpiFocusCount").textContent = `${s.focus_completed_total ?? 0}회`;
    $("#mKpiActiveDays").textContent = `기록된 날 ${s.active_days ?? 0}일`;

    // Keep currently selected day if still in this month; else today / latest active / day 1
    const days = m.days || [];
    let targetDay = days.find((d) => d.date_str === state.selectedMonthDay)
      || days.find((d) => d.date_str === state.today)
      || [...days].reverse().find((d) => d.total_work_sec > 0 || d.has_reflection)
      || days[0];
    if (targetDay) {
      state.selectedMonthDay = targetDay.date_str;
    }

    // Calendar Grid
    const grid = $("#monthCalendarGrid");
    grid.innerHTML = "";
    for (let i = 0; i < (m.first_weekday || 0); i++) {
      const empty = document.createElement("div");
      empty.className = "cal-cell empty";
      grid.appendChild(empty);
    }

    days.forEach((d) => {
      const cell = document.createElement("button");
      cell.type = "button";
      const isToday = d.date_str === state.today;
      cell.className =
        `cal-cell lv${d.level}` +
        (state.selectedMonthDay === d.date_str ? " selected" : "") +
        (isToday ? " today" : "");
      cell.dataset.date = d.date_str;

      const diaryDot = d.has_diary ? '<span class="cal-diary-dot" title="일기·회고 작성됨"></span>' : "";
      const moodBadge = d.mood ? `<span class="cal-mood">${d.mood}점</span>` : "";
      const durLbl = d.total_work_sec > 0 ? d.total_work_text : "";
      const previewTxt = (d.done_well || "").trim()
        || (d.top_work_items?.[0]?.work_item || "")
        || (d.offline_activities?.[0]?.title || "");

      cell.innerHTML = `
        <div class="cal-cell-top">
          <span class="mono">${d.day}</span>
          <span class="cal-badges">${diaryDot}${moodBadge}</span>
        </div>
        <div>
          <div class="cal-dur">${esc(durLbl)}</div>
          ${previewTxt ? `<div class="cal-preview" title="${esc(previewTxt)}">${esc(previewTxt)}</div>` : ""}
        </div>
      `;
      cell.addEventListener("click", () => {
        state.selectedMonthDay = d.date_str;
        $$(".cal-cell").forEach((c) => c.classList.toggle("selected", c.dataset.date === d.date_str));
        inspectMonthDay(d);
      });
      grid.appendChild(cell);
    });

    // Weekly Trend Bars
    const wtWrap = $("#weeklyTrendBars");
    const weeks = m.weekly_trend || [];
    const maxW = Math.max(3600, ...weeks.map((w) => w.work_sec || 0));
    if (!weeks.length) {
      wtWrap.innerHTML = '<div class="empty-state">이번 달 기록이 아직 없습니다.</div>';
    } else {
      wtWrap.innerHTML = weeks.map((w) => {
        const pct = Math.max(3, Math.round((w.work_sec / maxW) * 100));
        const moodSub = w.avg_mood != null ? ` · 평균 컨디션 ${w.avg_mood}점` : "";
        return `
          <div class="bar-row">
            <div class="bar-row-top">
              <span class="bar-name">${esc(w.label)} <span class="cat-chip">${w.active_days}일</span></span>
              <span class="bar-val mono">${esc(w.work_text)} <span>(핵심 ${w.avg_core_pct}%)</span></span>
            </div>
            <div class="bar-track">
              <div class="bar-fill" style="width:${pct}%;background:var(--accent)"></div>
            </div>
            <div class="bar-sub">깊은 집중 ${esc(w.deep_text)}${esc(moodSub)}</div>
          </div>
        `;
      }).join("");
    }

    // Correlation Insights
    const ins = m.insights || [];
    $("#monthInsightsList").innerHTML = ins.map((t) => `<li>${esc(t)}</li>`).join("");

    if (targetDay) {
      inspectMonthDay(targetDay);
    }
  }

  function inspectMonthDay(d) {
    state.selectedMonthDayObj = d;
    state.calDiaryMood = Number(d.mood || 0);
    const wdKo = WEEKDAY_KO[d.weekday] || "";
    $("#mInspDate").textContent = `${d.date_str} (${wdKo})`;
    $("#mInspHours").textContent =
      d.first_active && d.first_active !== "-" ? `${d.first_active} ~ ${d.last_active}` : "";

    const hasAny = d.total_work_sec > 0 || d.has_reflection;
    $("#mDetailTitle").textContent = hasAny
      ? `총 ${d.total_work_text} (목표 ${d.goal_progress_pct}%)`
      : "이날은 아직 기록이 없어요";

    const btn = $("#btnJumpToDay");
    btn.classList.remove("hidden");
    btn.dataset.date = d.date_str;

    // Stat pills
    const pills = [];
    if (d.active_sec > 0) pills.push(`PC ${d.active_text}`);
    if (d.offline_min > 0) pills.push(`오프라인 ${d.offline_min}분`);
    if (d.active_sec > 0) {
      pills.push(`핵심 ${d.core_ratio_pct}%`);
      pills.push(`깊은집중 ${d.deep_work_text}`);
      pills.push(`전환 ${d.switches_per_hour}회/h`);
    }
    if (d.focus_completed > 0) pills.push(`집중세션 ${d.focus_completed}회`);
    $("#mDetailStats").innerHTML = pills.length
      ? pills.map((p) => `<span class="cal-stat-pill mono">${esc(p)}</span>`).join("")
      : '<span class="card-sub">PC 활동이 없는 날에도 아래에서 직접 일기·회고를 남길 수 있어요.</span>';

    // Top Categories
    const cats = d.top_categories || [];
    $("#mDetailCats").innerHTML = cats.map((c) => `
      <span class="cat-chip">
        <span class="cat-dot" style="background:${esc(c.color)}"></span>
        ${esc(c.category)} · ${esc(c.duration_text)} (${c.percent}%)
      </span>
    `).join("");

    // Top Work Items
    const works = d.top_work_items || [];
    $("#mDetailWorks").innerHTML = works.length
      ? works.map((w) => `
          <div class="cal-work-row">
            <span class="cal-work-title" title="${esc(w.work_item)}">${esc(w.work_item)} <span class="muted" style="font-weight:400;">· ${esc(w.app_display)}</span></span>
            <span class="mono muted" style="flex-shrink:0;">${esc(w.duration_text)}</span>
          </div>
        `).join("")
      : (d.offline_activities?.length ? "" : '<div class="card-sub">기록된 PC 주요 작업이 없습니다.</div>');

    // Today Tasks Checklist summary for selected day
    const tasksWrap = $("#mDetailTasks");
    if (tasksWrap) {
      const tks = d.today_tasks || [];
      tasksWrap.innerHTML = tks.map((t) => `
        <span class="cat-chip">${t.done ? "✓" : "□"} ${esc(t.text || "")}</span>
      `).join("");
    }

    // Offline Activities (editable in Calendar view)
    state.calDiaryOffline = Array.isArray(d.offline_activities)
      ? d.offline_activities.map((o) => ({ ...o }))
      : [];
    renderCalOfflineChips();

    // Inline Diary Editor
    $$("#calMoodRow .cal-mood-btn").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.calMood) === state.calDiaryMood);
    });
    $("#calDoneWell").value = d.done_well || "";
    $("#calTomorrowFirst").value = d.tomorrow_first || "";
  }

  function renderCalOfflineChips() {
    const wrap = $("#mDetailOffline");
    if (!wrap) return;
    const offs = state.calDiaryOffline || [];
    wrap.innerHTML = offs.map((o, idx) => `
      <span class="offline-chip">
        <span>${esc(o.kind || "업무")} · ${esc(o.title || "")} (${intOrZero(o.minutes)}분)</span>
        <button type="button" class="btn-cal-del-off" data-idx="${idx}" aria-label="삭제">×</button>
      </span>
    `).join("");
    $$(".btn-cal-del-off").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.calDiaryOffline.splice(Number(btn.dataset.idx), 1);
        renderCalOfflineChips();
      });
    });
  }

  function intOrZero(v) {
    return Math.max(0, Number(v) || 0);
  }

  // --- Reflection, Today Tasks & Offline ---
  function renderReflection(ref, carryover = null) {
    const r = ref || { mood: 0, done_well: "", tomorrow_first: "", offline_activities: [], today_tasks: [], updated_at: "" };
    state.reflection = {
      mood: Number(r.mood || 0),
      done_well: r.done_well || "",
      tomorrow_first: r.tomorrow_first || "",
      offline_activities: Array.isArray(r.offline_activities) ? [...r.offline_activities] : [],
      today_tasks: Array.isArray(r.today_tasks) ? r.today_tasks.map((t) => ({ ...t })) : [],
    };
    state.reflectionDirty = false;
    state.reflectionDate = state.date;
    $$("#moodRow .mood-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.mood) === state.reflection.mood));
    $("#refDoneWell").value = state.reflection.done_well;
    $("#refTomorrowFirst").value = state.reflection.tomorrow_first;
    const stamp = $("#refSavedStamp");
    stamp.textContent = r.updated_at ? `저장됨 ${r.updated_at.slice(11, 16)}` : "";
    stamp.classList.remove("dirty");

    const coBtn = $("#btnCarryoverTasks");
    if (coBtn) {
      if (carryover && carryover.count > 0) {
        coBtn.textContent = `${carryover.source_date.slice(5)} 미완료 ${carryover.count}건 가져오기`;
        coBtn.classList.remove("hidden");
      } else {
        coBtn.classList.add("hidden");
      }
    }

    renderTodayTasks();
    renderOfflineChips();
  }

  function renderTodayTasks() {
    const wrap = $("#todayTaskList");
    const stats = $("#todayTaskStats");
    if (!wrap) return;
    const list = state.reflection.today_tasks || [];
    const doneCount = list.filter((t) => t.done).length;
    if (stats) {
      stats.textContent = list.length ? `${doneCount}/${list.length} 완료` : "";
    }
    if (!list.length) {
      wrap.innerHTML = '<span class="card-sub">오늘 꼭 마칠 핵심 할 일을 2~3개 적어두면 업무일지·메일에도 함께 정리됩니다.</span>';
      return;
    }
    wrap.innerHTML = list.map((t, idx) => `
      <div class="task-item ${t.done ? "done" : ""}">
        <label>
          <input type="checkbox" class="chk-today-task" data-idx="${idx}" ${t.done ? "checked" : ""}>
          <span>${esc(t.text)}</span>
        </label>
        <button type="button" class="btn-link-xs btn-del-task" data-idx="${idx}" aria-label="삭제">×</button>
      </div>
    `).join("");

    $$(".chk-today-task").forEach((chk) => {
      chk.addEventListener("change", async () => {
        const i = Number(chk.dataset.idx);
        if (state.reflection.today_tasks[i]) {
          state.reflection.today_tasks[i].done = chk.checked;
          renderTodayTasks();
          await persistTodayTasks();
        }
      });
    });

    $$(".btn-del-task").forEach((btn) => {
      btn.addEventListener("click", async () => {
        state.reflection.today_tasks.splice(Number(btn.dataset.idx), 1);
        renderTodayTasks();
        await persistTodayTasks();
      });
    });
  }

  async function persistTodayTasks() {
    try {
      const res = await api(`/api/reflection/${encodeURIComponent(state.date)}/tasks`, {
        method: "PUT",
        body: JSON.stringify({ tasks: state.reflection.today_tasks || [] }),
      });
      if (res.reflection?.today_tasks) {
        state.reflection.today_tasks = res.reflection.today_tasks;
        renderTodayTasks();
      }
    } catch (err) {
      showToast(err.message, true);
    }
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
        markReflectionDirty();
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
    state.reflectionDirty = false;
    renderReflection(res.reflection);
    showToast("오늘의 셀프 회고를 저장했습니다.");
    await loadReport();
    await refreshStatus();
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
      col.addEventListener("dblclick", () => {
        if (h.active_sec > 0) jumpToHourTimeline(h.hour);
      });
      ribbon.appendChild(col);
    });

    const target = hourly.find((h) => h.hour === defaultSelected) || hourly[9];
    if (target) updateRibbonInspector(target);
  }

  function jumpToHourTimeline(hour) {
    state.timelineHourFilter = Number(hour);
    switchView("timeline");
    renderTimeline(state.report?.timeline || []);
  }

  function updateRibbonInspector(h) {
    $("#inspHour").textContent = `${String(h.hour).padStart(2, "0")}:00 ~ ${String((h.hour + 1) % 24).padStart(2, "0")}:00`;
    const jumpBtn = $("#btnInspectHourTimeline");
    if (!h.active_sec) {
      $("#inspText").textContent = "이 시간대에는 기록된 PC 작업이 없습니다.";
      if (jumpBtn) jumpBtn.classList.add("hidden");
      return;
    }
    if (jumpBtn) {
      jumpBtn.dataset.hour = String(h.hour);
      jumpBtn.classList.remove("hidden");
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

  function renderTagBars(tags) {
    const wrap = $("#tagList");
    if (!tags || !tags.length) {
      wrap.innerHTML = '<div class="empty-state">매칭된 #프로젝트 태그 기록이 없습니다. [목표 · 설정 → 분류 · #태그]에서 프로젝트 키워드를 등록해 보세요.</div>';
      return;
    }
    wrap.innerHTML = tags.map((t) => {
      const topTxt = (t.top_items || []).map((i) => i.title).join(", ");
      return `
        <div class="bar-row">
          <div class="bar-row-top">
            <span class="bar-name">
              <span class="legend-swatch" style="background:${esc(t.color)}"></span>
              #${esc(t.tag)}
            </span>
            <span class="bar-val mono">${esc(t.duration_text)} <span>(${t.percent}%)</span></span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${Math.max(3, t.percent)}%;background:${esc(t.color)}"></div>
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

  function renderInterruptionDrivers(drivers, totalCount) {
    const list = $("#interruptionDriversList");
    const wrap = $("#interruptionDriversWrap");
    if (!list || !wrap) return;
    if (!drivers || !drivers.length) {
      list.innerHTML = '<div class="empty-state">핵심 업무 흐름을 끊은 주요 전환 요인이 아직 없어요.</div>';
      return;
    }
    list.innerHTML = drivers.map((d, idx) => {
      const bounceBadge = d.bounce_count > 0
        ? `<span class="bounce-pill" title="잠깐 확인 후 핵심 업무로 바로 복귀한 횟수">복귀 ${d.bounce_count}회</span>`
        : "";
      return `
        <div class="interruption-item" style="border-left-color:${esc(d.color || "#F59E0B")}">
          <div class="interruption-left">
            <span class="interruption-rank mono">${idx + 1}</span>
            <span class="interruption-name" title="${esc(d.label)}">${esc(d.label)}</span>
            <span class="cat-chip">${esc(d.category)}</span>
          </div>
          <div class="interruption-meta mono">
            <strong>${d.count}회</strong>
            <span>평균 ${esc(d.avg_stay_text)}</span>
            ${bounceBadge}
          </div>
        </div>
      `;
    }).join("");
  }

  function renderWebServices(services, webTotalText, webTotalSec, totalActiveSec) {
    const summaryEl = $("#webServiceSummary");
    const wrap = $("#webServiceList");
    if (!wrap) return;
    if (!services || !services.length) {
      if (summaryEl) summaryEl.textContent = "브라우저 활동이 기록되면 웹 서비스별 사용 비중이 자동 집계됩니다.";
      wrap.innerHTML = '<div class="empty-state">아직 기록된 브라우저 웹 서비스 내역이 없습니다.</div>';
      return;
    }
    const sharePct = totalActiveSec > 0 ? Math.round((webTotalSec / totalActiveSec) * 1000) / 10 : 0;
    if (summaryEl) {
      summaryEl.textContent = `브라우저 총 ${webTotalText || "0분"} (전체 PC 활동의 ${sharePct}%) · 상위 ${services.length}개 웹 서비스`;
    }
    wrap.innerHTML = services.map((s) => {
      const topTxt = (s.top_items || []).map((i) => i.title).join(", ");
      return `
        <div class="bar-row">
          <div class="bar-row-top">
            <span class="bar-name">
              <span class="legend-swatch" style="background:${esc(s.color)}"></span>
              ${esc(s.service)} <span class="cat-chip">${esc(s.category)}</span>
            </span>
            <span class="bar-val mono">${esc(s.duration_text)} <span>(웹 ${s.percent_of_web}%)</span></span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${Math.max(3, s.percent_of_web)}%;background:${esc(s.color)}"></div>
          </div>
          ${topTxt ? `<div class="bar-sub">${esc(topTxt)}</div>` : ""}
        </div>
      `;
    }).join("");
  }

  function fmtFocusDuration(sec) {
    const s = Math.max(0, Number(sec || 0));
    const m = Math.floor(s / 60);
    const rem = s % 60;
    if (m >= 60) {
      const h = Math.floor(m / 60);
      const rm = m % 60;
      return rm > 0 ? `${h}시간 ${rm}분` : `${h}시간`;
    }
    if (m > 0) return rem > 0 ? `${m}분 ${rem}초` : `${m}분`;
    return `${s}초`;
  }

  function renderFocusHistory(sessions, summary) {
    const sum = summary || {
      total_count: (sessions || []).length,
      completed_count: 0,
      completion_rate_pct: 0,
      total_actual_text: "0분",
      total_distractions: 0,
    };
    $("#focusStatCount").textContent = `${sum.total_count}회`;
    $("#focusStatRate").textContent = `${sum.completion_rate_pct}%`;
    $("#focusStatTotal").textContent = sum.total_actual_text || "0분";
    $("#focusStatDistract").textContent = `${sum.total_distractions}회`;

    const wrap = $("#focusHistoryList");
    if (!sessions || !sessions.length) {
      wrap.innerHTML = '<div class="empty-state">아직 기록된 집중 세션이 없습니다. 상단이나 오른쪽 버튼으로 25분·50분 딥워크를 시작해 보세요.</div>';
      return;
    }
    const fmtFocusClock = (raw) => {
      const s = String(raw || "").trim();
      if (!s) return "-";
      const m = s.match(/(\d{2}:\d{2})/);
      return m ? m[1] : s.slice(0, 5);
    };
    wrap.innerHTML = sessions.slice(0, 15).map((f) => {
      const isDone = Number(f.completed || 0) === 1;
      const badge = isDone
        ? '<span class="focus-badge done">완주</span>'
        : '<span class="focus-badge stopped">중도 종료</span>';
      const stTime = fmtFocusClock(f.started_at);
      const edTime = fmtFocusClock(f.ended_at);
      const datePrefix = state.scope === "weekly" && f.date_str ? `${f.date_str.slice(5)} ` : "";
      const distTxt = Number(f.distractions || 0) > 0 ? `방해 ${f.distractions}회` : "방해 없음";
      return `
        <div class="focus-hist-item">
          <div class="focus-hist-main">
            ${badge}
            <span class="focus-hist-label">${esc(f.label || "집중 세션")}</span>
            <span class="focus-hist-time mono">${esc(datePrefix)}${esc(stTime)} ~ ${esc(edTime)}</span>
          </div>
          <div class="focus-hist-right mono">
            <span><strong>${esc(fmtFocusDuration(f.actual_sec))}</strong> / 목표 ${f.planned_min}분</span>
            <span class="muted">${esc(distTxt)}</span>
            <button type="button" class="btn-danger-ghost btn-sm btn-del-focus" data-focus-id="${f.id}">삭제</button>
          </div>
        </div>
      `;
    }).join("");

    $$(".btn-del-focus").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/focus/${btn.dataset.focusId}`, { method: "DELETE" });
          showToast("집중 세션 기록 1건을 삭제했습니다.");
          await loadReport({ preserveDraft: true });
        } catch (err) {
          showToast(err.message, true);
        }
      });
    });
  }

  // --- Timeline & Batch Management ---
  function updateBatchBar() {
    const count = state.selectedSessionIds.size;
    const bar = $("#timelineBatchBar");
    bar.classList.toggle("hidden", count === 0);
    $("#batchCountLabel").textContent = `${count}건 선택됨`;
  }

  function sessionOverlapsHour(s, hour) {
    const startH = Number(String(s.start_time || "").slice(0, 2));
    const endH = Number(String(s.end_time || "").slice(0, 2));
    if (Number.isNaN(startH) || Number.isNaN(endH)) return true;
    if (startH <= endH) return hour >= startH && hour <= endH;
    return hour >= startH || hour <= endH;
  }

  function renderTimeline(timeline) {
    const body = $("#timelineBody");
    const q = ($("#timelineSearch").value || "").trim().toLowerCase();
    const catFilter = $("#timelineCatFilter").value;
    const showIdle = $("#chkShowIdle").checked;
    const hourFilter = state.timelineHourFilter;

    const hourPill = $("#timelineHourPill");
    if (hourPill) {
      if (hourFilter !== null && hourFilter !== undefined) {
        $("#timelineHourPillText").textContent = `${String(hourFilter).padStart(2, "0")}:00~${String((hourFilter + 1) % 24).padStart(2, "0")}:00`;
        hourPill.classList.remove("hidden");
      } else {
        hourPill.classList.add("hidden");
      }
    }

    const filtered = (timeline || []).filter((s) => {
      if (!showIdle && s.is_idle) return false;
      if (catFilter && s.category !== catFilter) return false;
      if (hourFilter !== null && hourFilter !== undefined && !sessionOverlapsHour(s, hourFilter)) return false;
      if (q) {
        const hay = `${s.app_display} ${s.app_name} ${s.work_item} ${s.window_title} ${s.category}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    $("#chkTimelineAll").checked = false;
    updateBatchBar();

    if (!filtered.length) {
      body.innerHTML = '<tr><td colspan="7" class="empty-state">조건에 맞는 기록이 없습니다.</td></tr>';
      return;
    }

    body.innerHTML = filtered.slice(0, 250).map((s) => {
      const durText = s.duration_sec >= 60
        ? `${Math.floor(s.duration_sec / 60)}분 ${s.duration_sec % 60}초`
        : `${s.duration_sec}초`;
      const checked = state.selectedSessionIds.has(s.id) ? "checked" : "";
      const reclassBtn = s.is_idle
        ? ""
        : `<button type="button" class="btn-secondary btn-sm btn-reclassify" data-app="${esc(s.app_name)}" data-title="${esc(s.work_item)}" data-cat="${esc(s.category)}">분류</button>`;
      const delBtn = `<button type="button" class="btn-danger-ghost btn-sm btn-del-session" data-id="${s.id}">삭제</button>`;
      return `
        <tr>
          <td><input type="checkbox" class="chk-session-row" data-id="${s.id}" ${checked} aria-label="선택"></td>
          <td class="mono">${esc(s.start_time)} ~ ${esc(s.end_time)}</td>
          <td class="mono">${esc(durText)}</td>
          <td><strong>${esc(s.app_display)}</strong></td>
          <td><span class="cat-chip">${esc(s.category)}</span></td>
          <td class="work-title-cell" title="${esc(s.window_title || s.work_item)}">${esc(s.work_item)}</td>
          <td><div class="row-actions">${reclassBtn}${delBtn}</div></td>
        </tr>
      `;
    }).join("");

    $$(".chk-session-row").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = Number(chk.dataset.id);
        if (chk.checked) state.selectedSessionIds.add(id);
        else state.selectedSessionIds.delete(id);
        updateBatchBar();
      });
    });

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

  // --- Worklog Draft Modal ---
  async function loadWorklogDraft(fmt = state.worklogFormat) {
    state.worklogFormat = fmt;
    $$("[data-wlfmt]").forEach((b) => b.classList.toggle("active", b.dataset.wlfmt === fmt));
    try {
      const data = await api(
        `/api/export/worklog?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}&format=${encodeURIComponent(fmt)}`
      );
      $("#worklogModalTitle").textContent = data.title || "업무일지 초안";
      $("#worklogContent").value = data.content || "";
      const printView = $("#worklogPrintView");
      if (printView) printView.textContent = data.content || "";
      state.worklogFilename = data.filename || "workpulse_worklog.txt";
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // --- Settings Load & Save ---
  async function loadSettings() {
    const data = await api("/api/settings");
    const s = data.settings;
    state.settings = s;

    // Theme & Auto-Update
    applyTheme(s.ui?.theme || "light");
    const chkAutoUpd = $("#chkAutoUpdate");
    if (chkAutoUpd) chkAutoUpd.checked = Boolean(s.updates?.auto_install ?? true);

    // Goals
    $("#goalFocusMin").value = s.goals?.daily_focus_goal_min ?? 240;
    $("#goalCorePct").value = s.goals?.core_ratio_goal_pct ?? 65;
    populateCoreCategoryChecks(true);

    // Nudges
    const n = s.nudges || {};
    $("#chkNudgeLastWork").checked = Boolean(n.last_work_brief_notify ?? true);
    $("#chkNudgeMorning").checked = Boolean(n.morning_brief_notify ?? true);
    $("#chkNudgeIdleReturn").checked = Boolean(n.idle_return_enabled ?? true);
    $("#nudgeIdleMin").value = n.idle_return_min_minutes ?? 15;
    $("#chkNudgePreMail").checked = Boolean(n.pre_mail_reminder_enabled ?? true);
    $("#nudgePreMailMin").value = n.pre_mail_reminder_minutes ?? 15;
    $("#chkNudgeBreak").checked = Boolean(n.break_reminder_enabled ?? true);
    $("#nudgeBreakMin").value = n.break_interval_minutes ?? 75;
    $("#chkNudgeFocus").checked = Boolean(n.focus_distraction_enabled ?? true);
    $("#nudgeFocusSec").value = n.focus_distraction_seconds ?? 60;

    // Profile & Tracking & Privacy
    $("#profName").value = s.profile?.user_name || "";
    $("#profDept").value = s.profile?.department || "";
    $("#trackIdleMin").value = Math.max(1, Math.round((s.tracking?.idle_threshold_sec || 180) / 60));
    $("#trackPollSec").value = s.tracking?.poll_interval_sec || 2;
    $("#chkAutoStart").checked = Boolean(s.tracking?.auto_start);
    $("#chkRecordTitles").checked = Boolean(s.tracking?.record_window_titles ?? true);

    $("#chkMaskPii").checked = Boolean(s.privacy?.mask_pii_in_titles ?? true);
    $("#privRetentionDays").value = String(s.privacy?.retention_days ?? 0);
    $("#privApps").value = (s.privacy?.excluded_apps || []).join("\n");
    $("#privKeywords").value = (s.privacy?.excluded_keywords || []).join("\n");
    const maskKwEl = $("#privMaskKeywords");
    if (maskKwEl) maskKwEl.value = (s.privacy?.mask_only_keywords || []).join("\n");

    // AI (Opt-in Ollama)
    const ai = s.ai || {};
    $("#chkAiEnabled").checked = Boolean(ai.enabled);
    $("#aiEndpoint").value = ai.endpoint || "http://127.0.0.1:11434";
    $("#aiModel").value = ai.model || "";
    $("#btnRunLocalAi").classList.toggle("hidden", !ai.enabled);

    // Schedule & Mail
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
    if (adv) adv.open = presetKey === "custom";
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

  // --- Custom Rules, Custom Categories & Project Tags ---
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

  async function loadTagsConfig() {
    try {
      const data = await api("/api/tags");
      state.tags = data.tags || [];
      const wrap = $("#tagsConfigList");
      if (!state.tags.length) {
        wrap.innerHTML = '<div class="empty-state">등록된 #프로젝트 태그가 없습니다. 예: #2026예산 + 키워드 "예산"</div>';
        return;
      }
      wrap.innerHTML = state.tags.map((t) => `
        <div class="rule-item">
          <div>
            <span class="cat-chip"><span class="cat-dot" style="background:${esc(t.color)}"></span>#${esc(t.tag_name)}</span>
            <span class="muted" style="margin-left:6px;font-size:12px;">${t.match_type === "app" ? "프로그램" : "창 키워드"}:</span>
            <strong class="mono" style="margin-left:4px;">${esc(t.pattern)}</strong>
          </div>
          <button type="button" class="btn-danger-ghost btn-sm btn-del-tag" data-id="${t.id}">삭제</button>
        </div>
      `).join("");

      $$(".btn-del-tag").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await api(`/api/tags/${btn.dataset.id}`, { method: "DELETE" });
          showToast("프로젝트 태그를 삭제했습니다.");
          loadTagsConfig();
          loadReport();
        });
      });
    } catch (err) {
      console.error(err);
    }
  }

  function renderCustomCategoriesList() {
    const wrap = $("#customCategoriesList");
    if (!wrap) return;
    const customs = (state.categories || []).filter((c) => c.is_custom);
    if (!customs.length) {
      wrap.innerHTML = '<div class="empty-state">추가한 사용자 정의 카테고리가 아직 없습니다.</div>';
      return;
    }
    wrap.innerHTML = customs.map((c) => `
      <div class="rule-item">
        <div>
          <span class="cat-chip"><span class="cat-dot" style="background:${esc(c.color)}"></span>${esc(c.id)}</span>
          ${c.desc ? `<span class="muted" style="margin-left:8px;font-size:12px;">${esc(c.desc)}</span>` : ""}
        </div>
        <button type="button" class="btn-danger-ghost btn-sm btn-del-cat" data-name="${esc(c.id)}">삭제</button>
      </div>
    `).join("");

    $$(".btn-del-cat").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/categories/${encodeURIComponent(btn.dataset.name)}`, { method: "DELETE" });
        showToast("사용자 정의 카테고리를 삭제했습니다.");
        await refreshStatus();
      });
    });
  }

  function splitList(text) {
    return (text || "").split(/[\n,]/).map((s) => s.trim()).filter(Boolean);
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

  // Theme toggles
  $("#btnThemeToggle").addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    saveThemePref(cur);
  });
  $$("[data-theme-opt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      saveThemePref(btn.dataset.themeOpt);
      showToast("화면 테마를 변경했습니다.");
    });
  });

  // Scope & Date navigation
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
    state.timelineHourFilter = null;
    state.reflectionDirty = false;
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

  // Monthly Navigation
  $("#btnPrevMonth").addEventListener("click", () => {
    if (state.month) {
      state.month = shiftMonth(state.month, -1);
      loadMonthly();
    }
  });
  $("#btnNextMonth").addEventListener("click", () => {
    if (state.month) {
      state.month = shiftMonth(state.month, 1);
      loadMonthly();
    }
  });
  $("#btnThisMonth").addEventListener("click", () => {
    if (state.today) {
      state.month = state.today.slice(0, 7);
      loadMonthly();
    }
  });
  $("#btnPrintMonthReport").addEventListener("click", () => {
    const m = state.month || (state.today ? state.today.slice(0, 7) : "");
    window.open(`/api/export/report-html?scope=monthly&month=${encodeURIComponent(m)}`, "_blank", "noopener");
  });

  // --- Wave 3: Calendar Diary Feed Mode & Full Reflection Keyword Search ---
  function setTrendsMode(mode) {
    state.trendsMode = mode === "feed" ? "feed" : "calendar";
    const isFeed = state.trendsMode === "feed";
    $("#btnTrendsModeCal").classList.toggle("active", !isFeed);
    $("#btnTrendsModeFeed").classList.toggle("active", isFeed);
    $("#diaryFeedPane").classList.toggle("hidden", !isFeed);
    $("#trendsCalendarGridWrap").classList.toggle("hidden", isFeed);
    $("#trendsBottomWrap").classList.toggle("hidden", isFeed);
    if (isFeed) loadDiaryFeed();
  }

  let diarySearchTimer = null;
  async function loadDiaryFeed(queryOverride = null) {
    const q = queryOverride !== null ? queryOverride : ($("#diarySearchInput")?.value || "").trim();
    const clearBtn = $("#btnDiarySearchClear");
    if (clearBtn) clearBtn.classList.toggle("hidden", !q);
    try {
      const res = await api(`/api/reflections/search?q=${encodeURIComponent(q)}&limit=80`);
      const items = res.items || [];
      $("#diaryFeedTitle").textContent = q ? `"${q}" 회고 · 일기 검색 결과` : "일기장 모아보기";
      $("#diaryFeedMeta").textContent = q
        ? `키워드 "${q}"와 일치하는 과거 기록 ${items.length}건을 찾았습니다.`
        : `저장된 전체 과거 일기 · 회고 기록 ${items.length}건 (최신순)`;
      renderDiaryFeed(items, q);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  const FEED_MOOD_LABELS = { 1: "1 지침", 2: "2 버거움", 3: "3 무난", 4: "4 만족", 5: "5 최고" };
  function renderDiaryFeed(items, query = "") {
    const wrap = $("#diaryFeedList");
    if (!items || !items.length) {
      wrap.innerHTML = query
        ? `<div class="empty-state">"${esc(query)}"에 일치하는 일기·회고 기록이 없습니다.</div>`
        : '<div class="empty-state">아직 작성된 일기·회고 기록이 없습니다. 오늘의 셀프 회고나 달력에서 첫 일기를 남겨보세요.</div>';
      return;
    }
    wrap.innerHTML = items.map((r) => {
      const moodBadge = r.mood
        ? `<span class="cal-mood">${esc(FEED_MOOD_LABELS[r.mood] || `${r.mood}점`)}</span>`
        : "";
      const workPill = r.total_work_sec > 0
        ? `<span class="cal-stat-pill mono">총 ${esc(r.total_work_text)}</span>`
        : "";
      const tasks = r.today_tasks || [];
      const doneCnt = tasks.filter((t) => t.done).length;
      const tasksChip = tasks.length
        ? `<span class="cat-chip">할 일 ${doneCnt}/${tasks.length} 완료</span>`
        : "";
      const offChips = (r.offline_activities || []).map(
        (o) => `<span class="cat-chip">${esc(o.kind || "업무")} · ${esc(o.title || "")} (${o.minutes}분)</span>`
      ).join("");
      const bodyHtml = r.done_well
        ? `<div class="diary-feed-body">${esc(r.done_well)}</div>`
        : '<div class="card-sub">작성된 한 줄 일기가 없습니다.</div>';
      const nextHtml = r.tomorrow_first
        ? `<div class="diary-feed-next">다음 날 먼저 할 일: ${esc(r.tomorrow_first)}</div>`
        : "";
      const taskPreview = tasks.length
        ? `<div class="diary-feed-tags">${tasksChip}${tasks.slice(0, 4).map((t) => `<span class="cat-chip">${t.done ? "✓" : "□"} ${esc(t.text)}</span>`).join("")}</div>`
        : "";
      const offPreview = offChips ? `<div class="diary-feed-tags">${offChips}</div>` : "";
      return `
        <div class="diary-feed-card">
          <div class="diary-feed-head">
            <span class="diary-feed-date mono">${esc(r.date_str)}</span>
            <div class="row-actions">${workPill}${moodBadge}</div>
          </div>
          ${bodyHtml}
          ${nextHtml}
          ${taskPreview}
          ${offPreview}
          <div class="diary-feed-foot">
            <button type="button" class="btn-soft-sm btn-feed-open-cal" data-date="${esc(r.date_str)}">달력에서 편집</button>
            <button type="button" class="btn-link-xs btn-feed-open-day" data-date="${esc(r.date_str)}">이날 대시보드 →</button>
          </div>
        </div>
      `;
    }).join("");

    $$(".btn-feed-open-cal").forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = btn.dataset.date;
        if (!d) return;
        state.month = d.slice(0, 7);
        state.selectedMonthDay = d;
        setTrendsMode("calendar");
        loadMonthly();
      });
    });
    $$(".btn-feed-open-day").forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = btn.dataset.date;
        if (!d) return;
        state.scope = "daily";
        $$(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.scope === "daily"));
        setDateAndReload(d);
        switchView("overview");
      });
    });
  }

  $("#btnTrendsModeCal").addEventListener("click", () => setTrendsMode("calendar"));
  $("#btnTrendsModeFeed").addEventListener("click", () => setTrendsMode("feed"));
  $("#diarySearchInput").addEventListener("input", () => {
    const q = ($("#diarySearchInput").value || "").trim();
    if (q && state.trendsMode !== "feed") {
      setTrendsMode("feed");
    }
    clearTimeout(diarySearchTimer);
    diarySearchTimer = setTimeout(() => loadDiaryFeed(q), 220);
  });
  $("#btnDiarySearchClear").addEventListener("click", () => {
    $("#diarySearchInput").value = "";
    loadDiaryFeed("");
  });

  $("#btnJumpToDay").addEventListener("click", (e) => {
    const d = e.currentTarget.dataset.date;
    if (!d) return;
    state.scope = "daily";
    $$(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.scope === "daily"));
    setDateAndReload(d);
    switchView("overview");
  });

  // Worklog Draft Modal
  $("#btnOpenWorklog").addEventListener("click", async () => {
    $("#worklogModal").classList.remove("hidden");
    await loadWorklogDraft(state.worklogFormat);
  });
  $$("[data-wlfmt]").forEach((btn) => {
    btn.addEventListener("click", () => loadWorklogDraft(btn.dataset.wlfmt));
  });
  $("#btnWorklogClose").addEventListener("click", () => $("#worklogModal").classList.add("hidden"));
  $("#btnWorklogCopy").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("#worklogContent").value);
      showToast("업무일지 초안을 클립보드에 복사했습니다.");
    } catch {
      $("#worklogContent").select();
      document.execCommand("copy");
      showToast("업무일지 초안을 복사했습니다.");
    }
  });
  $("#btnWorklogDownload").addEventListener("click", () => {
    const blob = new Blob([$("#worklogContent").value], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = state.worklogFilename;
    a.click();
    URL.revokeObjectURL(url);
  });
  $("#btnWorklogPrint").addEventListener("click", () => {
    const printView = $("#worklogPrintView");
    if (printView) printView.textContent = $("#worklogContent").value;
    window.print();
  });
  $("#worklogContent").addEventListener("input", () => {
    const printView = $("#worklogPrintView");
    if (printView) printView.textContent = $("#worklogContent").value;
  });

  // Modal backdrop click close (Escape key handled centrally by closeAllModals)
  ["#ruleModal", "#focusModal", "#worklogModal"].forEach((sel) => {
    const backdrop = $(sel);
    backdrop?.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.classList.add("hidden");
    });
  });

  // 24h ribbon -> timeline hour filter jump
  $("#btnInspectHourTimeline")?.addEventListener("click", (e) => {
    const h = e.currentTarget.dataset.hour;
    if (h !== undefined && h !== "") jumpToHourTimeline(Number(h));
  });
  $("#btnClearHourFilter")?.addEventListener("click", () => {
    state.timelineHourFilter = null;
    renderTimeline(state.report?.timeline || []);
  });

  $("#btnPrintReport").addEventListener("click", () => {
    window.open(
      `/api/export/report-html?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`,
      "_blank",
      "noopener"
    );
  });

  $("#btnExportCsv").addEventListener("click", () => {
    window.location.href = `/api/export/csv?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`;
  });

  // Tracking Toggle & Timed Pause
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

  $$("[data-pause-min]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const mins = Number(btn.dataset.pauseMin) || 30;
      try {
        const res = await api("/api/tracking/toggle", {
          method: "POST",
          body: JSON.stringify({ paused: true, duration_min: mins }),
        });
        state.paused = res.paused;
        renderLive(res.live, res.paused);
        showToast(`${mins}분 동안 기록을 멈췄습니다. 시간이 지나면 자동 재개됩니다.`);
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });

  // Focus Session Controls
  async function startFocus(minutes, label = "") {
    try {
      const res = await api("/api/focus/start", {
        method: "POST",
        body: JSON.stringify({ minutes, label }),
      });
      state.focus = res.focus;
      renderFocusWidget(res.focus);
      showToast(`${minutes}분 집중 세션을 시작했어요!`);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  $$("[data-focus-min]").forEach((btn) => {
    btn.addEventListener("click", () => startFocus(Number(btn.dataset.focusMin) || 25));
  });
  $("#btnOpenFocusCustom").addEventListener("click", () => $("#focusModal").classList.remove("hidden"));
  $("#btnStartFocusFromHistory").addEventListener("click", () => $("#focusModal").classList.remove("hidden"));
  $("#btnFocusModalCancel").addEventListener("click", () => $("#focusModal").classList.add("hidden"));
  $("#btnFocusModalStart").addEventListener("click", async () => {
    const mins = Math.max(5, Math.min(180, Number($("#focusMinutesInput").value) || 25));
    const lbl = $("#focusLabelInput").value.trim();
    $("#focusModal").classList.add("hidden");
    await startFocus(mins, lbl);
  });
  $("#btnStopFocus").addEventListener("click", async () => {
    try {
      const res = await api("/api/focus/stop", { method: "POST", body: JSON.stringify({ completed: false }) });
      state.focus = res.focus;
      renderFocusWidget(res.focus);
      showToast("집중 세션을 마쳤습니다.");
      await loadReport({ preserveDraft: true });
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Morning Brief Checkbox
  $("#chkMorningBriefDone").addEventListener("change", async (e) => {
    if (!state.morningBrief) return;
    const done = e.target.checked;
    try {
      await api(`/api/reflection/${encodeURIComponent(state.morningBrief.source_date)}/next-action-done`, {
        method: "POST",
        body: JSON.stringify({ done }),
      });
      state.morningBrief.done = done;
      e.target.closest(".morning-check").classList.toggle("done", done);
      showToast(done ? "오늘 첫 할 일을 완료 체크했어요!" : "완료 체크를 해제했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Idle Return Prompt Actions
  async function convertIdleReturn(kind, title = "") {
    if (!state.activeIdleReturn) return;
    try {
      await api(`/api/idle-return/${encodeURIComponent(state.activeIdleReturn.id)}/convert`, {
        method: "POST",
        body: JSON.stringify({ kind, title, minutes: state.activeIdleReturn.minutes }),
      });
      $("#idleCustomTitle").value = "";
      showToast(`오프라인 업무(${kind} ${state.activeIdleReturn.minutes}분)로 바로 반영했어요.`);
      await refreshStatus();
      await loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  $$(".btn-idle-quick").forEach((btn) => {
    btn.addEventListener("click", () => convertIdleReturn(btn.dataset.kind, `${btn.dataset.kind}`));
  });
  $("#btnIdleConvertCustom").addEventListener("click", () => {
    const t = $("#idleCustomTitle").value.trim() || "오프라인 업무";
    convertIdleReturn("오프라인 업무", t);
  });
  $("#btnIdleDismiss").addEventListener("click", async () => {
    if (!state.activeIdleReturn) return;
    await api(`/api/idle-return/${encodeURIComponent(state.activeIdleReturn.id)}/dismiss`, { method: "POST" });
    await refreshStatus();
  });

  // Break Alert & Pre-mail Reflection Reminder
  $("#btnAckBreak").addEventListener("click", async () => {
    await api("/api/wellness/ack-break", { method: "POST" });
    showToast("잠깐의 휴식이 집중력을 지켜줍니다!");
    await refreshStatus();
  });
  $("#btnJumpToReflection").addEventListener("click", () => {
    switchView("overview");
    $("#reflectionCard")?.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => $("#refDoneWell")?.focus(), 350);
  });
  $("#btnDismissReminder").addEventListener("click", async () => {
    await api("/api/nudges/dismiss-reminder", { method: "POST" });
    $("#reflectionReminderBanner").classList.add("hidden");
  });

  // Local AI Review Trigger
  $("#btnRunLocalAi").addEventListener("click", async () => {
    const btn = $("#btnRunLocalAi");
    btn.disabled = true;
    btn.textContent = "로컬 AI 분석 중…";
    try {
      const res = await api("/api/ai/review", {
        method: "POST",
        body: JSON.stringify({ date: state.date, scope: state.scope }),
      });
      $("#aiReviewBox").classList.remove("hidden");
      $("#aiReviewModel").textContent = `${res.model} · ${res.generated_at.slice(11, 16)}`;
      $("#aiReviewBody").textContent = res.review;
      showToast("로컬 Ollama 심층 회고 요약을 생성했습니다.");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "로컬 AI 심층 회고";
    }
  });

  // Reflection & 1-click offline presets
  $$("#moodRow .mood-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const m = Number(btn.dataset.mood);
      state.reflection.mood = state.reflection.mood === m ? 0 : m;
      $$("#moodRow .mood-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.mood) === state.reflection.mood));
      markReflectionDirty();
    });
  });
  $("#refDoneWell").addEventListener("input", markReflectionDirty);
  $("#refTomorrowFirst").addEventListener("input", markReflectionDirty);

  // Calendar inline diary mood, offline activities & save
  $$("#calMoodRow .cal-mood-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const m = Number(btn.dataset.calMood);
      state.calDiaryMood = state.calDiaryMood === m ? 0 : m;
      $$("#calMoodRow .cal-mood-btn").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.calMood) === state.calDiaryMood);
      });
    });
  });

  $("#btnCalAddOffline")?.addEventListener("click", () => {
    if (!state.selectedMonthDayObj) return;
    const title = $("#calOffTitle").value.trim();
    const minutes = Math.max(1, Number($("#calOffMinutes").value) || 0);
    const kind = $("#calOffKind").value;
    if (!title) {
      showToast("오프라인 업무 내용을 입력해 주세요.", true);
      return;
    }
    state.calDiaryOffline.push({ kind, title, minutes });
    $("#calOffTitle").value = "";
    renderCalOfflineChips();
  });

  $("#btnCalSaveDiary").addEventListener("click", async () => {
    const d = state.selectedMonthDayObj;
    if (!d) return;
    try {
      await api(`/api/reflection/${encodeURIComponent(d.date_str)}`, {
        method: "PUT",
        body: JSON.stringify({
          mood: state.calDiaryMood,
          done_well: $("#calDoneWell").value.trim(),
          tomorrow_first: $("#calTomorrowFirst").value.trim(),
          offline_activities: state.calDiaryOffline || [],
        }),
      });
      showToast(`${d.date_str} 일기·회고를 저장했습니다.`);
      await loadMonthly();
      if (state.date === d.date_str) {
        await loadReport();
      }
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $$(".quick-chip[data-min]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.reflection.offline_activities.push({
        kind: btn.dataset.kind,
        title: btn.dataset.title,
        minutes: Number(btn.dataset.min) || 30,
      });
      markReflectionDirty();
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
    markReflectionDirty();
    renderOfflineChips();
  });

  $("#btnSaveReflection").addEventListener("click", () => {
    saveReflectionNow().catch((err) => showToast(err.message, true));
  });

  // Mail actions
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
  $("#btnSaveMail").addEventListener("click", () => saveMailSettings().catch((err) => showToast(err.message, true)));
  $$(".preset-btn").forEach((btn) => btn.addEventListener("click", () => selectSmtpPreset(btn.dataset.preset, true)));
  $$(".day-pill").forEach((btn) => btn.addEventListener("click", () => btn.classList.toggle("active")));
  $("#schedScope").addEventListener("change", () => loadEmailPreview());
  $("#btnRefreshPreview").addEventListener("click", () => loadEmailPreview());

  // Timeline filters & batch actions
  $("#timelineSearch").addEventListener("input", () => renderTimeline(state.report?.timeline || []));
  $("#timelineCatFilter").addEventListener("change", () => renderTimeline(state.report?.timeline || []));
  $("#chkShowIdle").addEventListener("change", () => renderTimeline(state.report?.timeline || []));

  $("#chkTimelineAll").addEventListener("change", (e) => {
    const checked = e.target.checked;
    $$(".chk-session-row").forEach((chk) => {
      chk.checked = checked;
      const id = Number(chk.dataset.id);
      if (checked) state.selectedSessionIds.add(id);
      else state.selectedSessionIds.delete(id);
    });
    updateBatchBar();
  });

  $("#btnBatchClearSel").addEventListener("click", () => {
    state.selectedSessionIds.clear();
    $$(".chk-session-row").forEach((c) => (c.checked = false));
    $("#chkTimelineAll").checked = false;
    updateBatchBar();
  });

  $("#btnBatchReclassify").addEventListener("click", async () => {
    const ids = Array.from(state.selectedSessionIds);
    const category = $("#batchCategorySelect").value;
    if (!ids.length || !category) return;
    try {
      const res = await api("/api/sessions/batch-category", {
        method: "POST",
        body: JSON.stringify({ ids, category }),
      });
      showToast(`${res.updated}건의 분류를 「${category}」로 변경했습니다.`);
      await loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnBatchDelete").addEventListener("click", async () => {
    const ids = Array.from(state.selectedSessionIds);
    if (!ids.length) return;
    if (!confirm(`선택한 기록 ${ids.length}건을 삭제할까요?`)) return;
    try {
      const res = await api("/api/sessions/batch-delete", {
        method: "POST",
        body: JSON.stringify({ ids }),
      });
      showToast(`선택한 기록 ${res.deleted}건을 삭제했습니다.`);
      await loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnClearDate").addEventListener("click", async () => {
    if (!confirm(`${state.date} 날짜의 PC 기록을 모두 삭제할까요? 되돌릴 수 없습니다.`)) return;
    await api(`/api/sessions/${encodeURIComponent(state.date)}`, { method: "DELETE" });
    showToast(`${state.date} 기록을 삭제했습니다.`);
    loadReport();
  });

  // Settings Save Handlers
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

  $("#btnJumpLastWork").addEventListener("click", (e) => {
    const d = e.currentTarget.dataset.date;
    if (!d) return;
    state.scope = "daily";
    $$(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.scope === "daily"));
    setDateAndReload(d);
    switchView("overview");
  });

  $("#btnDismissLastWork").addEventListener("click", async () => {
    try {
      await api("/api/nudges/dismiss-last-work", {
        method: "POST",
        body: JSON.stringify({ date: state.date }),
      });
      $("#lastWorkBanner").classList.add("hidden");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnSaveNudges").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          nudges: {
            last_work_brief_notify: $("#chkNudgeLastWork").checked,
            morning_brief_notify: $("#chkNudgeMorning").checked,
            idle_return_enabled: $("#chkNudgeIdleReturn").checked,
            idle_return_min_minutes: Math.max(5, Number($("#nudgeIdleMin").value) || 15),
            pre_mail_reminder_enabled: $("#chkNudgePreMail").checked,
            pre_mail_reminder_minutes: Math.max(5, Number($("#nudgePreMailMin").value) || 15),
            break_reminder_enabled: $("#chkNudgeBreak").checked,
            break_interval_minutes: Math.max(20, Number($("#nudgeBreakMin").value) || 75),
            focus_distraction_enabled: $("#chkNudgeFocus").checked,
            focus_distraction_seconds: Math.max(15, Number($("#nudgeFocusSec").value) || 60),
          },
        }),
      });
      showToast("알림 · 웰빙 넛지 설정을 저장했습니다.");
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
            retention_days: Number($("#privRetentionDays").value) || 0,
            excluded_apps: splitList($("#privApps").value),
            excluded_keywords: splitList($("#privKeywords").value),
            mask_only_keywords: splitList($("#privMaskKeywords")?.value || ""),
          },
        }),
      });
      showToast(res.autostart_message || "실행 · 개인정보 설정을 저장했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnPruneNow").addEventListener("click", async () => {
    const days = Number($("#privRetentionDays").value) || 0;
    if (days <= 0) {
      showToast("보관 주기를 90일/180일/365일 중 하나로 선택해 주세요.", true);
      return;
    }
    if (!confirm(`${days}일이 지난 기록의 상세 창 제목을 익명화할까요? (시간·유형 통계는 그대로 유지됩니다)`)) return;
    try {
      const res = await api("/api/privacy/prune", {
        method: "POST",
        body: JSON.stringify({ retention_days: days }),
      });
      showToast(`${res.pruned}건의 오래된 창 제목을 안전하게 정리했습니다.`);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Add Tag / Custom Category / Rule
  $("#btnAddTag").addEventListener("click", async () => {
    try {
      await api("/api/tags", {
        method: "POST",
        body: JSON.stringify({
          tag_name: $("#tagNameInput").value,
          match_type: $("#tagMatchType").value,
          pattern: $("#tagPatternInput").value,
          color: $("#tagColorInput").value,
        }),
      });
      $("#tagNameInput").value = "";
      $("#tagPatternInput").value = "";
      showToast("프로젝트 #태그 규칙을 추가했습니다.");
      await loadTagsConfig();
      await loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnAddCustomCat").addEventListener("click", async () => {
    try {
      await api("/api/categories", {
        method: "POST",
        body: JSON.stringify({
          name: $("#customCatName").value,
          description: $("#customCatDesc").value,
          color: $("#customCatColor").value,
        }),
      });
      $("#customCatName").value = "";
      $("#customCatDesc").value = "";
      showToast("새 업무 카테고리를 추가했습니다.");
      await refreshStatus();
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

  // Backup & Restore
  $("#btnExportBackup").addEventListener("click", () => {
    window.location.href = "/api/backup/export?include_secrets=false";
  });

  $("#inputRestoreBackup").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!confirm(`"${file.name}" 백업 파일로 현재 기록과 설정을 복원할까요? (기존 DB는 .bak으로 자동 보관됩니다)`)) return;
    try {
      const buf = await file.arrayBuffer();
      const res = await api("/api/backup/import", {
        method: "POST",
        rawBody: true,
        headers: { "Content-Type": "application/zip" },
        body: buf,
      });
      showToast(`백업 복원 완료 (${res.available_dates_count}일 기록 확인). 화면을 새로고침합니다.`);
      await refreshStatus();
      await loadSettings();
      await loadReport();
      await loadDbStats();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // DB Health Stats & VACUUM
  async function loadDbStats() {
    try {
      const res = await api("/api/system/db-stats");
      const st = res.stats || {};
      $("#dbStatSize").textContent = st.db_size_text || "-";
      $("#dbStatDays").textContent = `${st.total_days ?? 0}일`;
      $("#dbStatSessions").textContent = `${Number(st.total_sessions || 0).toLocaleString()}건`;
      $("#dbStatRefs").textContent = `${st.total_reflections ?? 0} / ${st.total_focus_sessions ?? 0}건`;
      $("#dbStatRange").textContent = st.oldest_date
        ? `보관 기간: ${st.oldest_date} ~ ${st.newest_date} (WAL ${st.wal_size_text || "0 B"})`
        : "아직 저장된 활동 기록이 없습니다.";
    } catch {
      // ignore
    }
  }

  $("#btnRefreshDbStats").addEventListener("click", async () => {
    await loadDbStats();
    showToast("데이터베이스 상태를 새로고침했습니다.");
  });

  $("#btnVacuumDb").addEventListener("click", async () => {
    const btn = $("#btnVacuumDb");
    btn.disabled = true;
    btn.textContent = "최적화 중…";
    try {
      const res = await api("/api/system/vacuum", { method: "POST" });
      await loadDbStats();
      showToast(`DB 최적화 완료 (${res.before_text} → ${res.after_text}, ${res.saved_text} 절약)`);
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "DB 최적화 (VACUUM)";
    }
  });

  // Local AI (Ollama) Settings
  $("#btnFetchOllamaModels").addEventListener("click", async () => {
    try {
      const ep = $("#aiEndpoint").value.trim() || "http://127.0.0.1:11434";
      const res = await api(`/api/ai/models?endpoint=${encodeURIComponent(ep)}`);
      const dl = $("#ollamaModelList");
      dl.innerHTML = (res.models || []).map((m) => `<option value="${esc(m)}"></option>`).join("");
      if (res.models?.length && !$("#aiModel").value) {
        $("#aiModel").value = res.models[0];
      }
      showToast(`로컬 Ollama 모델 ${res.models?.length || 0}개를 불러왔습니다.`);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnSaveAi").addEventListener("click", async () => {
    try {
      const enabled = $("#chkAiEnabled").checked;
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          ai: {
            enabled,
            provider: "ollama",
            endpoint: $("#aiEndpoint").value.trim() || "http://127.0.0.1:11434",
            model: $("#aiModel").value.trim(),
          },
        }),
      });
      $("#btnRunLocalAi").classList.toggle("hidden", !enabled);
      showToast("로컬 AI 설정을 저장했습니다.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Updates & Quit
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

  $("#chkAutoUpdate").addEventListener("change", async (e) => {
    const autoInstall = e.target.checked;
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ updates: { auto_install: autoInstall } }),
      });
      showToast(
        autoInstall
          ? "자동 업데이트를 켰습니다. 새 버전 출시 시 백그라운드에서 자동 설치됩니다."
          : "자동 업데이트를 껐습니다. 새 버전이 나오면 알림만 표시합니다."
      );
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btnCheckUpdate").addEventListener("click", checkUpdatesNow);
  $("#btnInstallUpdate").addEventListener("click", installUpdateNow);
  $("#btnBannerInstall").addEventListener("click", installUpdateNow);

  $("#btnQuitApp").addEventListener("click", async () => {
    if (!confirm("백그라운드 업무 기록과 회고 메일 예약을 모두 종료할까요?")) return;
    await api("/api/app/quit", { method: "POST" });
    showToast("워크펄스를 종료합니다…");
  });

  // --- Today Tasks Add & Carryover ---
  async function addTodayTaskFromInput() {
    const inp = $("#todayTaskInput");
    const txt = (inp?.value || "").trim();
    if (!txt) return;
    if (!Array.isArray(state.reflection.today_tasks)) state.reflection.today_tasks = [];
    state.reflection.today_tasks.push({ id: `t_${Date.now()}`, text: txt, done: false });
    inp.value = "";
    renderTodayTasks();
    await persistTodayTasks();
  }

  $("#btnAddTodayTask").addEventListener("click", addTodayTaskFromInput);
  $("#todayTaskInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addTodayTaskFromInput();
    }
  });
  $("#btnCarryoverTasks").addEventListener("click", async () => {
    try {
      const res = await api(`/api/reflection/${encodeURIComponent(state.date)}/carryover`, { method: "POST" });
      showToast(res.added > 0 ? `미완료 할 일 ${res.added}건을 오늘 목록으로 가져왔어요.` : "가져올 미완료 할 일이 없습니다.");
      await loadReport();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // --- Ctrl+K Quick Command Palette & Global Shortcuts ---
  let cmdActiveIdx = 0;
  function getCommandItems() {
    const isDark = document.documentElement.dataset.theme === "dark";
    return [
      { title: "오늘 돌아보기", sub: "화면 전환 · 단축키 1", keys: "overview 홈 대시보드", run: () => switchView("overview") },
      { title: "달력 · 일기록", sub: "화면 전환 · 단축키 2", keys: "calendar trends 달력 일기 월간", run: () => switchView("trends") },
      { title: "내 기록 · 타임라인", sub: "화면 전환 · 단축키 3", keys: "timeline 타임라인 로그", run: () => switchView("timeline") },
      { title: "메일 회고 받기", sub: "화면 전환 · 단축키 4", keys: "mail 이메일 예약", run: () => switchView("mail") },
      { title: "목표 · 환경설정", sub: "화면 전환 · 단축키 5", keys: "settings 설정 태그 백업", run: () => switchView("settings") },
      { title: "25분 집중 세션 시작", sub: "딥워크 포모도로 타이머", keys: "focus 집중 25 딥워크", run: () => startFocus(25) },
      { title: "50분 딥워크 시작", sub: "긴 집중 세션 타이머", keys: "focus 집중 50 딥워크", run: () => startFocus(50) },
      {
        title: "업무일지 초안 열기",
        sub: "한글·워드 텍스트 / Markdown 복사",
        keys: "worklog 업무일지 보고서 초안 복사",
        run: async () => {
          $("#worklogModal").classList.remove("hidden");
          await loadWorklogDraft(state.worklogFormat);
        },
      },
      {
        title: "오늘의 셀프 회고 적기",
        sub: "회고 카드로 바로 이동",
        keys: "reflection 회고 일기 메모",
        run: () => {
          switchView("overview");
          $("#reflectionCard")?.scrollIntoView({ behavior: "smooth", block: "center" });
          setTimeout(() => $("#refDoneWell")?.focus(), 250);
        },
      },
      {
        title: "브라우저 웹 서비스 분석 보기",
        sub: "웹 서비스별 사용 비중 탭 열기",
        keys: "web browser 웹 서비스 브라우저 사이트",
        run: () => {
          switchView("overview");
          const tab = $('[data-bktab="web"]');
          if (tab) tab.click();
          $("#bk-web")?.scrollIntoView({ behavior: "smooth", block: "center" });
        },
      },
      {
        title: "집중 세션 기록 · 통계 보기",
        sub: "딥워크 완주율과 세션 목록 확인",
        keys: "focus history 집중 세션 통계 완주",
        run: () => {
          switchView("overview");
          $("#focusHistoryCard")?.scrollIntoView({ behavior: "smooth", block: "center" });
        },
      },
      {
        title: "30분만 기록 일시정지",
        sub: "30분 후 자동 재개",
        keys: "pause 멈춤 일시정지 30",
        run: () => $('[data-pause-min="30"]')?.click(),
      },
      {
        title: isDark ? "라이트 모드로 전환" : "다크 모드로 전환",
        sub: "화면 테마 변경",
        keys: "theme dark light 다크 라이트 테마",
        run: () => saveThemePref(isDark ? "light" : "dark"),
      },
      {
        title: "오늘 날짜로 이동",
        sub: "단축키 T",
        keys: "today 오늘",
        run: () => { if (state.today) setDateAndReload(state.today); },
      },
      {
        title: "인쇄 / PDF 정식 리포트 열기",
        sub: "현재 기간 A4 인쇄·PDF 저장용 리포트",
        keys: "print pdf report 인쇄 리포트 보고서",
        run: () => {
          window.open(
            `/api/export/report-html?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`,
            "_blank",
            "noopener"
          );
        },
      },
      {
        title: "일기장 모아보기 · 전체 회고 검색",
        sub: "과거 일기·할 일·오프라인 업무 통합 검색",
        keys: "diary search feed 일기 회고 검색 모아보기",
        run: () => {
          switchView("trends");
          setTrendsMode("feed");
          setTimeout(() => $("#diarySearchInput")?.focus(), 200);
        },
      },
      {
        title: "CSV 기록 내보내기",
        sub: "현재 기간 활동 로그 다운로드",
        keys: "csv export 엑셀 내보내기",
        run: () => {
          window.location.href = `/api/export/csv?date=${encodeURIComponent(state.date)}&scope=${encodeURIComponent(state.scope)}`;
        },
      },
      {
        title: "지금 내 메일로 회고 받기",
        sub: "설정된 메일로 즉시 발송",
        keys: "send mail 발송 메일",
        run: () => triggerSendNow(state.scope),
      },
    ];
  }

  let cmdFiltered = [];
  function renderCmdPalette(query = "") {
    const q = (query || "").trim().toLowerCase();
    const all = getCommandItems();
    cmdFiltered = q
      ? all.filter((c) => `${c.title} ${c.sub} ${c.keys}`.toLowerCase().includes(q))
      : all;
    if (cmdActiveIdx >= cmdFiltered.length) cmdActiveIdx = 0;

    const wrap = $("#cmdPaletteList");
    if (!cmdFiltered.length) {
      wrap.innerHTML = '<div class="empty-state">일치하는 빠른 명령이 없습니다.</div>';
      return;
    }
    wrap.innerHTML = cmdFiltered.map((c, i) => `
      <button type="button" class="cmd-item ${i === cmdActiveIdx ? "active" : ""}" data-cmd-idx="${i}">
        <span>${esc(c.title)}</span>
        <span class="cmd-item-sub">${esc(c.sub)}</span>
      </button>
    `).join("");

    $$("[data-cmd-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = cmdFiltered[Number(btn.dataset.cmdIdx)];
        closeAllModals();
        if (item) item.run();
      });
    });
  }

  function openCmdPalette() {
    cmdActiveIdx = 0;
    const modal = $("#cmdPaletteModal");
    modal.classList.remove("hidden");
    const inp = $("#cmdPaletteInput");
    inp.value = "";
    renderCmdPalette("");
    setTimeout(() => inp.focus(), 30);
  }

  function closeAllModals() {
    ["#cmdPaletteModal", "#ruleModal", "#focusModal", "#worklogModal"].forEach((sel) => {
      $(sel)?.classList.add("hidden");
    });
  }

  $("#btnOpenCmdPalette").addEventListener("click", openCmdPalette);
  $("#cmdPaletteModal").addEventListener("click", (e) => {
    if (e.target === $("#cmdPaletteModal")) closeAllModals();
  });
  $("#cmdPaletteInput").addEventListener("input", (e) => {
    cmdActiveIdx = 0;
    renderCmdPalette(e.target.value);
  });
  $("#cmdPaletteInput").addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (cmdFiltered.length) {
        cmdActiveIdx = (cmdActiveIdx + 1) % cmdFiltered.length;
        renderCmdPalette($("#cmdPaletteInput").value);
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (cmdFiltered.length) {
        cmdActiveIdx = (cmdActiveIdx - 1 + cmdFiltered.length) % cmdFiltered.length;
        renderCmdPalette($("#cmdPaletteInput").value);
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      const item = cmdFiltered[cmdActiveIdx];
      closeAllModals();
      if (item) item.run();
    } else if (e.key === "Escape") {
      closeAllModals();
    }
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if ($("#cmdPaletteModal").classList.contains("hidden")) openCmdPalette();
      else closeAllModals();
      return;
    }
    if (e.key === "Escape") {
      closeAllModals();
      return;
    }
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    if (["input", "textarea", "select"].includes(tag) || e.ctrlKey || e.metaKey || e.altKey) {
      return;
    }
    const views = ["overview", "trends", "timeline", "mail", "settings"];
    if (e.key >= "1" && e.key <= "5") {
      switchView(views[Number(e.key) - 1]);
    } else if (e.key === "ArrowLeft") {
      if (state.view === "trends") $("#btnPrevMonth")?.click();
      else $("#btnPrevDay")?.click();
    } else if (e.key === "ArrowRight") {
      if (state.view === "trends") $("#btnNextMonth")?.click();
      else $("#btnNextDay")?.click();
    } else if (e.key.toLowerCase() === "t") {
      if (state.view === "trends") $("#btnThisMonth")?.click();
      else $("#btnToday")?.click();
    }
  });

  async function boot() {
    await refreshStatus();
    await loadSettings();
    await loadReport();
    await loadRules();
    await loadTagsConfig();

    // Focus countdown 1s smooth tick in UI
    setInterval(() => {
      if (state.focus?.active && state.focus.remaining_sec > 0) {
        state.focus.remaining_sec = Math.max(0, state.focus.remaining_sec - 1);
        state.focus.elapsed_sec = (state.focus.elapsed_sec || 0) + 1;
        const total = Math.max(1, (state.focus.planned_min || 25) * 60);
        state.focus.progress_pct = Math.min(100, (state.focus.elapsed_sec / total) * 100);
        renderFocusWidget(state.focus);
        if (state.focus.remaining_sec === 0) {
          setTimeout(async () => {
            await refreshStatus();
            await loadReport({ preserveDraft: true });
          }, 800);
        }
      }
    }, 1000);

    setInterval(refreshStatus, 3000);
    setInterval(() => {
      if (state.view === "overview" || state.view === "timeline") {
        const activeId = document.activeElement?.id || "";
        if (!["refDoneWell", "refTomorrowFirst", "offTitle", "idleCustomTitle", "todayTaskInput", "timelineSearch"].includes(activeId)) {
          loadReport({ preserveDraft: true });
        }
      }
    }, 20000);
  }

  boot();
})();
