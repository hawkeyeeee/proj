let loadedParticipants = [];

// Экранирование данных из базы перед вставкой в HTML
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function getConfId() {
  return document.getElementById("confId").value || 1;
}

function getAuthHeaders() {
  const token = document.getElementById("authToken")?.value.trim();
  const headers = { "Content-Type": "application/json" };
  if (token) headers["Authorization"] = `Bearer ${token}`;
  return headers;
}

function showTab(name, btn) {
  document.querySelectorAll("section").forEach(s => s.classList.add("hidden"));
  document.getElementById("tab-" + name).classList.remove("hidden");
  document.querySelectorAll("nav button").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  if (name === "cabinet") loadParticipants();
  if (name === "automation") loadAutomationLogs();
}

// 1. Публичная регистрация -> POST /api/conferences/{conference_id}/participants/register
async function submitRegistration(e) {
  e.preventDefault();
  const msg = document.getElementById("regMessage");
  msg.style.color = "#1f2937";
  msg.textContent = "Отправка данных...";

  const payload = {
    full_name: document.getElementById("fullName").value.trim(),
    email: document.getElementById("email").value.trim(),
    organization: document.getElementById("organization").value.trim(),
    position: document.getElementById("position").value.trim() || null,
    city: document.getElementById("city").value.trim() || null,
    participation_type: document.getElementById("participationType").value,
    personal_data_consent: document.getElementById("consent").checked
  };

  try {
    const res = await fetch(`/api/conferences/${getConfId()}/participants/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const text = await res.text();
    let data;
    try { data = JSON.parse(text); } catch { msg.textContent = `Ошибка сервера (${res.status}): ${text}`; return; }


    if (!res.ok) {
      msg.style.color = "#dc2626";
      msg.textContent = `Ошибка (${res.status}): ${JSON.stringify(data.detail)}`;
      return;
    }

    msg.style.color = "#059669";
    msg.textContent = `Успешно! Участник зарегистрирован в БД под ID #${data.id} (статус: ${data.status}).`;
    e.target.reset();
  } catch (err) {
    msg.style.color = "#dc2626";
    msg.textContent = "Сетевая ошибка при обращении к API.";
  }
}

// 2. Загрузка списка участников -> GET /api/conferences/{conference_id}/participants
async function loadParticipants() {
  const msg = document.getElementById("cabMessage");
  const tbody = document.getElementById("appsBody");
  msg.textContent = "";

  try {
    const res = await fetch(`/api/conferences/${getConfId()}/participants`, {
      headers: getAuthHeaders()
    });
    const data = await res.json();

    if (!res.ok) {
      msg.textContent = `Доступ ограничен (${res.status}): ${data.detail || "укажите токен секретаря"}`;
      tbody.innerHTML = "";
      return;
    }

    loadedParticipants = data;
    tbody.innerHTML = data.map(p => `
      <tr>
        <td>${p.id}</td>
        <td>${esc(p.full_name)}</td>
        <td>${esc(p.email)}</td>
        <td>${esc(p.participation_type)}</td>
        <td><span class="badge">${esc(p.status)}</span></td>
        <td>
          <select onchange="changeStatus(${p.id}, this.value)">
            <option value="">Изменить...</option>
            <option value="Подтверждён">Подтверждён</option>
            <option value="Требуются документы">Требуются документы</option>
            <option value="Допущен">Допущен</option>
            <option value="Принял участие">Принял участие</option>
            <option value="Отменил участие">Отменил участие</option>
            <option value="Зарегистрирован">Зарегистрирован</option>
          </select>
        </td>
      </tr>
    `).join("");
  } catch (err) {
    msg.textContent = "Не удалось загрузить список участников.";
  }
}

// 3. Смена статуса -> PATCH /api/conferences/{conference_id}/participants/{id}/status
async function changeStatus(participantId, newStatus) {
  if (!newStatus) return;
  const res = await fetch(`/api/conferences/${getConfId()}/participants/${participantId}/status`, {
    method: "PATCH",
    headers: getAuthHeaders(),
    body: JSON.stringify({ status: newStatus })
  });
  const data = await res.json();
  if (!res.ok) {
    alert(`Ошибка смены статуса: ${typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)}`);
  }
  loadParticipants();
}

function exportXLSX() {
  if (!loadedParticipants.length) {
    alert("Сначала загрузите список участников из БД.");
    return;
  }
  const ws = XLSX.utils.json_to_sheet(loadedParticipants);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Участники");
  XLSX.writeFile(wb, `conference_${getConfId()}_participants.xlsx`);
}


// 4. Журнал автоматизации -> GET /api/conferences/{conference_id}/automation/logs
async function loadAutomationLogs() {
  const msg = document.getElementById("logMessage");
  const tbody = document.getElementById("logsBody");
  const status = document.getElementById("logStatus").value;
  msg.textContent = "";

  try {
    const query = status ? `?status=${encodeURIComponent(status)}&limit=100` : "?limit=100";
    const res = await fetch(`/api/conferences/${getConfId()}/automation/logs${query}`, { headers: getAuthHeaders() });
    const data = await res.json();
    if (!res.ok) {
      msg.textContent = `Доступ ограничен (${res.status}): ${typeof data.detail === "string" ? data.detail : "укажите токен"}`;
      tbody.innerHTML = "";
      return;
    }
    if (!data.length) {
      tbody.innerHTML = '<tr><td colspan="7" style="color: var(--muted);">Записей пока нет</td></tr>';
      return;
    }
    tbody.innerHTML = data.map(l => `
      <tr>
        <td>${l.id}</td>
        <td>${esc(l.event_type)}</td>
        <td>${esc(l.recipient_email)}</td>
        <td><span class="badge">${esc(l.status)}</span></td>
        <td>${l.attempts}</td>
        <td>${esc(l.error_message)}</td>
        <td>${l.status === "sent" ? "" : `<button onclick="retryLog(${l.id})">Повторить</button>`}</td>
      </tr>
    `).join("");
  } catch (err) {
    msg.textContent = "Не удалось загрузить журнал.";
  }
}

// 5. Ручной повтор -> POST /api/conferences/{conference_id}/automation/logs/{id}/retry
async function retryLog(logId) {
  const res = await fetch(`/api/conferences/${getConfId()}/automation/logs/${logId}/retry`, {
    method: "POST",
    headers: getAuthHeaders()
  });
  const data = await res.json();
  if (!res.ok) {
    alert(`Не удалось повторить: ${typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)}`);
  }
  setTimeout(loadAutomationLogs, 1500);
}
