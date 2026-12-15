/* NVIDIA GB200 Log Collector, Generator & AI Triage - Frontend Controller */
(() => {
  "use strict";

  const state = {
    activePlatform: "gb200",
    queuedFiles: [],
    currentDiagnosis: null,
    selectedExcerpts: new Set(),
    lastGenerated: null,
    streamTimer: null,
    chatHistory: [],
    customChatContext: "",
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg, type = "info") {
    const container = $("toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 3600);
  }

  function severityBadge(sev) {
    const s = (sev || "INFO").toUpperCase();
    const cls =
      s === "HIGH"
        ? "badge-high"
        : s === "MEDIUM"
        ? "badge-medium"
        : s === "LOW"
        ? "badge-low"
        : "badge-info";
    return `<span class="badge ${cls}">${escapeHtml(s)}</span>`;
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function todayLocalYmd(d = new Date()) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  function formatLocalIso(d = new Date()) {
    const pad = (n) => String(n).padStart(2, "0");
    const offMin = -d.getTimezoneOffset();
    const sign = offMin >= 0 ? "+" : "-";
    const abs = Math.abs(offMin);
    const tz = `${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
    return `${todayLocalYmd(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}${tz}`;
  }

  async function parseApiResponse(resp) {
    const raw = await resp.text();
    let data = null;
    try {
      data = raw ? JSON.parse(raw) : null;
    } catch (_) {
      data = null;
    }
    if (!resp.ok) {
      const detail =
        (data && (data.detail || data.message)) ||
        (raw && raw.slice(0, 260)) ||
        `HTTP ${resp.status} ${resp.statusText}`;
      throw new Error(detail);
    }
    if (!data || typeof data !== "object") {
      throw new Error("Respons server bukan JSON yang valid.");
    }
    return data;
  }

  let loadingTimer = null;
  function setDiagnosisLoading(active, label = "Menganalisa & Triase Log GB200...") {
    if (loadingTimer) {
      clearInterval(loadingTimer);
      loadingTimer = null;
    }
    $("diagnosisError").hidden = true;
    if (!active) {
      $("diagnosisLoading").hidden = true;
      return;
    }
    const startMs = Date.now();
    $("diagnosisEmpty").hidden = true;
    $("diagnosisContent").hidden = true;
    $("diagnosisLoading").hidden = false;
    $("diagLoadingTitle").textContent = label;
    $("diagLoadingSub").textContent =
      "Mengekstrak arsip, mencocokkan Xid-Catalog.xlsx & menyusun SOP Action Taken (0s)";
    loadingTimer = setInterval(() => {
      const sec = Math.floor((Date.now() - startMs) / 1000);
      $("diagLoadingSub").textContent =
        `Mengekstrak arsip, mencocokkan Xid-Catalog.xlsx & menyusun SOP Action Taken (${sec}s)`;
    }, 1000);
  }

  function showDiagnosisError(msg) {
    setDiagnosisLoading(false);
    $("diagnosisError").hidden = false;
    $("diagErrorMsg").textContent = msg;
    if (!state.currentDiagnosis) {
      $("diagnosisEmpty").hidden = false;
    } else {
      $("diagnosisContent").hidden = false;
    }
  }

  // Tabs & Sidebar Platform Navigation
  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    $("tabDashboard")?.classList.toggle("active", tabName === "dashboard");
    $("tabTriage").classList.toggle("active", tabName === "triage");
    $("tabGenChat").classList.toggle("active", tabName === "genchat");
    if (tabName === "dashboard") loadDashboard();
  }

  function applyPlatformContext(platform) {
    if (!platform || platform === "all") return;
    state.activePlatform = platform;
    if (platform === "kaytus") {
      if ($("rackIdentityInput").value === "CGK3A-RACK04-TRAY02") {
        $("rackIdentityInput").value = "KAYTUS-NF5468-NODE01";
      }
      if ($("genRackInput").value === "CGK3A-RACK04-TRAY02") {
        $("genRackInput").value = "KAYTUS-NF5468-NODE01";
      }
      $("testSampleBtn").textContent = "Uji Sample KAYTUS";
      if ($("genPanelTitle")) $("genPanelTitle").textContent = "Live Log Generator KAYTUS Server (Real-Time)";
      if ($("genScenarioLabel")) $("genScenarioLabel").textContent = "Skenario Insiden KAYTUS Server";
      if ($("sopSectionTitle")) $("sopSectionTitle").textContent = "Urutan SOP & Action Taken (KAYTUS SOP & SNMP Trap V1.0)";
      if ($("chatbotTitle")) $("chatbotTitle").textContent = "Chatbot AI Teknis KAYTUS Server";
      if ($("chatbotSubtitle")) $("chatbotSubtitle").textContent = "Terintegrasi Gemini API + Konteks SNMP Trap & OID Library V1.0";
      if ($("chatInput")) $("chatInput").placeholder = "Tanyakan soal SNMP Trap, OID, SEL, SDR, atau SOP KAYTUS...";
    } else {
      if ($("rackIdentityInput").value === "KAYTUS-NF5468-NODE01") {
        $("rackIdentityInput").value = "CGK3A-RACK04-TRAY02";
      }
      if ($("genRackInput").value === "KAYTUS-NF5468-NODE01") {
        $("genRackInput").value = "CGK3A-RACK04-TRAY02";
      }
      $("testSampleBtn").textContent = "Uji Sample GB200";
      if ($("genPanelTitle")) $("genPanelTitle").textContent = "Live Log Generator GB200 (Real-Time)";
      if ($("genScenarioLabel")) $("genScenarioLabel").textContent = "Skenario Insiden GB200";
      if ($("sopSectionTitle")) $("sopSectionTitle").textContent = "Urutan SOP & Action Taken (Xid-Catalog.xlsx)";
      if ($("chatbotTitle")) $("chatbotTitle").textContent = "Chatbot AI Teknis GB200";
      if ($("chatbotSubtitle")) $("chatbotSubtitle").textContent = "Terintegrasi Gemini API + Konteks Xid-Catalog.xlsx & Diagnosa Aktif";
      if ($("chatInput")) $("chatInput").placeholder = "Tanyakan soal XID, SEL, SDR, atau langkah SOP pemulihan...";
    }
    loadScenarios(platform);
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nav = btn.dataset.nav;
      const plat = btn.dataset.platform;
      document.querySelectorAll(".side-nav-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.nav === nav && b.dataset.platform === plat);
      });
      applyPlatformContext(plat);
      switchTab(nav);
    });
  });

  async function loadDashboard() {
    try {
      const resp = await fetch("/api/dashboard/summary");
      const data = await resp.json();
      $("kpiTotal").textContent = String(data.total_diagnoses ?? 0);
      $("kpiHigh").textContent = String(data.severity_counts?.HIGH ?? 0);
      $("kpiGb200").textContent = String(data.platform_counts?.gb200 ?? 0);
      $("kpiKaytus").textContent = String(data.platform_counts?.kaytus ?? 0);

      const recent = data.recent || [];
      if (!recent.length) {
        $("dashRecentList").innerHTML = `<div class="empty-state compact">Belum ada diagnosa tersimpan.</div>`;
        return;
      }
      $("dashRecentList").innerHTML = recent
        .map(
          (it) => `
        <div class="history-item" data-dash-id="${escapeHtml(it.id)}" style="margin-bottom:8px;">
          <div class="history-main">
            <div class="history-top">
              ${severityBadge(it.overall_severity)}
              <span class="history-rack">${escapeHtml(it.rack_identity)}</span>
              ${(it.xid_codes || []).map((c) => `<span class="badge cat-badge">XID ${c}</span>`).join("")}
            </div>
            <div class="history-sub">${escapeHtml(String(it.executive_summary_short || "").replace(/\*\*/g, ""))}</div>
          </div>
          <span class="history-time">${escapeHtml(it.created_at.replace("T", " ").slice(0, 19))}</span>
        </div>`
        )
        .join("");

      $("dashRecentList").querySelectorAll("[data-dash-id]").forEach((el) => {
        el.addEventListener("click", async () => {
          const res = await fetch(`/api/history/${encodeURIComponent(el.dataset.dashId)}`);
          if (res.ok) {
            renderDiagnosis(await res.json());
            switchTab("triage");
          }
        });
      });
    } catch (_) {}
  }

  $("refreshDashBtn")?.addEventListener("click", loadDashboard);

  // Evidence sub-tabs
  document.querySelectorAll(".ev-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.ev;
      document.querySelectorAll(".ev-tab").forEach((b) => b.classList.toggle("active", b === btn));
      $("evPaneXids").classList.toggle("active", target === "xids");
      $("evPaneSelSdr").classList.toggle("active", target === "selsdr");
      $("evPaneFiles").classList.toggle("active", target === "files");
    });
  });

  // File Queue & Dropzone
  function renderQueuedFiles() {
    const wrap = $("queuedFilesWrap");
    const list = $("queuedFilesList");
    if (!state.queuedFiles.length) {
      wrap.hidden = true;
      list.innerHTML = "";
      return;
    }
    wrap.hidden = false;
    $("queuedFilesCount").textContent = `${state.queuedFiles.length} file dipilih`;
    list.innerHTML = state.queuedFiles
      .map(
        (f, idx) => `
      <li>
        <span class="queued-name" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</span>
        <span>
          <small style="color:#657999;margin-right:8px;">${formatBytes(f.size)}</small>
          <button type="button" class="btn-text-danger" data-rm="${idx}">✕</button>
        </span>
      </li>`
      )
      .join("");
    list.querySelectorAll("[data-rm]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.queuedFiles.splice(Number(btn.dataset.rm), 1);
        renderQueuedFiles();
      });
    });
  }

  function addFiles(fileList) {
    for (const f of fileList) {
      state.queuedFiles.push(f);
    }
    renderQueuedFiles();
  }

  const dropzone = $("dropzone");
  const fileInput = $("fileInput");
  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", (e) => {
    if (e.target.files?.length) addFiles(e.target.files);
    fileInput.value = "";
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("drag-over");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag-over"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("drag-over");
    if (e.dataTransfer?.files?.length) addFiles(e.dataTransfer.files);
  });
  $("clearFilesBtn").addEventListener("click", () => {
    state.queuedFiles = [];
    renderQueuedFiles();
  });

  // Render Diagnosis Result
  function renderDiagnosis(diag) {
    setDiagnosisLoading(false);
    $("diagnosisError").hidden = true;
    state.currentDiagnosis = diag;
    state.selectedExcerpts.clear();
    updateChatContextBanner();

    const files = Array.isArray(diag.files) ? diag.files : [];
    const xidEvents = Array.isArray(diag.xid_events) ? diag.xid_events : [];
    const selEvents = Array.isArray(diag.sel_events) ? diag.sel_events : [];
    const sdrReadings = Array.isArray(diag.sdr_readings) ? diag.sdr_readings : [];

    $("diagnosisEmpty").hidden = true;
    $("diagnosisContent").hidden = false;
    $("sendToChatBtn").disabled = false;
    $("exportDiagJsonBtn").disabled = false;

    $("diagTitle").textContent = `Hasil Diagnosa • ${diag.rack_identity || "-"}`;
    $("diagMeta").innerHTML = `
      <span class="meta-chip">${escapeHtml(diag.created_at || "-")}</span>
      <span class="meta-chip">${files.length} file</span>
      <span class="meta-chip">${xidEvents.length} XID</span>
      <span class="meta-chip">${selEvents.length} SEL • ${sdrReadings.length} SDR</span>
      <span class="meta-chip">AI: ${escapeHtml(diag.ai_mode || "local_fallback")} (${escapeHtml(diag.ai_model || "-")})</span>
      ${diag.filter_date ? `<span class="meta-chip">Filter Tanggal: ${escapeHtml(diag.filter_date)}</span>` : ""}
    `;

    const redText = diag.redaction?.redaction_enabled
      ? `Redaksi IP/MAC Aktif (IPv4: ${diag.redaction.ipv4_masked}, IPv6: ${diag.redaction.ipv6_masked}, MAC: ${diag.redaction.mac_masked})`
      : "Redaksi IP/MAC Dinonaktifkan (Internal)";

    const catHtml = (diag.categories || [])
      .map((c) => `<span class="badge cat-badge">${escapeHtml(c)}</span>`)
      .join("");

    $("diagBadgesBar").innerHTML = `
      <div class="badge-row">
        ${severityBadge(diag.overall_severity)}
        ${catHtml}
      </div>
      <span class="meta-chip">${escapeHtml(redText)}</span>
    `;

    $("execSummaryBox").textContent = diag.executive_summary || "-";
    $("rootCauseBox").textContent = diag.root_cause_diagnosis || "-";

    // Policy Matches
    const pmWrap = $("policyMatchContainer");
    if (diag.policy_matches?.length) {
      pmWrap.innerHTML = diag.policy_matches
        .map(
          (pm) => `
        <div class="policy-box">
          <strong>XID Parsing Policy Match (Priority #${pm.priority_order})</strong>:
          <code>${escapeHtml(pm.category)}</code> / <code>${escapeHtml(pm.sub_category)}</code>
          • Job Disruption: <strong>${escapeHtml(pm.job_disruption)}</strong><br/>
          <span>In-Op: <code>${escapeHtml(pm.in_operation_action)}</code> • Investigatory: <code>${escapeHtml(pm.investigatory_action)}</code></span>
          ${pm.xid_154_override ? `<br/><span>XID 154 Override: <code>${escapeHtml(pm.xid_154_override)}</code></span>` : ""}
        </div>`
        )
        .join("");
    } else {
      pmWrap.innerHTML = "";
    }

    // XID 144-150 Decode table
    const decWrap = $("decode144Container");
    if (diag.xid_144_150_decodes?.length) {
      decWrap.innerHTML = `
        <div class="data-table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>XID</th>
                <th>Subcode</th>
                <th>Link</th>
                <th>IntrInfo / ErrStatus</th>
                <th>Versi &amp; Severity</th>
                <th>HW/SW &amp; Dampak</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${diag.xid_144_150_decodes
                .map(
                  (d) => `
                <tr>
                  <td><strong>${d.xid}</strong></td>
                  <td><code>${escapeHtml(d.subcode)}</code></td>
                  <td>${d.link ?? "-"}</td>
                  <td><code>${escapeHtml(d.intr_info || "-")}</code><br/><small>${escapeHtml(d.error_status || "-")}</small></td>
                  <td>${escapeHtml(d.matched_version)}<br/><strong>${escapeHtml(d.severity)}</strong></td>
                  <td>${escapeHtml(d.hw_sw)}<br/><small>${escapeHtml(d.local_remote)}</small></td>
                  <td><code>${escapeHtml(d.in_operation_action)}</code> / <code>${escapeHtml(d.investigatory_action)}</code></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>`;
    } else {
      decWrap.innerHTML = "";
    }

    // SOP Timeline
    const phaseLabel = {
      IN_OPERATION: "Tenant In-Operation (Pemulihan Cepat)",
      INVESTIGATORY: "Tenant Investigatory (Root Cause)",
      VERIFICATION: "Verifikasi Pasca-Pemulihan",
    };
    $("sopTimeline").innerHTML = (diag.sop_steps || [])
      .map(
        (st) => `
      <div class="sop-step ${escapeHtml(st.phase)}">
        <div class="sop-num">${st.step_number}</div>
        <div>
          <div class="sop-top">
            <span class="sop-title">${escapeHtml(st.title)}</span>
            <div class="badge-row">
              <span class="badge cat-badge">${escapeHtml(phaseLabel[st.phase] || st.phase)}</span>
              <span class="badge badge-info">${escapeHtml(st.guidance_class)}</span>
            </div>
          </div>
          <div class="sop-detail">${escapeHtml(st.action_detail)}</div>
          <div class="sop-foot">
            Sumber: ${escapeHtml(st.source_rule)}
            ${st.related_xids?.length ? ` • XID terkait: ${st.related_xids.map((x) => `#${x}`).join(", ")}` : ""}
          </div>
        </div>
      </div>`
      )
      .join("");

    // Evidence Tabs
    $("evCountXids").textContent = String(diag.xid_events.length);
    $("evCountSelSdr").textContent = String(diag.sel_events.length + diag.sdr_readings.length);
    $("evCountFiles").textContent = String(diag.files.length);

    if (diag.xid_events.length) {
      $("evPaneXids").innerHTML = `
        <div class="data-table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>Code</th><th>PCI BDF</th><th>Subcode / Link</th><th>Register</th><th>Sumber &amp; Baris Log</th></tr>
            </thead>
            <tbody>
              ${diag.xid_events
                .map(
                  (e) => `
                <tr>
                  <td><strong>${escapeHtml(e.xid_type)} ${e.code}</strong></td>
                  <td><code>${escapeHtml(e.pci_bdf || "-")}</code></td>
                  <td>${escapeHtml(e.subcode || "-")}${e.link !== null && e.link !== undefined ? ` (link ${e.link})` : ""}</td>
                  <td><code>${escapeHtml(e.intr_info || "-")}</code><br/><small>${escapeHtml(e.error_status || "")}</small></td>
                  <td><small>${escapeHtml(e.source_file)}</small><br/><code>${escapeHtml(e.raw_line)}</code></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>`;
    } else {
      $("evPaneXids").innerHTML = `<div class="empty-state compact">Tidak ada event XID terdeteksi.</div>`;
    }

    const selHtml = diag.sel_events.length
      ? `<h4>BMC IPMI SEL Events</h4>
         <div class="data-table-wrap"><table class="data-table">
         <thead><tr><th>ID</th><th>Waktu</th><th>Sensor</th><th>Deskripsi</th><th>Severity</th></tr></thead>
         <tbody>${diag.sel_events
           .map(
             (s) =>
               `<tr><td><code>${escapeHtml(s.record_id || "-")}</code></td><td>${escapeHtml(s.timestamp || "-")}</td><td>${escapeHtml(s.sensor)}</td><td>${escapeHtml(s.event_description)}</td><td>${severityBadge(s.severity)}</td></tr>`
           )
           .join("")}</tbody></table></div>`
      : `<p style="color:#657999;font-size:12px;">Tidak ada event SEL terdeteksi.</p>`;

    const sdrHtml = diag.sdr_readings.length
      ? `<h4 style="margin-top:14px;">Sensor Data Record (SDR)</h4>
         <div class="data-table-wrap"><table class="data-table">
         <thead><tr><th>Sensor</th><th>Reading</th><th>Status</th><th>Severity</th></tr></thead>
         <tbody>${diag.sdr_readings
           .map(
             (r) =>
               `<tr><td>${escapeHtml(r.sensor_name)}</td><td><strong>${escapeHtml(r.reading)} ${escapeHtml(r.unit)}</strong></td><td><code>${escapeHtml(r.status)}</code></td><td>${severityBadge(r.severity)}</td></tr>`
           )
           .join("")}</tbody></table></div>`
      : `<p style="color:#657999;font-size:12px;">Tidak ada pembacaan SDR terdeteksi.</p>`;

    $("evPaneSelSdr").innerHTML = selHtml + sdrHtml;

    $("evPaneFiles").innerHTML = diag.files
      .map(
        (f, i) => `
      <div class="excerpt-card">
        <div class="excerpt-head">
          <div>
            <strong>${escapeHtml(f.relative_path)}</strong>
            <span class="badge cat-badge" style="margin-left:6px;">${escapeHtml(f.detected_type)}</span>
            <small style="color:#657999;margin-left:6px;">${formatBytes(f.size_bytes)} • ${f.line_count} baris</small>
          </div>
          <label class="toggle-chip">
            <input type="checkbox" class="excerpt-chk" data-idx="${i}" /> Lampirkan ke Chatbot
          </label>
        </div>
        <pre class="log-codebox">${escapeHtml(f.snippet || "(kosong)")}</pre>
      </div>`
      )
      .join("");

    $("evPaneFiles").querySelectorAll(".excerpt-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        const idx = Number(chk.dataset.idx);
        const f = diag.files[idx];
        const block = `[FILE: ${f.relative_path}]\n${f.snippet}`;
        if (chk.checked) state.selectedExcerpts.add(block);
        else state.selectedExcerpts.delete(block);
        updateChatContextBanner();
      });
    });
  }

  function clearActiveDiagnosisView() {
    state.currentDiagnosis = null;
    state.selectedExcerpts.clear();
    updateChatContextBanner();
    $("diagnosisContent").hidden = true;
    $("diagnosisEmpty").hidden = false;
    $("diagnosisError").hidden = true;
    $("sendToChatBtn").disabled = true;
    $("exportDiagJsonBtn").disabled = true;
    $("diagTitle").textContent = "Hasil Analisa & Triase GB200";
    $("diagMeta").innerHTML = `<span class="meta-chip">Belum ada analisa aktif</span>`;
  }

  // History
  async function loadHistory() {
    const list = $("historyList");
    const clearAllBtn = $("clearHistoryBtn");
    try {
      const resp = await fetch("/api/history");
      const items = await resp.json();
      if (clearAllBtn) clearAllBtn.disabled = !items.length;
      const chatSel = $("chatRackSelect");
      if (chatSel) {
        if (!items.length) {
          chatSel.innerHTML = `<option value="">(Belum ada diagnosa)</option>`;
        } else {
          chatSel.innerHTML = items
            .map(
              (it) =>
                `<option value="${escapeHtml(it.id)}">${escapeHtml(it.rack_identity)} (${escapeHtml(it.overall_severity)} • ${it.created_at.slice(0, 16).replace("T", " ")})</option>`
            )
            .join("");
          if (state.currentDiagnosis?.id) {
            chatSel.value = state.currentDiagnosis.id;
          }
        }
      }
      if (!items.length) {
        list.innerHTML = `<div class="empty-state compact">Belum ada riwayat hasil diagnosa.</div>`;
        return;
      }
      list.innerHTML = items
        .map(
          (item) => {
            const cleanSummary = String(item.executive_summary_short || "")
              .replace(/\*\*/g, "")
              .replace(/`/g, "");
            return `
        <div class="history-item ${state.currentDiagnosis?.id === item.id ? "active" : ""}" data-id="${escapeHtml(item.id)}">
          <div class="history-main">
            <div class="history-top">
              ${severityBadge(item.overall_severity)}
              <span class="history-rack">${escapeHtml(item.rack_identity)}</span>
              ${item.xid_codes.map((c) => `<span class="badge cat-badge">XID ${c}</span>`).join("")}
            </div>
            <div class="history-sub">${escapeHtml(cleanSummary)}</div>
          </div>
          <div class="history-right">
            <span class="history-time">${escapeHtml(item.created_at.replace("T", " ").replace("Z", ""))}</span>
            <button type="button" class="btn-delete-item hist-del" data-del="${escapeHtml(item.id)}" title="Hapus hasil diagnosa ini">🗑 Hapus</button>
          </div>
        </div>`;
          }
        )
        .join("");

      list.querySelectorAll(".history-item").forEach((el) => {
        el.addEventListener("click", async (e) => {
          if (e.target.closest(".hist-del")) return;
          const id = el.dataset.id;
          const res = await fetch(`/api/history/${encodeURIComponent(id)}`);
          if (res.ok) {
            const diag = await res.json();
            renderDiagnosis(diag);
            loadHistory();
          }
        });
      });

      list.querySelectorAll(".hist-del").forEach((btn) => {
        btn.addEventListener("click", async (e) => {
          e.stopPropagation();
          const id = btn.dataset.del;
          btn.disabled = true;
          try {
            const res = await fetch(`/api/history/${encodeURIComponent(id)}`, { method: "DELETE" });
            if (res.ok) {
              if (state.currentDiagnosis?.id === id) {
                clearActiveDiagnosisView();
              }
              showToast("Riwayat diagnosa dihapus.", "info");
              loadHistory();
            } else {
              showToast("Gagal menghapus riwayat diagnosa.", "error");
              btn.disabled = false;
            }
          } catch (_) {
            showToast("Koneksi server terputus saat menghapus riwayat.", "error");
            btn.disabled = false;
          }
        });
      });
    } catch (err) {
      list.innerHTML = `<div class="empty-state compact">Gagal memuat riwayat.</div>`;
    }
  }

  $("refreshHistoryBtn").addEventListener("click", loadHistory);

  $("clearHistoryBtn").addEventListener("click", async () => {
    if (!confirm("Hapus seluruh riwayat hasil diagnosa yang tersimpan?")) return;
    const btn = $("clearHistoryBtn");
    btn.disabled = true;
    try {
      const res = await fetch("/api/history", { method: "DELETE" });
      const data = await parseApiResponse(res);
      clearActiveDiagnosisView();
      loadHistory();
      showToast(`Semua riwayat dihapus (${data.deleted_count || 0} item).`, "info");
    } catch (err) {
      showToast(err.message || "Gagal menghapus semua riwayat.", "error");
      btn.disabled = false;
    }
  });

  // Triage Actions
  async function runAnalyze() {
    const localPaths = $("localPathsInput").value.trim();
    if (!state.queuedFiles.length && !localPaths) {
      showToast("Pilih minimal 1 file log atau masukkan path lokal.", "error");
      return;
    }

    const btn = $("analyzeBtn");
    const sampleBtn = $("testSampleBtn");
    btn.disabled = true;
    sampleBtn.disabled = true;
    btn.textContent = "Menganalisa Log...";
    setDiagnosisLoading(
      true,
      `Menganalisa ${state.queuedFiles.length || "path lokal"} berkas log...`
    );

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 120000);
    try {
      const fd = new FormData();
      for (const f of state.queuedFiles) {
        fd.append("files", f, f.name);
      }
      fd.append("local_paths", localPaths);
      fd.append("rack_identity", $("rackIdentityInput").value.trim() || "CGK3A-RACK04-TRAY02");
      fd.append("disable_redaction", String($("disableRedactionChk").checked));
      if ($("filterTodayChk").checked) {
        fd.append("filter_date", $("filterDateInput").value || todayLocalYmd());
      }

      const resp = await fetch("/api/triage/analyze", {
        method: "POST",
        body: fd,
        signal: controller.signal,
      });
      const data = await parseApiResponse(resp);
      renderDiagnosis(data);
      loadHistory();
      showToast("Analisa & triase log selesai.", "success");
    } catch (err) {
      const msg =
        err.name === "AbortError"
          ? "Analisa melebihi batas waktu 120 detik. Coba unggah file log inti atau periksa koneksi server."
          : err.message || "Gagal memproses analisa.";
      showDiagnosisError(msg);
      showToast(msg, "error");
    } finally {
      clearTimeout(timer);
      btn.disabled = false;
      sampleBtn.disabled = false;
      btn.textContent = "Mulai Analisa AI & Triase Log";
    }
  }

  async function runSample() {
    const btn = $("testSampleBtn");
    const analyzeBtn = $("analyzeBtn");
    btn.disabled = true;
    analyzeBtn.disabled = true;
    btn.textContent = "Memuat Sample GB200...";
    setDiagnosisLoading(true, "Menjalankan Uji Sample GB200...");

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 120000);
    try {
      const fd = new FormData();
      fd.append(
        "rack_identity",
        $("rackIdentityInput").value.trim() ||
          (state.activePlatform === "kaytus" ? "KAYTUS-NF5468-NODE01" : "CGK3A-RACK04-TRAY02")
      );
      fd.append("disable_redaction", String($("disableRedactionChk").checked));
      fd.append("platform", state.activePlatform || "gb200");

      const resp = await fetch("/api/triage/sample", {
        method: "POST",
        body: fd,
        signal: controller.signal,
      });
      const data = await parseApiResponse(resp);
      renderDiagnosis(data);
      loadHistory();
      showToast("Sample GB200 berhasil dianalisa.", "success");
    } catch (err) {
      const msg =
        err.name === "AbortError"
          ? "Request sample timeout."
          : err.message || "Gagal menjalankan sample.";
      showDiagnosisError(msg);
      showToast(msg, "error");
    } finally {
      clearTimeout(timer);
      btn.disabled = false;
      analyzeBtn.disabled = false;
      btn.textContent = "Uji Sample GB200";
    }
  }

  $("analyzeBtn").addEventListener("click", runAnalyze);
  $("testSampleBtn").addEventListener("click", runSample);

  $("sendToChatBtn").addEventListener("click", () => {
    switchTab("genchat");
    $("chatInput").focus();
  });

  $("exportDiagJsonBtn").addEventListener("click", () => {
    if (!state.currentDiagnosis) return;
    const blob = new Blob([JSON.stringify(state.currentDiagnosis, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${state.currentDiagnosis.id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  });

  // Live Log Generator
  function tickClock() {
    $("liveClockText").textContent = formatLocalIso();
  }
  setInterval(tickClock, 1000);
  tickClock();

  // Today Date Filter Control
  $("filterDateInput").value = todayLocalYmd();
  $("filterTodayChk").addEventListener("change", () => {
    $("filterDateInput").disabled = !$("filterTodayChk").checked;
    if ($("filterTodayChk").checked && !$("filterDateInput").value) {
      $("filterDateInput").value = todayLocalYmd();
    }
  });

  async function loadScenarios(platform = state.activePlatform || "gb200") {
    try {
      const resp = await fetch(`/api/generator/scenarios?platform=${encodeURIComponent(platform)}`);
      const scenarios = await resp.json();
      $("genScenarioSelect").innerHTML = Object.entries(scenarios)
        .map(([k, label]) => `<option value="${escapeHtml(k)}">${escapeHtml(label)}</option>`)
        .join("");
      $("genCustomXidGroup").hidden = $("genScenarioSelect").value !== "custom";
    } catch (_) {
      $("genScenarioSelect").innerHTML = `<option value="nvlink5_si_disruption">NVLink5 SI Disruption</option>`;
    }
  }

  $("genScenarioSelect").addEventListener("change", () => {
    $("genCustomXidGroup").hidden = $("genScenarioSelect").value !== "custom";
  });

  function buildGeneratorPayload() {
    const customXids = $("genCustomXidsInput")
      .value.split(",")
      .map((s) => parseInt(s.trim(), 10))
      .filter((n) => !Number.isNaN(n) && n > 0);
    return {
      rack_identity: $("genRackInput").value.trim() || "CGK3A-RACK04-TRAY02",
      scenario: $("genScenarioSelect").value || "nvlink5_si_disruption",
      custom_xids: customXids,
      include_xid: $("genIncXid").checked,
      include_sel: $("genIncSel").checked,
      include_sdr: $("genIncSdr").checked,
      include_onekeylog: $("genIncOnekey").checked,
      include_nvidia_bug_report: $("genIncBug").checked,
    };
  }

  async function generateLogsOnce() {
    try {
      const resp = await fetch("/api/generator/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildGeneratorPayload()),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Generate gagal");
      state.lastGenerated = data;
      $("genPreviewBox").textContent = data.combined_preview;
      $("genPreviewMeta").textContent = `${data.generated_at} • ${Object.keys(data.files).length} file (${data.scenario})`;
      $("downloadGenBtn").disabled = false;
      $("analyzeGeneratedBtn").disabled = false;
      $("attachGenToChatBtn").disabled = false;
    } catch (err) {
      showToast(err.message || "Gagal generate log", "error");
    }
  }

  $("generateNowBtn").addEventListener("click", generateLogsOnce);

  $("toggleStreamBtn").addEventListener("click", () => {
    if (state.streamTimer) {
      clearInterval(state.streamTimer);
      state.streamTimer = null;
      $("toggleStreamBtn").textContent = "▶ Auto-Tick (3s)";
      showToast("Auto-Tick live log dihentikan.", "info");
    } else {
      generateLogsOnce();
      state.streamTimer = setInterval(generateLogsOnce, 3000);
      $("toggleStreamBtn").textContent = "⏸ Stop Stream";
      showToast("Auto-Tick live log aktif setiap 3 detik.", "success");
    }
  });

  $("downloadGenBtn").addEventListener("click", async () => {
    try {
      const resp = await fetch("/api/generator/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildGeneratorPayload()),
      });
      if (!resp.ok) throw new Error("Gagal mengunduh bundle");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gb200_live_${buildGeneratorPayload().rack_identity}.tar.gz`;
      a.click();
      URL.revokeObjectURL(url);
      showToast("Bundle .tar.gz berhasil digenerate & diunduh.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  $("analyzeGeneratedBtn").addEventListener("click", async () => {
    if (!state.lastGenerated) return;
    try {
      const resp = await fetch("/api/triage/analyze-text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          files: state.lastGenerated.files,
          rack_identity: state.lastGenerated.rack_identity,
          disable_redaction: $("disableRedactionChk").checked,
        }),
      });
      const diag = await resp.json();
      if (!resp.ok) throw new Error(diag.detail || "Gagal menganalisa log generator");
      renderDiagnosis(diag);
      loadHistory();
      switchTab("triage");
      showToast("Log generator berhasil dianalisa oleh AI Triage!", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  $("attachGenToChatBtn").addEventListener("click", () => {
    if (!state.lastGenerated) return;
    state.customChatContext = state.lastGenerated.combined_preview;
    updateChatContextBanner();
    showToast("Output Live Log Generator dilampirkan ke konteks Chatbot AI.", "success");
  });

  // Chatbot AI
  function updateChatContextBanner() {
    const chatSel = $("chatRackSelect");
    if (chatSel && state.currentDiagnosis?.id) {
      chatSel.value = state.currentDiagnosis.id;
    }

    const cnt = state.selectedExcerpts.size + (state.customChatContext ? 1 : 0);
    $("chatExcerptsCountLabel").textContent = `${cnt} cuplikan/konteks terlampir`;
  }

  $("chatRackSelect").addEventListener("change", async () => {
    const id = $("chatRackSelect").value;
    if (!id) {
      state.currentDiagnosis = null;
      updateChatContextBanner();
      return;
    }
    const res = await fetch(`/api/history/${encodeURIComponent(id)}`);
    if (res.ok) {
      const diag = await res.json();
      renderDiagnosis(diag);
      showToast(`Konteks Chatbot diganti ke rack ${diag.rack_identity}.`, "info");
    }
  });

  function appendChatMessage(role, content, meta = "") {
    const box = $("chatMessages");
    const div = document.createElement("div");
    div.className = `chat-msg ${role}`;
    div.innerHTML = `
      <div class="msg-meta">${escapeHtml(meta || (role === "user" ? "Anda" : "AI Assistant"))}</div>
      <div class="msg-body">${escapeHtml(content)}</div>
    `;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  async function sendChat(question) {
    const q = question.trim();
    if (!q) return;
    appendChatMessage("user", q, "Operator / Engineer");
    state.chatHistory.push({ role: "user", content: q });
    $("chatInput").value = "";
    $("chatSendBtn").disabled = true;

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: q,
          diagnosis_id: state.currentDiagnosis?.id || null,
          selected_excerpts: Array.from(state.selectedExcerpts),
          custom_context: state.customChatContext,
          history: state.chatHistory.slice(-8),
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Chatbot error");
      state.chatHistory.push({ role: "assistant", content: data.answer });
      $("chatModeBadge").textContent = data.ai_mode === "gemini_api" ? `GEMINI (${data.ai_model})` : "LOCAL FALLBACK";
      appendChatMessage(
        "assistant",
        data.answer,
        `${data.ai_mode === "gemini_api" ? "Gemini AI" : "Local Engine"} • ${data.ai_model}`
      );
    } catch (err) {
      appendChatMessage("assistant", `Error: ${err.message}`, "System");
    } finally {
      $("chatSendBtn").disabled = false;
    }
  }

  $("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    sendChat($("chatInput").value);
  });

  $("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChat($("chatInput").value);
    }
  });

  document.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => sendChat(btn.dataset.prompt));
  });

  // AI Config Modal
  async function refreshAiConfig() {
    try {
      const resp = await fetch("/api/config/ai");
      const cfg = await resp.json();
      $("aiStatusDot").classList.toggle("online", cfg.configured);
      let label = "AI: Local Fallback";
      if (cfg.provider === "qwen_api" || (cfg.provider === "auto" && cfg.qwen_configured)) {
        label = `Qwen (${cfg.qwen_model})`;
      } else if (cfg.provider === "qwen_cli" || (cfg.provider === "auto" && cfg.qwen_cli_available)) {
        label = "Qwen Code CLI";
      } else if (cfg.configured) {
      if (cfg.provider === "claude" || (!cfg.configured && cfg.claude_configured)) {
        label = `Claude (${cfg.claude_model})`;
      } else if (cfg.provider === "gemini" || (!cfg.qwen_configured && cfg.configured)) {
        label = `Gemini (${cfg.model})`;
      }
      $("aiStatusText").textContent = label;
      $("cfgSourceVal").textContent = `${cfg.source} (${cfg.provider})`;
      $("cfgQwenCliVal").textContent = cfg.qwen_cli_available ? "Terdeteksi" : "Tidak terpasang";
      $("cfgProviderSelect").value = cfg.provider || "auto";
      $("cfgQwenBaseUrlInput").value = cfg.qwen_base_url || "";
      $("cfgQwenModelSelect").value = cfg.qwen_model || "qwen-plus";
      $("cfgModelSelect").value = cfg.model;
      if ($("cfgClaudeModelSelect")) $("cfgClaudeModelSelect").value = cfg.claude_model || "claude-3-5-sonnet-latest";
      $("chatModeBadge").textContent = cfg.configured ? label.toUpperCase() : "LOCAL FALLBACK";
    } catch (_) {}
  }

  $("openAiConfigBtn").addEventListener("click", async () => {
    await refreshAiConfig();
    $("aiConfigModal").hidden = false;
  });
  $("closeAiConfigBtn").addEventListener("click", () => {
    $("aiConfigModal").hidden = true;
  });
  $("aiConfigModal").addEventListener("click", (e) => {
    if (e.target === $("aiConfigModal")) $("aiConfigModal").hidden = true;
  });

  $("saveAiConfigBtn").addEventListener("click", async () => {
    const key = $("cfgApiKeyInput").value.trim();
    const qwenKey = $("cfgQwenKeyInput").value.trim();
    const claudeKey = $("cfgClaudeKeyInput") ? $("cfgClaudeKeyInput").value.trim() : "";
    const payload = {
      provider: $("cfgProviderSelect").value,
      model: $("cfgModelSelect").value,
      qwen_base_url: $("cfgQwenBaseUrlInput").value.trim() || null,
      qwen_model: $("cfgQwenModelSelect").value,
      claude_model: $("cfgClaudeModelSelect") ? $("cfgClaudeModelSelect").value : null,
    };
    if (key) payload.api_key = key;
    if (qwenKey) payload.qwen_api_key = qwenKey;
    if (claudeKey) payload.claude_api_key = claudeKey;
    const resp = await fetch("/api/config/ai", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (resp.ok) {
      $("cfgApiKeyInput").value = "";
      $("cfgQwenKeyInput").value = "";
      if ($("cfgClaudeKeyInput")) $("cfgClaudeKeyInput").value = "";
      await refreshAiConfig();
      $("aiConfigModal").hidden = true;
      showToast("Konfigurasi AI Provider diperbarui.", "success");
    }
  });

  $("clearAiOverrideBtn").addEventListener("click", async () => {
    const resp = await fetch("/api/config/ai", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clear_override: true }),
    });
    if (resp.ok) {
      $("cfgApiKeyInput").value = "";
      await refreshAiConfig();
      showToast("Konfigurasi AI direset ke environment variable.", "info");
    }
  });

  // Server Heartbeat (keep-alive + connection indicator)
  async function checkServerHealth() {
    try {
      const resp = await fetch("/health", { cache: "no-store" });
      if (!resp.ok) throw new Error("Unhealthy");
      $("serverHealthDot").className = "ai-dot online";
      $("serverHealthText").textContent = "Server: Online";
    } catch (_) {
      $("serverHealthDot").className = "ai-dot offline";
      $("serverHealthText").textContent = "Server: Reconnecting...";
    }
  }

  // Init
  loadScenarios();
  loadHistory();
  refreshAiConfig();
  checkServerHealth();
  setInterval(checkServerHealth, 25000);
})();
