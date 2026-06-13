/* ── Socket.IO ───────────────────────────────────────────────────────────── */
const socket = io({
  reconnectionAttempts: 10,
  reconnectionDelay: 2000,
});

socket.on('connect', () => {
  updateBrokerStatus(null);
  refreshStatus();
});

socket.on('disconnect', () => {
  document.getElementById('status-engine').textContent = 'OFF';
  document.getElementById('status-engine').className = 'status-badge badge-off';
});

socket.on('settings_update', (data) => {
  updateStatusBar(data);
});

/* ── Clock ───────────────────────────────────────────────────────────────── */
function updateClock() {
  const el = document.getElementById('clock');
  if (!el) return;
  const now = new Date();
  const ist = new Date(now.toLocaleString('en-US', {timeZone: 'Asia/Kolkata'}));
  const h = String(ist.getHours()).padStart(2, '0');
  const m = String(ist.getMinutes()).padStart(2, '0');
  const s = String(ist.getSeconds()).padStart(2, '0');
  el.textContent = h + ':' + m + ':' + s;
}
setInterval(updateClock, 1000);
updateClock();

/* ── Status Bar ──────────────────────────────────────────────────────────── */
function updateStatusBar(settings) {
  if (!settings) return;

  const modeEl = document.getElementById('status-mode');
  const engineEl = document.getElementById('status-engine');

  if (modeEl) {
    const isLive = settings.live_trading && !settings.paper_trading;
    modeEl.textContent = isLive ? 'LIVE' : 'PAPER';
    modeEl.className = 'status-badge ' + (isLive ? 'badge-live' : 'badge-paper');
  }

  if (engineEl) {
    engineEl.textContent = settings.trading_enabled ? 'ON' : 'OFF';
    engineEl.className = 'status-badge ' + (settings.trading_enabled ? 'badge-on' : 'badge-off');
  }

  // Update underlying label
  const ul = document.getElementById('underlying-label');
  if (ul && settings.underlying) ul.textContent = settings.underlying;
}

function refreshStatus() {
  fetch('/api/settings')
    .then(r => r.json())
    .then(d => {
      if (d.status === 'ok') updateStatusBar(d.data);
    })
    .catch(() => {});

  fetch('/api/broker/status')
    .then(r => r.json())
    .then(d => {
      if (d.status === 'ok') updateBrokerStatus(d.data.connected);
    })
    .catch(() => {});
}

function updateBrokerStatus(connected) {
  const el = document.getElementById('status-broker');
  if (!el) return;
  if (connected === null) { el.textContent = '—'; return; }
  el.textContent = connected ? 'ON' : 'OFF';
  el.className = 'status-badge ' + (connected ? 'badge-on' : 'badge-off');
}

// Refresh status every 30 seconds
setInterval(refreshStatus, 30000);
refreshStatus();

/* ── Spot Price ──────────────────────────────────────────────────────────── */
let lastUnderlying = null;
function fetchSpot() {
  const label = document.getElementById('underlying-label');
  const underlying = label ? label.textContent : 'NIFTY';
  fetch('/api/spot/' + underlying)
    .then(r => r.json())
    .then(d => {
      if (d.status === 'ok' && d.data.ltp) {
        const el = document.getElementById('spot-price');
        if (el) el.textContent = d.data.ltp.toLocaleString('en-IN', {maximumFractionDigits: 2});
      }
    })
    .catch(() => {});
}

// Fetch spot every 10 seconds during market hours
function isMarketHours() {
  const ist = new Date(new Date().toLocaleString('en-US', {timeZone: 'Asia/Kolkata'}));
  const h = ist.getHours(), m = ist.getMinutes();
  const mins = h * 60 + m;
  return mins >= 555 && mins <= 930; // 9:15 to 15:30
}

setInterval(() => { if (isMarketHours()) fetchSpot(); }, 10000);
fetchSpot();

/* ── Toast Notifications ─────────────────────────────────────────────────── */
function showToast(message, type) {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = 'toast ' + (type === 'ok' ? 'toast-ok' : 'toast-error');
  toast.textContent = message;
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(20px)';
    toast.style.transition = 'all 0.3s';
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

/* ── Utility ─────────────────────────────────────────────────────────────── */
function formatINR(val) {
  return '₹' + Number(val).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatNum(val, dec) {
  return Number(val).toFixed(dec || 2);
}
