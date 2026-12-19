// Content Automation Suite - cross-platform Electron wrapper.
// Starts the Flask backend as a child process, waits for /api/health,
// then loads the control panel in a desktop window.
const { app, BrowserWindow, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const http = require('http');

const ROOT = path.join(__dirname, '..');
const HOST = process.env.FLASK_HOST || '127.0.0.1';
const PORT = parseInt(process.env.FLASK_PORT || '5000', 10);
const URL = `http://${HOST}:${PORT}/`;

let flaskProcess = null;
let mainWindow = null;

function pythonCommand() {
  if (process.env.PYTHON_BIN) return process.env.PYTHON_BIN;
  return process.platform === 'win32' ? 'python' : 'python3';
}

function startFlask() {
  flaskProcess = spawn(pythonCommand(), ['app.py'], {
    cwd: ROOT,
    env: process.env,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  flaskProcess.stdout.on('data', (d) => process.stdout.write(`[flask] ${d}`));
  flaskProcess.stderr.on('data', (d) => process.stderr.write(`[flask] ${d}`));
  flaskProcess.on('exit', (code) => {
    flaskProcess = null;
    if (code && code !== 0) {
      console.error(`Flask backend exited with code ${code}`);
    }
  });
}

function stopFlask() {
  if (!flaskProcess) return;
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(flaskProcess.pid), '/T', '/F']);
    } else {
      flaskProcess.kill('SIGTERM');
    }
  } catch (err) {
    console.error('Failed to stop Flask:', err);
  }
  flaskProcess = null;
}

function waitForBackend(attempt = 0) {
  const req = http.get(`${URL}api/health`, (res) => {
    res.resume();
    if (res.statusCode === 200) {
      createWindow();
    } else {
      retry(attempt);
    }
  });
  req.on('error', () => retry(attempt));
  req.setTimeout(2000, () => {
    req.destroy();
    retry(attempt);
  });
}

function retry(attempt) {
  if (attempt >= 60) {
    console.error('Flask backend did not become healthy in time. Is `pip install -r requirements.txt` done?');
    app.quit();
    return;
  }
  setTimeout(() => waitForBackend(attempt + 1), 1000);
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 860,
    title: 'Content Automation Suite',
    backgroundColor: '#0d1117',
    webPreferences: { contextIsolation: true, nodeIntegration: false },
  });
  mainWindow.loadURL(URL);
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });
  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(() => {
  startFlask();
  waitForBackend();
});

app.on('window-all-closed', () => {
  stopFlask();
  app.quit();
});

app.on('before-quit', stopFlask);
process.on('exit', stopFlask);
