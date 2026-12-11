(function () {
  "use strict";

  const C = window.Checkin;

  const state = {
    me: null,
    session: null,
    sessionsToday: [],
    students: [],
    settings: null,
    historySessions: [],
    historySessionId: "",
    editId: null,
    activeTab: "today",
    busy: false,
    loadingToday: false,
    pendingToday: false,
    pollTimer: null,
    codeCountdownTimer: null,
    dynamicExpiresAt: 0,
  };

  const $ = function (id) {
    return document.getElementById(id);
  };

  const els = {
    loginView: $("loginView"),
    appView: $("appView"),
    loginForm: $("loginForm"),
    passwordInput: $("passwordInput"),
    loginBtn: $("loginBtn"),
    loginError: $("loginError"),
    className: $("className"),
    todayDate: $("todayDate"),
    sessionBadge: $("sessionBadge"),
    todayCode: $("todayCode"),
    codeModeHint: $("codeModeHint"),
    codeCountdown: $("codeCountdown"),
    networkInfo: $("networkInfo"),
    refreshIpBtn: $("refreshIpBtn"),
    networkFlagSummary: $("networkFlagSummary"),
    studentUrl: $("studentUrl"),
    openBtn: $("openBtn"),
    closeBtn: $("closeBtn"),
    regenBtn: $("regenBtn"),
    todayRefreshBtn: $("todayRefreshBtn"),
    roundCount: $("roundCount"),
    sessionsTodayList: $("sessionsTodayList"),
    statTotal: $("statTotal"),
    statChecked: $("statChecked"),
    statUnsigned: $("statUnsigned"),
    statLate: $("statLate"),
    statLeave: $("statLeave"),
    statAbsent: $("statAbsent"),
    unsignedCount: $("unsignedCount"),
    unsignedList: $("unsignedList"),
    allStudentsList: $("allStudentsList"),
    importText: $("importText"),
    importBtn: $("importBtn"),
    importFile: $("importFile"),
    importResult: $("importResult"),
    newName: $("newName"),
    newNo: $("newNo"),
    addStudentBtn: $("addStudentBtn"),
    exportStudentsBtn: $("exportStudentsBtn"),
    studentAdminList: $("studentAdminList"),
    historySession: $("historySession"),
    historyLoadBtn: $("historyLoadBtn"),
    historyExportBtn: $("historyExportBtn"),
    historySummary: $("historySummary"),
    historyList: $("historyList"),
    statsBtn: $("statsBtn"),
    statsSummary: $("statsSummary"),
    statsList: $("statsList"),
    settingClassName: $("settingClassName"),
    settingLate: $("settingLate"),
    settingCodeMode: $("settingCodeMode"),
    dynamicPeriodRow: $("dynamicPeriodRow"),
    settingDynamicPeriod: $("settingDynamicPeriod"),
    fixedCodeRow: $("fixedCodeRow"),
    settingFixedCode: $("settingFixedCode"),
    settingNetworkFlag: $("settingNetworkFlag"),
    settingAllowedCidrs: $("settingAllowedCidrs"),
    settingNetworkHint: $("settingNetworkHint"),
    saveSettingsBtn: $("saveSettingsBtn"),
    currentPassword: $("currentPassword"),
    newPassword: $("newPassword"),
    confirmPassword: $("confirmPassword"),
    changePasswordBtn: $("changePasswordBtn"),
    editModal: $("editModal"),
    editName: $("editName"),
    editNo: $("editNo"),
    editSaveBtn: $("editSaveBtn"),
    editCancelBtn: $("editCancelBtn"),
    logoutBtn: $("logoutBtn"),
  };

  function init() {
    els.loginForm.addEventListener("submit", login);
    els.logoutBtn.addEventListener("click", logout);
    els.openBtn.addEventListener("click", openSession);
    els.closeBtn.addEventListener("click", closeSession);
    els.regenBtn.addEventListener("click", regenerateCode);
    els.todayRefreshBtn.addEventListener("click", function () {
      loadToday();
    });
    els.refreshIpBtn.addEventListener("click", refreshIp);
    els.addStudentBtn.addEventListener("click", addStudent);
    els.importBtn.addEventListener("click", importStudents);
    els.importFile.addEventListener("change", importFile);
    els.exportStudentsBtn.addEventListener("click", function () {
      window.location.href = "/api/admin/export-students.csv";
    });
    els.historyLoadBtn.addEventListener("click", function () {
      loadHistory(els.historySession.value);
    });
    els.historyExportBtn.addEventListener("click", function () {
      const sessionId = els.historySession.value || state.historySessionId;
      if (sessionId) {
        window.location.href =
          "/api/admin/export.csv?session_id=" + encodeURIComponent(sessionId);
      }
    });
    els.statsBtn.addEventListener("click", loadStats);
    els.settingCodeMode.addEventListener("change", toggleCodeModeRows);
    els.saveSettingsBtn.addEventListener("click", saveSettings);
    els.changePasswordBtn.addEventListener("click", changePassword);
    els.editSaveBtn.addEventListener("click", saveEdit);
    els.editCancelBtn.addEventListener("click", closeEdit);
    els.editModal.addEventListener("click", function (event) {
      if (event.target === els.editModal) closeEdit();
    });
    document.querySelectorAll(".tab-btn").forEach(function (button) {
      button.addEventListener("click", function () {
        switchTab(button.dataset.tab);
      });
    });

    checkMe();
  }

  async function checkMe() {
    try {
      const me = await C.api("/api/admin/me");
      state.me = me;
      if (me.logged_in) {
        showApp();
      } else {
        showLogin(me);
      }
    } catch (_err) {
      showLogin({ configured: true });
    }
  }

  function showLogin(me) {
    stopPolling();
    stopCodeCountdown();
    els.loginView.classList.remove("hidden");
    els.appView.classList.add("hidden");
    if (me && me.configured === false) {
      showLoginError(
        "服务器还没有设置管理员密码。请先在服务器执行 set-password 命令。"
      );
      els.loginBtn.disabled = true;
    } else {
      hideLoginError();
      els.loginBtn.disabled = false;
    }
    window.setTimeout(function () {
      els.passwordInput.focus();
    }, 50);
  }

  function showApp() {
    els.loginView.classList.add("hidden");
    els.appView.classList.remove("hidden");
    if (state.me && state.me.class_name) {
      els.className.textContent = state.me.class_name;
    }
    loadToday();
    loadSettings();
    startPolling();
  }

  function showLoginError(message) {
    els.loginError.textContent = message;
    els.loginError.classList.remove("hidden");
  }

  function hideLoginError() {
    els.loginError.textContent = "";
    els.loginError.classList.add("hidden");
  }

  async function login(event) {
    event.preventDefault();
    hideLoginError();
    const password = els.passwordInput.value;
    if (!password) {
      showLoginError("请输入管理员密码");
      return;
    }
    C.setBusy(els.loginBtn, true, "登录中…");
    try {
      await C.api("/api/admin/login", {
        method: "POST",
        body: { password: password },
      });
      els.passwordInput.value = "";
      state.me = await C.api("/api/admin/me");
      showApp();
    } catch (err) {
      if (err.status === 429) {
        showLoginError("尝试次数过多，请 10 分钟后再试");
      } else if (err.status === 503) {
        showLoginError("服务器还没有设置管理员密码");
      } else if (err.status === 403) {
        showLoginError("密码不对，请重试");
      } else {
        showLoginError("登录失败，请稍后重试");
      }
    } finally {
      C.setBusy(els.loginBtn, false, "登录");
    }
  }

  async function logout() {
    try {
      await C.api("/api/admin/logout", { method: "POST" });
    } catch (_err) {
      // ignore
    }
    state.session = null;
    state.sessionsToday = [];
    state.students = [];
    state.me = null;
    stopPolling();
    showLogin({ configured: true });
  }

  function switchTab(name) {
    if (!name) return;
    state.activeTab = name;
    document.querySelectorAll(".tab-btn").forEach(function (button) {
      button.classList.toggle("active", button.dataset.tab === name);
    });
    ["today", "students", "history", "settings"].forEach(function (tab) {
      const section = $("tab-" + tab);
      if (section) section.classList.toggle("hidden", tab !== name);
    });
    if (name === "today") loadToday();
    if (name === "students" && state.students.length === 0) loadStudents();
    if (name === "history") {
      loadHistorySessions();
      loadStats();
    }
    if (name === "settings") loadSettings();
  }

  async function loadToday(silent, sessionId) {
    if (state.loadingToday) {
      state.pendingToday = true;
      return;
    }
    state.loadingToday = true;
    const wanted =
      sessionId !== undefined
        ? sessionId
        : state.session
        ? state.session.id
        : null;
    try {
      const suffix = wanted ? "?session_id=" + encodeURIComponent(wanted) : "";
      const data = await C.api("/api/admin/today" + suffix);
      state.session = data.session;
      state.sessionsToday = data.sessions_today || [];
      renderToday(data);
    } catch (err) {
      if (err.status === 401) {
        showLogin({ configured: true });
      } else if (!silent) {
        C.toast("加载签到数据失败", "error");
      }
    } finally {
      state.loadingToday = false;
      if (state.pendingToday) {
        state.pendingToday = false;
        loadToday(true);
      }
    }
  }

  function formatCode(code) {
    if (!code) return "------";
    return code.length === 6
      ? code.slice(0, 3) + " " + code.slice(3)
      : code;
  }

  function renderToday(data) {
    els.className.textContent = data.class_name;
    document.title = data.class_name + " · 管理后台";
    els.todayDate.textContent = C.formatDateCN(data.date);
    els.studentUrl.href = data.student_url;
    els.studentUrl.textContent = data.student_url;

    const session = data.session;
    if (!session) {
      els.sessionBadge.className = "pill pending";
      els.sessionBadge.textContent = "未开始";
      els.todayCode.textContent = "------";
      els.codeModeHint.textContent = "点击“开始签到”生成本轮签到码";
      stopCodeCountdown();
      els.codeCountdown.classList.add("hidden");
      els.networkInfo.textContent =
        "班长公网 IP：开始签到后记录 · " +
        (data.network_flag_enabled
          ? "网络外标记已开启"
          : "网络外标记已关闭");
      els.openBtn.disabled = false;
      els.openBtn.textContent = "开始签到";
      els.closeBtn.disabled = true;
      els.regenBtn.disabled = true;
      els.regenBtn.title = "";
      els.refreshIpBtn.disabled = true;
      els.statTotal.textContent = "0";
      els.statChecked.textContent = "0";
      els.statUnsigned.textContent = "0";
      els.statLate.textContent = "0";
      els.statLeave.textContent = "0";
      els.statAbsent.textContent = "0";
      els.networkFlagSummary.textContent = "";
      els.unsignedList.textContent = "";
      els.unsignedList.append(
        C.el("div", {
          class: "empty",
          text: "点击“开始签到”后，这里会显示本轮未签到的同学。",
        })
      );
      els.allStudentsList.textContent = "";
      els.allStudentsList.append(
        C.el("div", { class: "empty", text: "还没有本轮记录。" })
      );
      renderSessionsToday(data.sessions_today || [], null);
      return;
    }

    const roundLabel = "第" + session.round_no + "轮";
    if (session.is_open) {
      els.sessionBadge.className = "pill open";
      els.sessionBadge.textContent = roundLabel + " · 进行中";
    } else {
      els.sessionBadge.className = "pill closed";
      els.sessionBadge.textContent = roundLabel + " · 已结束";
    }

    els.todayCode.textContent = formatCode(session.code);
    if (session.code_mode === "dynamic") {
      if (session.is_open) {
        els.codeModeHint.textContent =
          "动态口令 · 每 " +
          session.dynamic_period_seconds +
          " 秒自动更换";
        if (
          session.code_expires_in !== null &&
          session.code_expires_in !== undefined
        ) {
          startCodeCountdown(session.code_expires_in);
        }
      } else {
        stopCodeCountdown();
        els.codeCountdown.classList.add("hidden");
        els.codeModeHint.textContent = "动态口令 · 本轮已结束";
      }
    } else {
      stopCodeCountdown();
      els.codeCountdown.classList.add("hidden");
      els.codeModeHint.textContent =
        session.code_mode === "fixed"
          ? "固定签到码"
          : "每轮随机 · 本轮签到码";
      if (!session.is_open) {
        els.codeModeHint.textContent += " · 已结束，旧码无效";
      }
    }

    var ipText = session.admin_ip
      ? "班长公网 IP：" + session.admin_ip
      : "班长公网 IP：未记录";
    ipText += session.is_open ? " · 本轮进行中" : " · 本轮已结束";
    ipText += data.network_flag_enabled
      ? " · 网络外标记已开启"
      : " · 网络外标记已关闭";
    els.networkInfo.textContent = ipText;

    els.openBtn.disabled = session.is_open;
    els.openBtn.textContent = session.is_open ? "本轮进行中" : "开始新一轮";
    els.closeBtn.disabled = !session.is_open;
    els.regenBtn.disabled = !session.is_open || session.code_mode !== "daily";
    els.regenBtn.title =
      session.code_mode === "fixed"
        ? "固定模式下请到设置里修改签到码"
        : session.code_mode === "dynamic"
        ? "动态口令会自动更换"
        : !session.is_open
        ? "本轮已结束"
        : "";
    els.refreshIpBtn.disabled = !session.is_open;

    els.statTotal.textContent = session.stats.total;
    els.statChecked.textContent = session.stats.checked_in;
    els.statUnsigned.textContent = session.stats.unsigned;
    els.statLate.textContent = session.stats.late;
    els.statLeave.textContent = session.stats.leave;
    els.statAbsent.textContent = session.stats.absent;
    els.networkFlagSummary.textContent =
      session.stats.network_flagged > 0
        ? "网络外签到 " +
          session.stats.network_flagged +
          " 人，可在下方“已签到 / 异常”里核对。"
        : "";

    renderUnsigned(session);
    renderAllStudents(session);
    renderSessionsToday(data.sessions_today || [], session.id);
  }

  function renderSessionsToday(sessions, currentId) {
    els.sessionsTodayList.textContent = "";
    els.roundCount.textContent = sessions.length + " 轮";
    if (!sessions.length) {
      els.sessionsTodayList.append(
        C.el("div", { class: "empty", text: "今日还没有开始签到。" })
      );
      return;
    }
    sessions.forEach(function (item) {
      const range =
        C.formatTime(item.opened_at) +
        (item.closed_at ? "–" + C.formatTime(item.closed_at) : "–进行中");
      const row = C.el("div", { class: "list-row" }, [
        C.el("div", { class: "row-main" }, [
          C.el("div", { class: "row-name" }, [
            C.el("span", { text: "第" + item.round_no + "轮" }),
            C.el("span", {
              class: "pill " + (item.is_open ? "open" : "closed"),
              text: item.is_open ? "进行中" : "已结束",
            }),
          ]),
          C.el("div", {
            class: "row-meta",
            text:
              range +
              " · 已签 " +
              item.checked_in +
              "/" +
              item.total +
              (item.network_flagged
                ? " · 网络外 " + item.network_flagged
                : ""),
          }),
        ]),
        C.el("div", { class: "row-actions" }, [
          C.el("button", {
            class: "btn btn-small btn-secondary",
            type: "button",
            text: "查看",
            onclick: function () {
              loadToday(false, item.id);
            },
          }),
        ]),
      ]);
      if (item.id === currentId) {
        row.classList.add("active-round");
      }
      els.sessionsTodayList.append(row);
    });
  }

  function stopCodeCountdown() {
    if (state.codeCountdownTimer) {
      window.clearInterval(state.codeCountdownTimer);
      state.codeCountdownTimer = null;
    }
  }

  function startCodeCountdown(seconds) {
    stopCodeCountdown();
    state.dynamicExpiresAt = Date.now() + Math.max(0, seconds) * 1000;
    els.codeCountdown.classList.remove("hidden");

    function tick() {
      const left = Math.max(
        0,
        Math.ceil((state.dynamicExpiresAt - Date.now()) / 1000)
      );
      els.codeCountdown.textContent =
        left > 0 ? left + " 秒后自动换码" : "正在换码…";
      if (left <= 0) {
        stopCodeCountdown();
        if (state.activeTab === "today" && !document.hidden) {
          loadToday(true);
        }
      }
    }

    tick();
    state.codeCountdownTimer = window.setInterval(tick, 1000);
  }

  async function refreshIp() {
    if (!state.session) return;
    try {
      const data = await C.api(
        "/api/admin/session/" + state.session.id + "/refresh-ip",
        { method: "POST" }
      );
      state.session = data.session;
      state.sessionsToday = data.sessions_today || [];
      renderToday(data);
      C.toast("已更新为当前网络 IP", "success");
    } catch (err) {
      if (!handleAuthError(err)) C.toast("更新网络 IP 失败", "error");
    }
  }

  function studentLabel(student) {
    return student.student_no ? "学号 " + student.student_no : "";
  }

  function renderUnsigned(data) {
    els.unsignedList.textContent = "";
    if (!data.students.length) {
      els.unsignedCount.textContent = "0 人";
      els.unsignedList.append(
        C.el("div", {
          class: "empty",
          text: "还没有学生，请先到“名单”页导入。",
        })
      );
      return;
    }
    const unsigned = data.students.filter(function (student) {
      return !student.status;
    });
    els.unsignedCount.textContent = unsigned.length + " 人";
    if (!unsigned.length) {
      els.unsignedList.append(
        C.el("div", { class: "empty", text: "全部到齐 🎉" })
      );
      return;
    }
    unsigned.forEach(function (student) {
      els.unsignedList.append(
        C.el("div", { class: "list-row" }, [
          C.el("div", { class: "row-main" }, [
            C.el("div", { class: "row-name", text: student.name }),
            C.el("div", {
              class: "row-meta",
              text: studentLabel(student) || "未签到",
            }),
          ]),
          C.el("div", { class: "row-actions" }, [
            quickButton(student, "present", "已到"),
            quickButton(student, "late", "迟到"),
            quickButton(student, "leave", "请假"),
            quickButton(student, "absent", "缺勤"),
          ]),
        ])
      );
    });
  }

  function quickButton(student, status, label) {
    return C.el("button", {
      class: "btn btn-small " + (status === "present" ? "btn-primary" : "btn-secondary"),
      type: "button",
      text: label,
      onclick: function () {
        markAttendance(student.id, status);
      },
    });
  }

  function renderAllStudents(data) {
    els.allStudentsList.textContent = "";
    const recorded = data.students.filter(function (student) {
      return Boolean(student.status);
    });
    if (!recorded.length) {
      els.allStudentsList.append(
        C.el("div", {
          class: "empty",
          text: "还没有人签到。",
        })
      );
      return;
    }
    recorded.forEach(function (student) {
      const meta = [];
      if (student.student_no) meta.push("学号 " + student.student_no);
      if (student.checked_at) meta.push(C.formatTimeSeconds(student.checked_at));
      if (student.source === "admin") meta.push("管理员录入");
      if (student.note) meta.push(student.note);

      const actions = [
        quickButton(student, "present", "已到"),
        quickButton(student, "late", "迟到"),
        quickButton(student, "leave", "请假"),
        quickButton(student, "absent", "缺勤"),
        C.el("button", {
          class: "btn btn-small btn-danger",
          type: "button",
          text: "撤销",
          onclick: function () {
            undoAttendance(student);
          },
        }),
      ];

      els.allStudentsList.append(
        C.el("div", { class: "list-row" }, [
          C.el("div", { class: "row-main" }, [
            C.el("div", { class: "row-name" }, [
              C.el("span", { text: student.name }),
              C.statusBadge(student.status),
              student.network_flagged
                ? C.el("span", { class: "pill network", text: "网络外" })
                : null,
            ]),
            C.el("div", {
              class: "row-meta",
              text: meta.join(" · ") || "已记录",
            }),
          ]),
          C.el("div", { class: "row-actions" }, actions),
        ])
      );
    });
  }

  async function markAttendance(studentId, status) {
    if (!state.session) {
      C.toast("请先开始签到", "error");
      return;
    }
    try {
      await C.api("/api/admin/attendance/" + studentId, {
        method: "POST",
        body: { status: status, session_id: state.session.id },
      });
      C.toast("已标记为" + C.statusLabel(status), "success");
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("操作失败，请重试", "error");
    }
  }

  async function undoAttendance(student) {
    if (!state.session) return;
    if (
      !window.confirm(
        "撤销 " + student.name + " 在第" + state.session.round_no + "轮的记录？"
      )
    ) {
      return;
    }
    try {
      await C.api(
        "/api/admin/attendance/" +
          student.id +
          "?session_id=" +
          encodeURIComponent(state.session.id),
        { method: "DELETE" }
      );
      C.toast("已撤销", "success");
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("撤销失败，请重试", "error");
    }
  }

  async function openSession() {
    if (state.session && state.session.is_open) {
      C.toast("请先结束当前轮", "error");
      return;
    }
    const anotherOpen = state.sessionsToday.some(function (item) {
      return item.is_open;
    });
    if (state.sessionsToday.length > 0) {
      const message = anotherOpen
        ? "当前还有一轮正在进行，开始新一轮会先结束它。确定开始吗？"
        : "开始新一轮签到？上一轮的签到码会失效，学生需要输入新码。";
      if (!window.confirm(message)) return;
    }

    const originalText = els.openBtn.textContent;
    els.openBtn.disabled = true;
    els.openBtn.textContent = "开始中…";
    try {
      const data = await C.api("/api/admin/session/open", { method: "POST" });
      state.session = data.session;
      state.sessionsToday = data.sessions_today || [];
      renderToday(data);
      C.toast("新一轮签到已开始，请公布本轮签到码", "success");
    } catch (err) {
      els.openBtn.disabled = false;
      els.openBtn.textContent = originalText;
      if (!handleAuthError(err)) C.toast("开始签到失败", "error");
    }
  }

  async function closeSession() {
    if (!state.session || !state.session.is_open) return;
    if (
      !window.confirm("结束本轮签到后学生将无法继续签到，确定结束吗？")
    ) {
      return;
    }
    try {
      const data = await C.api(
        "/api/admin/session/" + state.session.id + "/close",
        { method: "POST" }
      );
      state.session = data.session;
      state.sessionsToday = data.sessions_today || [];
      renderToday(data);
      C.toast("本轮签到已结束", "success");
    } catch (err) {
      if (!handleAuthError(err)) C.toast("结束签到失败", "error");
    }
  }

  async function regenerateCode() {
    if (
      !state.session ||
      !state.session.is_open ||
      state.session.code_mode !== "daily"
    ) {
      return;
    }
    if (
      !window.confirm(
        "重置后本轮旧码立即失效，学生需要输入新码。确定重置吗？"
      )
    ) {
      return;
    }
    try {
      const data = await C.api(
        "/api/admin/session/" + state.session.id + "/regenerate-code",
        { method: "POST" }
      );
      state.session = data.session;
      state.sessionsToday = data.sessions_today || [];
      renderToday(data);
      C.toast(
        "本轮新签到码：" + (data.session.code || ""),
        "success"
      );
    } catch (err) {
      if (!handleAuthError(err)) C.toast("重置失败，请重试", "error");
    }
  }

  async function loadStudents() {
    try {
      const data = await C.api("/api/admin/students");
      state.students = data.students;
      renderStudents();
    } catch (err) {
      if (!handleAuthError(err)) C.toast("加载名单失败", "error");
    }
  }

  function renderStudents() {
    els.studentAdminList.textContent = "";
    if (!state.students.length) {
      els.studentAdminList.append(
        C.el("div", { class: "empty", text: "还没有学生，请在上面导入。" })
      );
      return;
    }
    state.students.forEach(function (student) {
      const meta = [];
      if (student.student_no) meta.push("学号 " + student.student_no);
      meta.push(student.active ? "在读" : "已停用");

      const actions = [
        C.el("button", {
          class: "btn btn-small btn-secondary",
          type: "button",
          text: "编辑",
          onclick: function () {
            openEdit(student);
          },
        }),
      ];
      if (student.active) {
        actions.push(
          C.el("button", {
            class: "btn btn-small btn-secondary",
            type: "button",
            text: "停用",
            onclick: function () {
              toggleActive(student);
            },
          })
        );
      } else {
        actions.push(
          C.el("button", {
            class: "btn btn-small btn-primary",
            type: "button",
            text: "启用",
            onclick: function () {
              toggleActive(student);
            },
          })
        );
      }
      actions.push(
        C.el("button", {
          class: "btn btn-small btn-danger",
          type: "button",
          text: "删除",
          onclick: function () {
            deleteStudent(student);
          },
        })
      );

      els.studentAdminList.append(
        C.el("div", { class: "list-row" }, [
          C.el("div", { class: "row-main" }, [
            C.el("div", { class: "row-name" }, [
              C.el("span", { text: student.name }),
              student.active
                ? null
                : C.el("span", { class: "status", text: "已停用" }),
            ]),
            C.el("div", { class: "row-meta", text: meta.join(" · ") }),
          ]),
          C.el("div", { class: "row-actions" }, actions),
        ])
      );
    });
  }

  async function addStudent() {
    const name = els.newName.value.trim();
    const studentNo = els.newNo.value.trim();
    if (!name) {
      C.toast("请输入姓名", "error");
      return;
    }
    try {
      await C.api("/api/admin/students", {
        method: "POST",
        body: { name: name, student_no: studentNo },
      });
      els.newName.value = "";
      els.newNo.value = "";
      C.toast("已添加", "success");
      await loadStudents();
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("添加失败", "error");
    }
  }

  async function importStudents() {
    const text = els.importText.value;
    if (!text.trim()) {
      C.toast("请先粘贴名单", "error");
      return;
    }
    C.setBusy(els.importBtn, true, "导入中…");
    try {
      const result = await C.api("/api/admin/students/import", {
        method: "POST",
        body: { text: text },
      });
      els.importResult.textContent =
        "导入完成：新增 " +
        result.added +
        " 人，跳过重复 " +
        result.skipped +
        " 人。";
      C.toast("导入完成", "success");
      await loadStudents();
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("导入失败", "error");
    } finally {
      C.setBusy(els.importBtn, false, "导入");
    }
  }

  function importFile(event) {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = function () {
      els.importText.value = String(reader.result || "");
      importStudents();
    };
    reader.onerror = function () {
      C.toast("读取文件失败", "error");
    };
    reader.readAsText(file, "utf-8");
    event.target.value = "";
  }

  async function toggleActive(student) {
    const active = !student.active;
    try {
      await C.api("/api/admin/students/" + student.id, {
        method: "PUT",
        body: { active: active },
      });
      C.toast(active ? "已启用" : "已停用", "success");
      await loadStudents();
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("操作失败", "error");
    }
  }

  async function deleteStudent(student) {
    if (
      !window.confirm(
        "删除 " + student.name + "？有签到记录的学生会被停用，历史记录会保留。"
      )
    ) {
      return;
    }
    try {
      const result = await C.api("/api/admin/students/" + student.id, {
        method: "DELETE",
      });
      C.toast(result.soft_deleted ? "已停用（历史记录保留）" : "已删除", "success");
      await loadStudents();
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("删除失败", "error");
    }
  }

  function openEdit(student) {
    state.editId = student.id;
    els.editName.value = student.name;
    els.editNo.value = student.student_no || "";
    els.editModal.classList.remove("hidden");
  }

  function closeEdit() {
    state.editId = null;
    els.editModal.classList.add("hidden");
  }

  async function saveEdit() {
    if (!state.editId) return;
    const name = els.editName.value.trim();
    if (!name) {
      C.toast("姓名不能为空", "error");
      return;
    }
    try {
      await C.api("/api/admin/students/" + state.editId, {
        method: "PUT",
        body: { name: name, student_no: els.editNo.value.trim() },
      });
      closeEdit();
      C.toast("已保存", "success");
      await loadStudents();
      await loadToday(true);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("保存失败", "error");
    }
  }

  function sessionRange(item) {
    return (
      C.formatTime(item.opened_at) +
      (item.closed_at ? "–" + C.formatTime(item.closed_at) : "–进行中")
    );
  }

  async function loadHistorySessions() {
    try {
      const data = await C.api("/api/admin/history/sessions");
      state.historySessions = data.sessions;
      els.historySession.textContent = "";
      if (!state.historySessions.length) {
        els.historySession.append(
          C.el("option", { value: "", text: "暂无记录" })
        );
        els.historyLoadBtn.disabled = true;
        els.historyExportBtn.disabled = true;
        els.historySummary.textContent = "";
        els.historyList.textContent = "";
        return;
      }
      els.historyLoadBtn.disabled = false;
      els.historyExportBtn.disabled = false;
      state.historySessions.forEach(function (item) {
        els.historySession.append(
          C.el("option", {
            value: item.id,
            text:
              item.date +
              " 第" +
              item.round_no +
              "轮 " +
              sessionRange(item) +
              " · 已签 " +
              item.checked_in +
              "/" +
              item.total,
          })
        );
      });
      const exists = state.historySessions.some(function (item) {
        return String(item.id) === String(state.historySessionId);
      });
      if (!state.historySessionId || !exists) {
        state.historySessionId = state.historySessions[0].id;
      }
      els.historySession.value = state.historySessionId;
      await loadHistory(state.historySessionId);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("加载历史轮次失败", "error");
    }
  }

  async function loadHistory(sessionId) {
    if (!sessionId) return;
    state.historySessionId = sessionId;
    try {
      const data = await C.api(
        "/api/admin/session/" + encodeURIComponent(sessionId)
      );
      const session = data.session;
      els.historySummary.textContent =
        session.date +
        " 第" +
        session.round_no +
        "轮 " +
        sessionRange(session) +
        " · 已签 " +
        session.stats.checked_in +
        " / " +
        session.stats.total;
      renderHistory(session);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("加载历史失败", "error");
    }
  }

  function renderHistory(session) {
    els.historyList.textContent = "";
    if (!session.students.length) {
      els.historyList.append(
        C.el("div", { class: "empty", text: "这一轮还没有记录。" })
      );
      return;
    }
    const table = C.el("table");
    table.append(
      C.el("thead", {}, [
        C.el("tr", {}, [
          C.el("th", { text: "姓名" }),
          C.el("th", { text: "学号" }),
          C.el("th", { text: "状态" }),
          C.el("th", { text: "时间" }),
          C.el("th", { text: "来源" }),
        ]),
      ])
    );
    const body = C.el("tbody");
    session.students.forEach(function (student) {
      body.append(
        C.el("tr", {}, [
          C.el("td", { text: student.name }),
          C.el("td", { text: student.student_no || "" }),
          C.el("td", {}, [
            C.statusBadge(student.status),
            student.network_flagged
              ? C.el("span", {
                  class: "pill network",
                  style: "margin-left: 4px",
                  text: "网络外",
                })
              : null,
          ]),
          C.el("td", {
            text: student.checked_at
              ? C.formatTimeSeconds(student.checked_at)
              : "",
          }),
          C.el("td", {
            text:
              student.source === "self"
                ? "学生自助"
                : student.source === "admin"
                ? "管理员"
                : "",
          }),
        ])
      );
    });
    table.append(body);
    els.historyList.append(table);
  }

  async function loadStats() {
    try {
      const data = await C.api("/api/admin/stats");
      els.statsSummary.textContent =
        "共 " +
        data.total_sessions +
        " 轮；出勤率 =（已到 + 迟到）/ 应到轮次。";
      renderStats(data);
    } catch (err) {
      if (!handleAuthError(err)) C.toast("加载统计失败", "error");
    }
  }

  function renderStats(data) {
    els.statsList.textContent = "";
    if (!data.total_sessions) {
      els.statsList.append(
        C.el("div", { class: "empty", text: "还没有签到轮次。" })
      );
      return;
    }
    const table = C.el("table");
    table.append(
      C.el("thead", {}, [
        C.el("tr", {}, [
          C.el("th", { text: "姓名" }),
          C.el("th", { text: "应到" }),
          C.el("th", { text: "已到" }),
          C.el("th", { text: "迟到" }),
          C.el("th", { text: "请假" }),
          C.el("th", { text: "缺勤" }),
          C.el("th", { text: "未签" }),
          C.el("th", { text: "出勤率" }),
        ]),
      ])
    );
    const body = C.el("tbody");
    data.students.forEach(function (student) {
      body.append(
        C.el("tr", {}, [
          C.el("td", { text: student.name }),
          C.el("td", { text: student.total_sessions }),
          C.el("td", { text: student.present }),
          C.el("td", { text: student.late }),
          C.el("td", { text: student.leave }),
          C.el("td", { text: student.absent }),
          C.el("td", { text: student.unsigned }),
          C.el("td", { text: student.attendance_rate + "%" }),
        ])
      );
    });
    table.append(body);
    els.statsList.append(table);
  }

  async function loadSettings() {
    try {
      const data = await C.api("/api/admin/settings");
      state.settings = data;
      els.settingClassName.value = data.class_name;
      els.settingLate.value = data.late_after_minutes;
      els.settingCodeMode.value = data.code_mode;
      els.settingFixedCode.value = data.fixed_code || "";
      els.settingDynamicPeriod.value = data.dynamic_period_seconds;
      els.settingNetworkFlag.checked = Boolean(data.network_flag_enabled);
      els.settingAllowedCidrs.value = data.network_allowed_cidrs || "";
      els.settingNetworkHint.textContent = data.network_flag_enabled
        ? "已开启：只标记，不拦截；用手机流量的同学仍可签到。"
        : "已关闭：不记录网络外标记。";
      toggleCodeModeRows();
    } catch (err) {
      if (!handleAuthError(err)) C.toast("加载设置失败", "error");
    }
  }

  function toggleCodeModeRows() {
    const mode = els.settingCodeMode.value;
    els.fixedCodeRow.classList.toggle("hidden", mode !== "fixed");
    els.dynamicPeriodRow.classList.toggle("hidden", mode !== "dynamic");
  }

  async function saveSettings() {
    const class_name = els.settingClassName.value.trim();
    const late_after_minutes = Number(els.settingLate.value);
    const code_mode = els.settingCodeMode.value;
    const dynamic_period_seconds = Number(els.settingDynamicPeriod.value);
    if (!class_name) {
      C.toast("班级名称不能为空", "error");
      return;
    }
    if (
      Number.isNaN(late_after_minutes) ||
      late_after_minutes < 0 ||
      late_after_minutes > 120
    ) {
      C.toast("迟到分钟数需在 0-120 之间", "error");
      return;
    }
    if (
      code_mode === "dynamic" &&
      (!Number.isFinite(dynamic_period_seconds) ||
        dynamic_period_seconds < 20 ||
        dynamic_period_seconds > 600)
    ) {
      C.toast("动态口令更换间隔需在 20–600 秒之间", "error");
      return;
    }

    const body = {
      class_name: class_name,
      late_after_minutes: late_after_minutes,
      code_mode: code_mode,
      dynamic_period_seconds: Number.isFinite(dynamic_period_seconds)
        ? dynamic_period_seconds
        : 60,
      network_flag_enabled: els.settingNetworkFlag.checked,
      network_allowed_cidrs: els.settingAllowedCidrs.value,
    };
    if (code_mode === "fixed") {
      body.fixed_code = els.settingFixedCode.value.trim();
      if (!/^\d{6}$/.test(body.fixed_code)) {
        C.toast("固定签到码必须是 6 位数字", "error");
        return;
      }
    }

    C.setBusy(els.saveSettingsBtn, true, "保存中…");
    try {
      await C.api("/api/admin/settings", { method: "PUT", body: body });
      C.toast("设置已保存", "success");
      await loadSettings();
      await loadToday(true);
    } catch (err) {
      if (handleAuthError(err)) return;
      const code = err.data && err.data.error;
      if (code === "invalid_network") {
        C.toast("IP/CIDR 格式不对，每行一个，例如 203.0.113.0/24", "error");
      } else if (code === "invalid_dynamic_period") {
        C.toast("动态口令间隔需在 20–600 秒之间", "error");
      } else if (code === "invalid_fixed_code") {
        C.toast("固定签到码必须是 6 位数字", "error");
      } else {
        C.toast("保存失败，请检查填写", "error");
      }
    } finally {
      C.setBusy(els.saveSettingsBtn, false, "保存设置");
    }
  }

  async function changePassword() {
    const current = els.currentPassword.value;
    const next = els.newPassword.value;
    const confirm = els.confirmPassword.value;
    if (!current) {
      C.toast("请输入当前密码", "error");
      return;
    }
    if (next.length < 6) {
      C.toast("新密码至少 6 位", "error");
      return;
    }
    if (next !== confirm) {
      C.toast("两次输入的新密码不一致", "error");
      return;
    }
    C.setBusy(els.changePasswordBtn, true, "修改中…");
    try {
      await C.api("/api/admin/settings", {
        method: "PUT",
        body: { current_password: current, new_password: next },
      });
      els.currentPassword.value = "";
      els.newPassword.value = "";
      els.confirmPassword.value = "";
      C.toast("密码已修改", "success");
    } catch (err) {
      if (err.status === 403) {
        C.toast("当前密码不正确", "error");
      } else if (!handleAuthError(err)) {
        C.toast("修改失败", "error");
      }
    } finally {
      C.setBusy(els.changePasswordBtn, false, "修改密码");
    }
  }

  function handleAuthError(err) {
    if (err.status === 401) {
      showLogin({ configured: true });
      C.toast("登录已过期，请重新登录", "error");
      return true;
    }
    if (err.status === 429) {
      C.toast("操作太频繁，请稍后再试", "error");
      return true;
    }
    return false;
  }

  function startPolling() {
    if (state.pollTimer) return;
    state.pollTimer = window.setInterval(function () {
      if (
        document.hidden ||
        state.busy ||
        state.activeTab !== "today" ||
        els.appView.classList.contains("hidden")
      ) {
        return;
      }
      loadToday(true);
    }, 10000);
  }

  function stopPolling() {
    if (state.pollTimer) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  init();
})();
