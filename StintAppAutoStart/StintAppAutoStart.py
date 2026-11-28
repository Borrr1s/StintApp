import os
import subprocess
import json
import urllib.error
import urllib.request
import ac


def bridge_is_running():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=0.5) as response:
            status = json.loads(response.read().decode('utf-8'))
        return response.status == 200 and status.get('ok') is True
    except (OSError, ValueError, urllib.error.URLError):
        return False


def start_bridge():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
    python = os.path.join(root, 'StintAPP', 'python', 'python.exe')
    bridge = os.path.join(root, 'ac_bridge.py')
    if not os.path.isfile(python) or not os.path.isfile(bridge):
        raise RuntimeError('StintAPP files missing; run StintAPPv3-Setup.exe')
    if bridge_is_running():
        return

    log_path = os.path.join(root, 'stintapp-autostart.log')
    with open(log_path, 'ab') as log_file, open(os.devnull, 'r') as stdin_file:
        subprocess.Popen(
            [python, bridge, '--mode', 'auto'],
            cwd=root,
            stdin=stdin_file,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=0x08000000)


def acMain(ac_version):
    app = ac.newApp('StintAPP')
    ac.setSize(app, 1, 1)
    start_bridge()
    ac.setVisible(app, 0)
    return 'StintAPP'
