(function () {
  "use strict";

  const C = window.Checkin;

  function storageGet(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (_err) {
      return null;
    }
  }

  function storageSet(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (_err) {
      // private mode or storage disabled: the page still works, but the
      // device id will not persist between refreshes.
    }
  }

  function storageRemove(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (_err) {
      // ignore
    }
  }

  const state = {
    verified: false,
    data: null,
    selected: null,
    busy: false,
    loading: false,
    deviceId: "",
    saved: null,
    pollTimer: null,
    lastCheckinAt: 0,
    pendingRoster: false,
  };

  const els = {
    className: document.getElementById("className"),
    todayDate: document.getElementById("todayDate"),
    sessionBadge: document.getElementById("sessionBadge"),
    gateView: document.getElementById("gateView"),
    rosterView: document.getElementById("rosterView"),
    codeInput: document.getElementById("codeInput"),
    verifyBtn: document.getElementById("verifyBtn"),
    gateError: document.getElementById("gateError"),
    codeHint: document.getElementById("codeHint"),
    openBadge: document.getElementById("openBadge"),
    sessionHint: document.getElementById("sessionHint"),
    checkedCard: document.getElementById("checkedCard"),
    checkedText: document.getElementById("checkedText"),
    rosterCount: document.getElementById("rosterCount"),
    rosterGrid: document.getElementById("rosterGrid"),
    refreshBtn: document.getElementById("refreshBtn"),
    confirmModal: document.getElementById("confirmModal"),
    confirmName: document.getElementById("confirmName"),
    cancelBtn: document.getElementById("cancelBtn"),
    confirmBtn: document.getElementById("confirmBtn"),
  };

  function init() {
    state.deviceId = storageGet("checkin_device_id");
    if (!state.deviceId) {
      state.deviceId = C.uuid();
      storageSet("checkin_device_id", state.deviceId);
    }

    els.todayDate.textContent = C.formatDateCN();
    els.verifyBtn.addEventListener("click", verifyCode);
    els.codeInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") verifyCode();
    });
    els.refreshBtn.addEventListener("click", function () {
      loadRoster();
    });
    els.cancelBtn.addEventListener("click", closeModal);
    els.confirmBtn.addEventListener("click", confirmCheckin);
    els.confirmModal.addEventListener("click", function (event) {
      if (event.target === els.confirmModal) closeModal();
    });

    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && state.verified) loadRoster({ silent: true });
    });

    checkSession();
  }

  async function checkSession() {
    try {
      const me = await C.api("/api/student/me");
      if (me.verified) {
        state.verified = true;
        showRoster();
        await loadRoster({ silent: true });
      } else {
        showGate();
        if (me.error === "session_closed") {
          gateError("本轮签到已结束，请等班长开始下一轮");
        } else if (me.error === "code_expired") {
          gateError("签到码已过期，请重新输入当前码");
        }
      }
    } catch (_err) {
      showGate();
    }
  }

  function showGate() {
    els.gateView.classList.remove("hidden");
    els.rosterView.classList.add("hidden");
    els.sessionBadge.className = "pill pending";
    els.sessionBadge.textContent = "等待签到码";
    stopPolling();
    window.setTimeout(function () {
      els.codeInput.focus();
    }, 50);
  }

  function showRoster() {
    els.gateView.classList.add("hidden");
    els.rosterView.classList.remove("hidden");
    gateError("");
    startPolling();
  }

  function gateError(message) {
    els.gateError.textContent = message || "";
    els.gateError.classList.toggle("hidden", !message);
  }

  async function verifyCode() {
    const code = els.codeInput.value.replace(/\s+/g, "");
    if (!/^\d{6}$/.test(code)) {
      gateError("请输入 6 位数字签到码");
      return;
    }
    gateError("");
    C.setBusy(els.verifyBtn, true, "验证中…");
    try {
      await C.api("/api/student/verify-code", {
        method: "POST",
        body: { code: code },
      });
      state.verified = true;
      els.codeInput.value = "";
      showRoster();
      await loadRoster();
    } catch (err) {
      const errorCode = err.data && err.data.error;
      if (err.status === 429) {
        gateError("尝试次数过多，请 10 分钟后再试");
      } else if (errorCode === "not_open") {
        gateError("签到还没开始，请等班长开始本轮签到");
      } else if (errorCode === "wrong_code") {
        gateError("签到码不对或已更换，请向班长确认当前码");
      } else {
        gateError("验证失败，请稍后重试");
      }
    } finally {
      C.setBusy(els.verifyBtn, false, "进入签到");
    }
  }

  async function loadRoster(options) {
    const opts = options || {};
    if (state.loading) {
      state.pendingRoster = true;
      return;
    }
    state.loading = true;
    const requestStartedAt = Date.now();
    try {
      const data = await C.api("/api/student/roster");
      state.verified = true;
      state.data = data;
      renderHeader(data);
      renderGrid(data);
      renderSaved(data, requestStartedAt < state.lastCheckinAt);
      if (opts.silent !== true) {
        // no toast on successful refresh; avoids noise while polling
      }
    } catch (err) {
      if (err.status === 401) {
        const errorCode = err.data && err.data.error;
        state.verified = false;
        state.data = null;
        showGate();
        if (errorCode === "session_closed") {
          gateError("本轮签到已结束，请等班长开始下一轮");
        } else if (errorCode === "code_expired") {
          gateError("签到码已过期，请重新输入班长当前公布的签到码");
        } else {
          gateError("登录状态已失效，请重新输入签到码");
        }
      } else if (!opts.silent) {
        C.toast("刷新失败，请稍后重试", "error");
      }
    } finally {
      state.loading = false;
      if (state.pendingRoster) {
        state.pendingRoster = false;
        loadRoster({ silent: true });
      }
    }
  }

  function renderHeader(data) {
    els.className.textContent = data.class_name;
    document.title = data.class_name + " · 早读签到";
    els.todayDate.textContent = C.formatDateCN(data.date);

    if (data.is_open) {
      const roundLabel = data.round_no ? "第" + data.round_no + "轮" : "本轮";
      els.openBadge.className = "pill open";
      els.openBadge.textContent = roundLabel;
      els.sessionBadge.className = "pill open";
      els.sessionBadge.textContent = roundLabel + " · 签到进行中";
      if (data.code_mode === "dynamic") {
        els.sessionHint.textContent =
          "动态口令模式：请尽快点自己的名字完成签到，超时需重新输入当前码。";
      } else {
        els.sessionHint.textContent =
          "签到开放中，开始后 " +
          data.late_after_minutes +
          " 分钟内签到不算迟到。";
      }
    } else if (data.opened_at) {
      els.openBadge.className = "pill closed";
      els.openBadge.textContent = "本轮已结束";
      els.sessionBadge.className = "pill closed";
      els.sessionBadge.textContent = "本轮已结束";
      els.sessionHint.textContent = "本轮签到已结束，请等班长开始下一轮。";
    } else {
      els.openBadge.className = "pill pending";
      els.openBadge.textContent = "未开始";
      els.sessionBadge.className = "pill pending";
      els.sessionBadge.textContent = "未开始";
      els.sessionHint.textContent = "班长还没开始签到，请稍等。";
    }

    const signed = data.students.filter(function (student) {
      return Boolean(student.status);
    }).length;
    els.rosterCount.textContent =
      "已签 " + signed + " / " + data.students.length;
  }

  function renderGrid(data) {
    els.rosterGrid.textContent = "";
    if (!data.students.length) {
      els.rosterGrid.append(
        C.el("div", {
          class: "empty",
          text: "名单还没有导入，请联系班长。",
        })
      );
      return;
    }

    data.students.forEach(function (student) {
      const status = student.status;
      const disabled = !data.is_open || Boolean(status);
      const meta = status
        ? C.statusLabel(status) +
          (student.checked_at ? " " + C.formatTime(student.checked_at) : "")
        : data.is_open
        ? "点击签到"
        : "未签到";

      const button = C.el(
        "button",
        {
          class: "student-btn" + (status ? " " + status : ""),
          type: "button",
          disabled: disabled,
          onclick: function () {
            openConfirm(student);
          },
        },
        [
          C.el("span", { class: "name", text: student.name }),
          C.el("span", { class: "meta", text: meta }),
        ]
      );
      els.rosterGrid.append(button);
    });
  }

  function savedKey(sessionId) {
    return "checkin_record_session_" + sessionId;
  }

  function readSaved(sessionId) {
    try {
      const raw = storageGet(savedKey(sessionId));
      return raw ? JSON.parse(raw) : null;
    } catch (_err) {
      return null;
    }
  }

  function renderSaved(data, stale) {
    let record = readSaved(data.session_id);
    if (!record) {
      els.checkedCard.classList.add("hidden");
      return;
    }
    const current = data.students.find(function (student) {
      return student.id === record.student_id;
    });
    if (current && current.status) {
      record = Object.assign({}, record, {
        status: current.status,
        checked_at: current.checked_at,
        name: current.name,
      });
      storageSet(savedKey(data.session_id), JSON.stringify(record));
    } else if (current && !current.status && !stale) {
      // A fresh response says the record is gone (for example the class
      // representative revoked it). A response that started before our
      // check-in completed is stale and must not clear the success card.
      storageRemove(savedKey(data.session_id));
      record = null;
    }
    state.saved = record;
    showCheckedCard(record);
  }

  function showCheckedCard(record) {
    if (!record) {
      els.checkedCard.classList.add("hidden");
      return;
    }
    els.checkedCard.classList.remove("hidden");
    let text = record.name + " · " + C.statusLabel(record.status);
    if (record.checked_at) {
      text += " " + C.formatTime(record.checked_at);
    }
    if (record.network_flagged) {
      text += "（网络外签到，班长会核对）";
    }
    els.checkedText.textContent = text;
  }

  function openConfirm(student) {
    if (!state.data || !state.data.is_open) {
      C.toast("签到还没开始或已经结束", "error");
      return;
    }
    if (student.status) {
      C.toast("该同学已经签到了", "info");
      return;
    }
    state.selected = student;
    els.confirmName.textContent = student.name;
    els.confirmModal.classList.remove("hidden");
  }

  function closeModal() {
    state.selected = null;
    els.confirmModal.classList.add("hidden");
    C.setBusy(els.confirmBtn, false, "确认签到");
  }

  async function confirmCheckin() {
    if (state.busy || !state.selected || !state.data) return;
    const student = state.selected;
    state.busy = true;
    C.setBusy(els.confirmBtn, true, "签到中…");
    try {
      const result = await C.api("/api/student/checkin", {
        method: "POST",
        body: {
          student_id: student.id,
          device_id: state.deviceId,
        },
      });
      const record = {
        student_id: result.student_id,
        name: result.name,
        status: result.status,
        checked_at: result.checked_at,
        network_flagged: Boolean(result.network_flagged),
      };
      state.lastCheckinAt = Date.now();
      storageSet(savedKey(state.data.session_id), JSON.stringify(record));
      state.saved = record;
      els.confirmModal.classList.add("hidden");
      state.selected = null;
      showCheckedCard(record);
      C.toast(
        result.status === "late" ? "已签到（迟到）" : "签到成功",
        "success"
      );
      await loadRoster({ silent: true });
    } catch (err) {
      const code = err.data && err.data.error;
      if (code === "already_checked_in") {
        C.toast("该同学已经签到了", "error");
        els.confirmModal.classList.add("hidden");
        state.selected = null;
        await loadRoster({ silent: true });
      } else if (code === "device_used") {
        C.toast("这台手机本轮已为其他同学签到，请联系班长补签", "error");
        els.confirmModal.classList.add("hidden");
        state.selected = null;
      } else if (code === "not_open" || code === "session_closed") {
        C.toast("本轮签到已结束，请等班长开始下一轮", "error");
        els.confirmModal.classList.add("hidden");
        state.selected = null;
        await loadRoster({ silent: true });
      } else if (err.status === 401) {
        const errorCode = err.data && err.data.error;
        els.confirmModal.classList.add("hidden");
        state.selected = null;
        state.verified = false;
        showGate();
        if (errorCode === "session_closed") {
          gateError("本轮签到已结束，请等班长开始下一轮");
        } else if (errorCode === "code_expired") {
          gateError("签到码已过期，请重新输入班长当前公布的签到码");
        } else {
          gateError("登录状态已失效，请重新输入签到码");
        }
      } else if (err.status === 429) {
        C.toast("操作太频繁，请稍后再试", "error");
      } else {
        C.toast("签到失败，请重试", "error");
      }
    } finally {
      state.busy = false;
      C.setBusy(els.confirmBtn, false, "确认签到");
    }
  }

  function startPolling() {
    if (state.pollTimer) return;
    state.pollTimer = window.setInterval(function () {
      if (!state.verified || document.hidden || state.busy) return;
      loadRoster({ silent: true });
    }, 15000);
  }

  function stopPolling() {
    if (state.pollTimer) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  init();
})();
