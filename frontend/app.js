let state = {
  overview: null,
  authMethod: "CARD",
  session: null, // { student, active_borrow, active_locker, can_borrow_new, can_use_locker_new }
};

function showToast(msg, type = "info") {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast ${type}`;
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add("hidden"), 5000);
}

async function api(url, method = "GET", body = null) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) {
    const msg = data?.detail?.message || data?.detail || "Có lỗi xảy ra";
    throw new Error(msg);
  }
  return data;
}

// --- Tabs ---
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

// --- Auth mode toggle ---
document.getElementById("authModeCard").addEventListener("click", () => {
  state.authMethod = "CARD";
  document.getElementById("authModeCard").classList.add("active");
  document.getElementById("authModeOtp").classList.remove("active");
  document.getElementById("btnRequestOtp").classList.add("hidden");
  document.getElementById("otpGroup").classList.add("hidden");
});

document.getElementById("authModeOtp").addEventListener("click", () => {
  state.authMethod = "OTP";
  document.getElementById("authModeOtp").classList.add("active");
  document.getElementById("authModeCard").classList.remove("active");
  document.getElementById("btnRequestOtp").classList.remove("hidden");
  document.getElementById("otpGroup").classList.remove("hidden");
});

document.getElementById("selectSlotMode").addEventListener("change", (e) => {
  document.getElementById("manualSlotAGroup").classList.toggle("hidden", e.target.value !== "MANUAL");
});

// --- Load Overview ---
async function refreshOverview() {
  try {
    const ov = await api("/api/overview");
    state.overview = ov;
    renderOverview(ov);

    // Nếu đang đăng nhập, đồng bộ lại phiên hiện tại của user
    if (state.session?.student?.mssv) {
      const mssv = state.session.student.mssv;
      const st = ov.students.find((s) => s.mssv === mssv);
      const ab = ov.borrow_transactions.find(
        (t) => t.mssv === mssv && ["PENDING_PAYMENT", "AWAITING_PICKUP", "ACTIVE", "OVERDUE"].includes(t.status)
      ) || null;
      const al = ov.locker_sessions.find(
        (l) => l.mssv === mssv && ["AWAITING_DEPOSIT", "CHARGING_IN_LOCKER"].includes(l.status)
      ) || null;
      state.session = {
        ...state.session,
        student: st || state.session.student,
        active_borrow: ab,
        active_locker: al,
      };
      renderUserSection();
    }
  } catch (err) {
    console.error(err);
  }
}

function statusLabel(st) {
  const map = {
    READY: "Sẵn sàng",
    CHARGING: "Đang sạc bù",
    EMPTY: "Trống",
    RESERVED: "Đang giữ (chờ QR)",
    AWAITING_PICKUP: "Mở khóa (chờ lấy)",
    AWAITING_DEPOSIT: "Mở tủ (chờ đặt máy)",
    CHARGING_IN_LOCKER: "Đang sạc trong tủ",
    DOOR_WARNING: "⚠️ Cửa chưa đóng!",
  };
  return map[st] || st;
}

function renderOverview(ov) {
  document.getElementById("simClock").textContent = new Date(ov.sim_now).toLocaleString("vi-VN");
  document.getElementById("zoneASummary").textContent =
    `Sẵn sàng >70%: ${ov.stats.zone_a_ready}/${ov.stats.zone_a_total} | Đang sạc: ${ov.stats.zone_a_charging} | Trống: ${ov.stats.zone_a_empty}`;
  document.getElementById("zoneBSummary").textContent =
    `Trống: ${ov.stats.zone_b_empty}/${ov.stats.zone_b_total} | Đang sạc tại chỗ: ${ov.stats.zone_b_charging}`;

  // Student quick chips
  const chipsEl = document.getElementById("studentChips");
  chipsEl.innerHTML = ov.students
    .map(
      (s) =>
        `<span class="chip" onclick="document.getElementById('inputIdent').value='${s.mssv}'">${s.mssv} (${s.full_name.split(" ").pop()} - ${s.wallet_balance.toLocaleString()}đ)</span>`
    )
    .join("");

  // Zone A Grid
  const zoneA = ov.slots.filter((s) => s.zone === "A");
  document.getElementById("zoneAGrid").innerHTML = zoneA
    .map((s) => {
      const socHtml =
        s.soc !== null && s.soc !== undefined
          ? `<div class="slot-meta">${s.powerbank_id} • <strong>${s.soc}%</strong></div>
             <div class="bar"><div class="bar-fill" style="width:${s.soc}%"></div></div>`
          : `<div class="slot-meta">Ngăn trống</div>`;
      return `<div class="slot st-${s.status}">
        <div class="slot-id"><span>${s.slot_id}</span><span>${s.door_closed ? "🔒" : "🔓"}</span></div>
        <div class="slot-status">${statusLabel(s.status)}</div>
        ${socHtml}
      </div>`;
    })
    .join("");

  // Zone B Grid
  const zoneB = ov.slots.filter((s) => s.zone === "B");
  document.getElementById("zoneBGrid").innerHTML = zoneB
    .map((s) => {
      const owner = s.assigned_mssv ? `SV: ${s.assigned_mssv}${s.pin_hash ? " • PIN" : ""}` : "Sẵn sàng gửi máy";
      return `<div class="slot st-${s.status}">
        <div class="slot-id"><span>${s.slot_id}</span><span>${s.door_closed ? "🪟🔒" : "🪟🔓"}</span></div>
        <div class="slot-status">${statusLabel(s.status)}</div>
        <div class="slot-meta">${owner}</div>
      </div>`;
    })
    .join("");

  // Select dropdowns
  const eligibleA = zoneA.filter((s) => s.status === "READY" && (s.soc || 0) > ov.parameters.min_dispense_soc);
  document.getElementById("selectManualSlotA").innerHTML = eligibleA.length
    ? eligibleA.map((s) => `<option value="${s.slot_id}">${s.slot_id} — ${s.powerbank_id} (${s.soc}%)</option>`).join("")
    : `<option value="">Không có ngăn &gt;70%</option>`;

  const emptyB = zoneB.filter((s) => s.status === "EMPTY");
  document.getElementById("selectLockerSlotB").innerHTML =
    `<option value="">Tự động chọn ngăn tủ kính trống</option>` +
    emptyB.map((s) => `<option value="${s.slot_id}">${s.slot_id} (Trống)</option>`).join("");

  // Simulator dropdowns
  const withPbA = zoneA.filter((s) => s.powerbank_id);
  document.getElementById("simSocSlot").innerHTML = withPbA
    .map((s) => `<option value="${s.slot_id}">${s.slot_id} (${s.powerbank_id} - ${s.soc}%)</option>`)
    .join("");

  const pendingQr = ov.borrow_transactions.find((t) => t.status === "PENDING_PAYMENT");
  if (pendingQr && !document.getElementById("simOrderId").value) {
    document.getElementById("simOrderId").value = pendingQr.order_id;
  }

  // Admin Logs
  document.getElementById("emailLogsContainer").innerHTML = ov.email_logs.length
    ? ov.email_logs
        .map(
          (e) => `<div class="log-item sev-INFO">
            <div class="log-meta"><strong>${e.recipient_email}</strong><span>${e.delivery_mode}</span></div>
            <div><strong>${e.subject}</strong></div>
            <div style="white-space:pre-line;margin-top:4px;color:#334155;">${e.body}</div>
          </div>`
        )
        .join("")
    : `<p class="hint">Chưa có email nào được gửi.</p>`;

  document.getElementById("systemLogsContainer").innerHTML = ov.system_logs
    .map(
      (l) => `<div class="log-item sev-${l.severity}">
        <div class="log-meta"><strong>[${l.direction}] ${l.event_type}</strong><span>${new Date(l.created_at).toLocaleTimeString("vi-VN")}</span></div>
        <div>${l.message}</div>
      </div>`
    )
    .join("");

  document.getElementById("borrowTableBody").innerHTML = ov.borrow_transactions
    .map(
      (t) => `<tr>
        <td><code>${t.order_id}</code></td><td>${t.mssv}</td><td>${t.slot_id}</td><td>${t.powerbank_id}</td>
        <td>${t.payment_method} (${t.payment_status})</td><td><strong>${t.status}</strong></td>
        <td>${t.return_slot_id ? `${t.return_slot_id} (${t.return_soc}%)` : "-"}</td>
      </tr>`
    )
    .join("");

  document.getElementById("lockerTableBody").innerHTML = ov.locker_sessions
    .map(
      (l) => `<tr>
        <td><code>${l.session_code}</code></td><td>${l.mssv}</td><td>${l.slot_id}</td>
        <td>${l.pin_hash ? "Có PIN" : "Chỉ thẻ SV"}</td><td><strong>${l.status}</strong></td>
        <td>${new Date(l.started_at).toLocaleTimeString("vi-VN")}</td>
        <td>${l.ended_at ? new Date(l.ended_at).toLocaleTimeString("vi-VN") : "-"}</td>
      </tr>`
    )
    .join("");
}

function renderUserSection() {
  const s = state.session;
  if (!s) return;
  const st = s.student;
  const banner = document.getElementById("userBanner");
  banner.className = `user-banner ${st.is_blocked ? "blocked" : ""}`;
  banner.innerHTML = `
    <div><strong>Xin chào ${st.full_name}</strong> (${st.mssv}) — Ví SV: <strong>${st.wallet_balance.toLocaleString()}đ</strong></div>
    <div style="font-size:12px;color:#475569;">Email: ${st.email} ${st.is_blocked ? " | ⚠️ TÀI KHOẢN ĐANG TẠM KHÓA MƯỢN MỚI DO QUÁ HẠN" : ""}</div>
  `;

  // Active Borrow Card (Hướng 1)
  const bCard = document.getElementById("activeBorrowCard");
  const ab = s.active_borrow;
  if (!ab) {
    bCard.classList.add("hidden");
  } else {
    bCard.classList.remove("hidden");
    const emptyA = state.overview.slots.filter((sl) => sl.zone === "A" && sl.status === "EMPTY");
    if (ab.status === "PENDING_PAYMENT") {
      document.getElementById("simOrderId").value = ab.order_id;
      bCard.innerHTML = `
        <h3>💳 [Hướng 1] Đang chờ thanh toán QR — Ngăn ${ab.slot_id}</h3>
        <div class="qr-box">
          <div><strong>Quét mã VietQR — 5.000đ (Hạn 120 giây)</strong></div>
          <div class="qr-code-text">VIETQR|TRAMSAC_HUST|${ab.order_id}|5000</div>
        </div>
        <div class="row">
          <button class="btn btn-primary" onclick="simWebhook(5000, 'PAID', '${ab.order_id}')">✅ Giả lập đã chuyển khoản 5.000đ</button>
          <button class="btn btn-danger" onclick="simWebhook(2000, 'PAID', '${ab.order_id}')">❌ Thử chuyển sai tiền (2.000đ)</button>
        </div>
      `;
    } else if (ab.status === "AWAITING_PICKUP") {
      bCard.innerHTML = `
        <h3>🔓 [Hướng 1] Ngăn ${ab.slot_id} ĐÃ MỞ — Vui lòng lấy củ sạc ${ab.powerbank_id} trong 30 giây!</h3>
        <div class="row" style="margin-top:8px;">
          <button class="btn btn-primary" onclick="confirmPickup('${ab.order_id}')">✋ Xác nhận đã rút củ sạc ra khỏi ngăn</button>
          <button class="btn btn-warning" onclick="simAdvanceTime(35)">⏱️ Giả lập quên lấy quá 30s (Hủy &amp; Hoàn tiền)</button>
        </div>
      `;
    } else {
      const slotOpts = emptyA.map((sl) => `<option value="${sl.slot_id}">${sl.slot_id} (Trống)</option>`).join("");
      bCard.innerHTML = `
        <h3>🔋 [Hướng 1] Đang mượn củ sạc <code>${ab.powerbank_id}</code> (${ab.status})</h3>
        <p class="hint">Trả sạc vào ngăn trống Khu A (nhập % pin giả lập; &lt;90% sẽ tự động sạc bù):</p>
        <div class="row" style="margin-bottom:8px;">
          <select id="retSlotId">${slotOpts || '<option value="">Hết ngăn trống</option>'}</select>
          <input id="retPbId" type="text" value="${ab.powerbank_id}" placeholder="Mã củ sạc" />
          <input id="retSoc" type="number" min="0" max="100" value="55" title="% Pin hiện tại" />
        </div>
        <div class="row">
          <button class="btn btn-primary" onclick="submitReturn(true)">✅ Trả sạc &amp; Đóng cửa</button>
          <button class="btn btn-warning" onclick="submitReturn(false)">⚠️ Thử trả nhưng chưa đóng cửa</button>
          <button class="btn btn-danger" onclick="submitReturnForeign()">🚫 Thử đặt vật lạ (sai mã pin)</button>
        </div>
      `;
    }
  }

  // Active Locker Card (Hướng 2)
  const lCard = document.getElementById("activeLockerCard");
  const al = s.active_locker;
  if (!al) {
    lCard.classList.add("hidden");
  } else {
    lCard.classList.remove("hidden");
    lCard.className = "subcard locker-active";
    if (al.status === "AWAITING_DEPOSIT") {
      lCard.innerHTML = `
        <h3>🪟 [Hướng 2] Ngăn tủ kính ${al.slot_id} ĐÃ MỞ — Cắm dây sạc &amp; đóng kín cửa</h3>
        <div class="row" style="margin-top:8px;">
          <button class="btn btn-accent" onclick="confirmLocker('${al.session_code}', true, true)">🔒 Xác nhận đã cắm máy &amp; Đóng kín cửa</button>
          <button class="btn btn-warning" onclick="confirmLocker('${al.session_code}', true, false)">⚠️ Thử quên đóng cửa tủ</button>
        </div>
      `;
    } else {
      lCard.innerHTML = `
        <h3>🔒 [Hướng 2] Thiết bị đang sạc an toàn trong tủ kính <code>${al.slot_id}</code></h3>
        <p class="hint">Khi quay lại nhận máy, xác thực lại thẻ SV${al.pin_hash ? " + mã PIN bảo vệ" : ""}:</p>
        <div class="row">
          ${al.pin_hash ? '<input id="retrievePin" type="password" maxlength="4" placeholder="Nhập mã PIN 4 số" />' : ""}
          <button class="btn btn-accent" onclick="retrieveLocker('${al.slot_id}')">🔓 Mở tủ kính lấy thiết bị</button>
        </div>
      `;
    }
  }
}

// --- Actions ---
document.getElementById("btnRequestOtp").addEventListener("click", async () => {
  try {
    const res = await api("/api/auth/request-otp", "POST", { identifier: document.getElementById("inputIdent").value });
    document.getElementById("inputOtp").value = res.otp_preview_for_demo;
    showToast(`Đã gửi OTP: ${res.otp_preview_for_demo} (xem thêm ở Email Log)`, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
  }
});

document.getElementById("btnLogin").addEventListener("click", async () => {
  try {
    const payload = {
      identifier: document.getElementById("inputIdent").value,
      method: state.authMethod,
      otp: state.authMethod === "OTP" ? document.getElementById("inputOtp").value : null,
    };
    const res = await api("/api/auth/login", "POST", payload);
    state.session = res;
    document.getElementById("authSection").classList.add("hidden");
    document.getElementById("userSection").classList.remove("hidden");
    document.getElementById("btnLogout").classList.remove("hidden");
    showToast(`Xác thực thành công: ${res.student.full_name}`, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
    await refreshOverview();
  }
});

document.getElementById("btnLogout").addEventListener("click", () => {
  state.session = null;
  document.getElementById("authSection").classList.remove("hidden");
  document.getElementById("userSection").classList.add("hidden");
  document.getElementById("btnLogout").classList.add("hidden");
});

document.getElementById("btnStartBorrow").addEventListener("click", async () => {
  try {
    const res = await api("/api/borrow/initiate", "POST", {
      mssv: state.session.student.mssv,
      payment_method: document.getElementById("selectPaymentMethod").value,
      slot_mode: document.getElementById("selectSlotMode").value,
      preferred_slot_id: document.getElementById("selectManualSlotA").value || null,
    });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
  }
});

window.simWebhook = async (amount, status, orderIdOverride = null) => {
  try {
    const oid = orderIdOverride || document.getElementById("simOrderId").value;
    const res = await api("/api/borrow/payment-webhook", "POST", { order_id: oid, amount, paid_status: status });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
    await refreshOverview();
  }
};

window.confirmPickup = async (orderId) => {
  try {
    const res = await api("/api/borrow/confirm-pickup", "POST", { order_id: orderId });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
  }
};

window.submitReturn = async (doorClosed) => {
  try {
    const res = await api("/api/borrow/return", "POST", {
      mssv: state.session.student.mssv,
      slot_id: document.getElementById("retSlotId").value,
      powerbank_id: document.getElementById("retPbId").value,
      measured_soc: Number(document.getElementById("retSoc").value),
      door_closed: doorClosed,
    });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
    await refreshOverview();
  }
};

window.submitReturnForeign = async () => {
  try {
    await api("/api/borrow/return", "POST", {
      mssv: state.session.student.mssv,
      slot_id: document.getElementById("retSlotId").value,
      powerbank_id: "VAT-LA-KHONG-HOP-LE",
      measured_soc: 80,
      door_closed: true,
    });
  } catch (e) {
    showToast(e.message, "err");
    await refreshOverview();
  }
};

document.getElementById("btnStartLocker").addEventListener("click", async () => {
  try {
    const res = await api("/api/locker/start", "POST", {
      mssv: state.session.student.mssv,
      pin: document.getElementById("inputLockerPin").value || null,
      preferred_slot_id: document.getElementById("selectLockerSlotB").value || null,
    });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
  }
});

window.confirmLocker = async (code, deviceConnected, doorClosed) => {
  try {
    const res = await api("/api/locker/confirm", "POST", {
      session_code: code,
      device_connected: deviceConnected,
      door_closed: doorClosed,
    });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
    await refreshOverview();
  }
};

window.retrieveLocker = async (slotId) => {
  try {
    const pinEl = document.getElementById("retrievePin");
    const res = await api("/api/locker/retrieve", "POST", {
      slot_id: slotId,
      mssv: state.session.student.mssv,
      pin: pinEl ? pinEl.value : null,
    });
    showToast(res.message, "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
    await refreshOverview();
  }
};

window.simAdvanceTime = async (seconds) => {
  try {
    const res = await api("/api/simulator/advance-time", "POST", { seconds });
    showToast(`Đã tua nhanh +${seconds}s. Kết quả quét: ${JSON.stringify(res.checks)}`, "info");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
  }
};

document.getElementById("btnSimSetSoc").addEventListener("click", async () => {
  try {
    await api("/api/simulator/set-soc", "POST", {
      slot_id: document.getElementById("simSocSlot").value,
      soc: Number(document.getElementById("simSocValue").value),
    });
    showToast("Đã cập nhật mức pin SoC!", "ok");
    await refreshOverview();
  } catch (e) {
    showToast(e.message, "err");
  }
});

document.getElementById("btnSimInvalidCard").addEventListener("click", async () => {
  try {
    await api("/api/auth/login", "POST", { identifier: "BANK-9999", method: "CARD" });
  } catch (e) {
    showToast("Đã chặn thành công: " + e.message, "ok");
    await refreshOverview();
  }
});

document.getElementById("btnSimRapidTap").addEventListener("click", async () => {
  try {
    await api("/api/auth/login", "POST", { identifier: "20241002", method: "CARD" });
    await api("/api/auth/login", "POST", { identifier: "20241002", method: "CARD" });
  } catch (e) {
    showToast("Đã chặn quẹt lặp: " + e.message, "ok");
    await refreshOverview();
  }
});

document.getElementById("btnSimWrongLockerOwner").addEventListener("click", async () => {
  const occupied = state.overview?.slots?.find((s) => s.zone === "B" && s.status === "CHARGING_IN_LOCKER");
  if (!occupied) {
    showToast("Chưa có ngăn tủ kính nào đang gửi máy để test (hãy gửi máy ở Hướng 2 trước).", "err");
    return;
  }
  const intruder = occupied.assigned_mssv === "20241001" ? "20241002" : "20241001";
  try {
    await api("/api/locker/retrieve", "POST", { slot_id: occupied.slot_id, mssv: intruder });
  } catch (e) {
    showToast(`Bảo mật hoạt động tốt! ${e.message}`, "ok");
    await refreshOverview();
  }
});

document.getElementById("btnResetDemo").addEventListener("click", async () => {
  await api("/api/simulator/reset", "POST");
  state.session = null;
  document.getElementById("authSection").classList.remove("hidden");
  document.getElementById("userSection").classList.add("hidden");
  document.getElementById("btnLogout").classList.add("hidden");
  document.getElementById("simOrderId").value = "";
  showToast("Đã reset toàn bộ dữ liệu 18 ngăn về mặc định.", "info");
  await refreshOverview();
});

refreshOverview();
setInterval(refreshOverview, 5000);
