"""Start the packaged bridge once and keep diagnostics in the AC install folder."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIDGE = os.path.join(ROOT, 'ac_bridge.py')
RUNTIME = os.path.join(ROOT, 'StintAPP', 'python')
PYTHON = os.path.join(RUNTIME, 'python.exe')
LOG = os.path.join(ROOT, 'stintapp-autostart.log')


def bridge_is_running():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=0.5) as response:
            status = json.loads(response.read().decode('utf-8'))
        return response.status == 200 and status.get('ok') is True
    except (OSError, ValueError, urllib.error.URLError):
        return False


def main():
    if bridge_is_running():
        return 0
    if not os.path.isfile(PYTHON):
        raise FileNotFoundError('Bundled Python runtime missing: ' + PYTHON)
    if not os.path.isfile(BRIDGE):
        raise FileNotFoundError('AC bridge missing: ' + BRIDGE)

    with open(LOG, 'ab') as log:
        log.write(('\n--- StintAPP autostart %s ---\n' % time.strftime('%Y-%m-%d %H:%M:%S')).encode('ascii'))
        log.flush()
        process = subprocess.Popen(
            [PYTHON, BRIDGE, '--mode', 'auto'],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))

    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if bridge_is_running():
            return 0
        if process.poll() is not None:
            raise RuntimeError('StintAPP bridge exited with code %s; see %s' % (process.returncode, LOG))
        time.sleep(0.2)
    raise TimeoutError('StintAPP did not open http://localhost:8765/; see ' + LOG)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        with open(LOG, 'ab') as log:
            log.write(('StintAPP autostart error: %s\n' % error).encode('utf-8', errors='replace'))
        raise
