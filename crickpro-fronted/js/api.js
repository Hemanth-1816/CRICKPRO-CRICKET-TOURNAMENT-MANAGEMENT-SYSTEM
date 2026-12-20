
const API_BASE = 'http://localhost:5000/api';

async function api(path, { method = 'GET', body, auth = true } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (auth) {
    const token = localStorage.getItem('cp_token');
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}

function getUser() {
  const raw = localStorage.getItem('cp_user');
  return raw ? JSON.parse(raw) : null;
}

function requireLogin() {
  if (!localStorage.getItem('cp_token')) window.location.href = 'login.html';
}

function logout() {
  localStorage.removeItem('cp_token');
  localStorage.removeItem('cp_user');
  window.location.href = 'login.html';
}

function toggleEye(inputId, btn) {
  const input = document.getElementById(inputId);
  const isPw = input.type === 'password';
  input.type = isPw ? 'text' : 'password';
  btn.textContent = isPw ? '🙈' : '👁️';
}

// Nav is the same for every logged-in person now -- nobody is admin by
// default, anybody can host a tournament, so there's no separate admin nav.
function renderNav(activePage) {
  const user = getUser();
  if (!user) return '';
  const initials = user.username.slice(0, 2).toUpperCase();

  const links = [
    ['dashboard.html', 'Tournaments', '🏆'],
    ['sql-reports.html', 'SQL Reports', '▤'],
    ['player-dashboard.html', 'My Cricket', '🏏'],
    ['live-match.html', 'Matches', '▦'],
    ['scoring.html', 'Scoring', '▥'],
    ['points-table.html', 'Points Table', '▤'],
    ['settings.html', 'Settings', '⚙️'],
  ];

  document.body.classList.add('has-bottom-nav');
  if (activePage !== 'sql-reports.html') document.body.classList.add('has-app-sidebar');

  const sidebar = activePage === 'sql-reports.html' ? '' : `
    <aside class="app-sidebar" aria-label="Main navigation">
      <p class="sidebar-label">MENU</p>
      ${links.map(([href, label, icon]) => `
        <a href="${href}" class="${activePage === href ? 'selected' : ''}" ${activePage === href ? 'aria-current="page"' : ''}>
          <span aria-hidden="true">${icon}</span>${label}
        </a>`).join('')}
      <div class="sidebar-note">
        <strong>CrickPro</strong>
        <span>Everything for your cricket season.</span>
      </div>
    </aside>`;

  const topbar = `
    <div class="topbar">
      <a href="dashboard.html" class="wordmark" style="font-size:25px;"><span class="brand-emblem" aria-hidden="true">🔥🏏</span><span>CrickPro</span></a>
      <nav>
        <div class="avatar-pill"><span class="avatar-circle">${initials}</span> @${user.username}</div>
        <a href="#" onclick="logout()" class="logout-link">Log out</a>
      </nav>
    </div>`;

  const bottomNav = `
    <div class="bottom-nav">
      <div class="bn-inner">
        ${[...links.slice(0, 4), links[6]].map(([href, label, icon]) => `
          <a href="${href}" class="${activePage === href ? 'active' : ''}">
            <span class="bn-icon">${icon}</span>${label}
          </a>`).join('')}
        <a href="#" onclick="logout()"><span class="bn-icon">🚪</span>Log out</a>
      </div>
    </div>`;

  return topbar + sidebar + bottomNav;
}