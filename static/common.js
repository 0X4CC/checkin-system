(function () {
  "use strict";

  const STATUS_LABELS = {
    present: "已到",
    late: "迟到",
    leave: "请假",
    absent: "缺勤",
  };

  async function api(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    if (opts.body !== undefined && typeof opts.body !== "string") {
      opts.headers = Object.assign(
        {
          "Content-Type": "application/json",
          "X-Requested-With": "fetch",
        },
        opts.headers || {}
      );
      opts.body = JSON.stringify(opts.body);
    }
    const response = await fetch(path, opts);
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_err) {
        data = { error: "bad_response" };
      }
    }
    if (!response.ok) {
      const error = new Error((data && data.error) || "http_" + response.status);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    const attributes = attrs || {};
    Object.keys(attributes).forEach(function (key) {
      const value = attributes[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "class") {
        node.className = value;
      } else if (key === "text") {
        node.textContent = value;
      } else if (key === "dataset") {
        Object.keys(value).forEach(function (dataKey) {
          node.dataset[dataKey] = value[dataKey];
        });
      } else if (key.indexOf("on") === 0 && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (key === "html") {
        node.innerHTML = value;
      } else {
        node.setAttribute(key, value);
      }
    });
    const list = children === undefined || children === null ? [] : [].concat(children);
    list.forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }

  let toastTimer = null;

  function toast(message, type) {
    const node = document.getElementById("toast");
    if (!node) {
      console.log(message);
      return;
    }
    node.textContent = message;
    node.className = "toast" + (type ? " " + type : "");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      node.className = "toast hidden";
    }, 3200);
  }

  function formatTime(iso) {
    const match = /T(\d{2}):(\d{2})/.exec(iso || "");
    return match ? match[1] + ":" + match[2] : "";
  }

  function formatTimeSeconds(iso) {
    const match = /T(\d{2}):(\d{2}):(\d{2})/.exec(iso || "");
    return match ? match[1] + ":" + match[2] + ":" + match[3] : "";
  }

  function formatDateCN(value) {
    let date;
    if (value && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
      const parts = value.split("-").map(Number);
      date = new Date(parts[0], parts[1] - 1, parts[2]);
    } else {
      date = new Date();
    }
    if (Number.isNaN(date.getTime())) return value || "";
    return date.toLocaleDateString("zh-CN", {
      year: "numeric",
      month: "long",
      day: "numeric",
      weekday: "long",
    });
  }

  function statusLabel(status) {
    return STATUS_LABELS[status] || "未签";
  }

  function statusClass(status) {
    return "status " + (status || "none");
  }

  function statusBadge(status) {
    return el("span", { class: statusClass(status), text: statusLabel(status) });
  }

  function uuid() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    const bytes = new Uint8Array(16);
    if (window.crypto && typeof window.crypto.getRandomValues === "function") {
      window.crypto.getRandomValues(bytes);
    } else {
      for (let i = 0; i < bytes.length; i += 1) {
        bytes[i] = Math.floor(Math.random() * 256);
      }
    }
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.prototype.map
      .call(bytes, function (b) {
        return b.toString(16).padStart(2, "0");
      })
      .join("");
    return (
      hex.slice(0, 8) +
      "-" +
      hex.slice(8, 12) +
      "-" +
      hex.slice(12, 16) +
      "-" +
      hex.slice(16, 20) +
      "-" +
      hex.slice(20)
    );
  }

  function setBusy(button, busy, busyText) {
    if (!button) return;
    if (busy) {
      button.dataset.originalText = button.textContent;
      button.textContent = busyText || "处理中…";
      button.disabled = true;
    } else {
      button.textContent = button.dataset.originalText || button.textContent;
      button.disabled = false;
    }
  }

  window.Checkin = {
    api: api,
    el: el,
    toast: toast,
    formatTime: formatTime,
    formatTimeSeconds: formatTimeSeconds,
    formatDateCN: formatDateCN,
    statusLabel: statusLabel,
    statusBadge: statusBadge,
    statusClass: statusClass,
    uuid: uuid,
    setBusy: setBusy,
  };
})();
