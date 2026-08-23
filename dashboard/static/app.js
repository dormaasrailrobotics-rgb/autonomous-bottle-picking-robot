const stateEls = {
  stateValue: document.getElementById('stateValue'),
  modeBadge: document.getElementById('modeBadge'),
  distanceValue: document.getElementById('distanceValue'),
  batteryValue: document.getElementById('batteryValue'),
  holdingValue: document.getElementById('holdingValue'),
  holdingBadge: document.getElementById('holdingBadge'),
  safetyStatus: document.getElementById('safetyStatus'),
  ipAddress: document.getElementById('ipAddress'),
  heartbeatBadge: document.getElementById('heartbeatBadge'),
  lastCommandBadge: document.getElementById('lastCommandBadge'),
  confidenceValue: document.getElementById('confidenceValue'),
  cameraStatus: document.getElementById('cameraStatus'),
  logList: document.getElementById('logList'),
};

const canvas = document.getElementById('telemetryChart');
const ctx = canvas.getContext('2d');
let history = [];

function renderChart(data) {
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);

  ctx.strokeStyle = 'rgba(148, 163, 184, 0.25)';
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = (height / 4) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }

  if (!data.length) return;

  const minVal = Math.min(...data.map((point) => point.distance)) - 10;
  const maxVal = Math.max(...data.map((point) => point.distance)) + 10;

  ctx.beginPath();
  data.forEach((point, index) => {
    const x = (index / (data.length - 1)) * width;
    const y = height - ((point.distance - minVal) / (Math.max(maxVal - minVal, 1))) * (height - 18) - 8;
    if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = '#5eead4';
  ctx.lineWidth = 2.5;
  ctx.stroke();
}

function renderLogs(logs) {
  stateEls.logList.innerHTML = '';
  logs.slice(-8).reverse().forEach((entry) => {
    const div = document.createElement('div');
    div.className = 'log-entry';
    div.innerHTML = `<strong>${entry.time}</strong><span>${entry.message}</span>`;
    stateEls.logList.appendChild(div);
  });
}

async function fetchStatus() {
  try {
    const response = await fetch('/api/status');
    const payload = await response.json();

    stateEls.stateValue.textContent = payload.state || 'SAFE_IDLE';
    stateEls.modeBadge.textContent = payload.mode || 'Manual';
    stateEls.distanceValue.textContent = Number(payload.distance_cm || 999.0).toFixed(1);
    stateEls.batteryValue.textContent = Number(payload.battery || 12.7).toFixed(2);
    stateEls.holdingValue.textContent = payload.holding ? 'Yes' : 'No';
    stateEls.holdingBadge.textContent = payload.holding ? '1' : '0';
    stateEls.ipAddress.textContent = payload.ip_address || '127.0.0.1';
    stateEls.heartbeatBadge.textContent = payload.heartbeat > 20 ? 'OK' : 'WARN';
    stateEls.lastCommandBadge.textContent = payload.last_command || 'NONE';
    stateEls.confidenceValue.textContent = Number(payload.target_confidence || 0).toFixed(2);
    stateEls.cameraStatus.textContent = payload.camera_ok ? 'Online' : 'Offline';

    const safetyClass = payload.fault ? 'danger' : 'success';
    stateEls.safetyStatus.textContent = payload.fault ? 'Fault' : 'Safe';
    stateEls.safetyStatus.className = `pill ${safetyClass}`;

    history = payload.history || [];
    renderChart(history);
    renderLogs(payload.logs || []);
  } catch (error) {
    console.error('Status fetch failed', error);
  }
}

async function sendCommand(command) {
  const response = await fetch('/api/command', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ command }),
  });
  if (response.ok) {
    await fetchStatus();
  }
}

document.querySelectorAll('[data-command]').forEach((button) => {
  button.addEventListener('click', () => sendCommand(button.dataset.command));
});

fetchStatus();
setInterval(fetchStatus, 2000);
