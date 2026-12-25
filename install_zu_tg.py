#!/usr/bin/env python3
"""Установщик ZU_TG_UPLOAD_V1: приём файлов ЗУ по всем лицам через Telegram-бота с подписью «ЗУ ...»."""
import hashlib
import json
import os
import py_compile
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

RAW_BASE = "https://raw.githubusercontent.com/forexarhangel-hash/zu-vps-bridge/fb6dab9650afebd3561ce4c8e34683bceecf362e/"
EXPECTED = {
    "zu_tg_upload.py": "19c3527ed59d490d1c53256d59a4a0439e1f7e0562f6c0b5fe380028a69e7e65",
    "zu_tg_patch.py": "10638b1db7d3969e0f27ec13bd9c0794cef96fdbf78a976f34bfb5362f45d4e4",
}
AGENT_DIR = "/root/agent"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
if args:
    AGENT_DIR = os.path.abspath(args[0])


def sha256b(b):
    return hashlib.sha256(b).hexdigest()


def run(cmd, cwd=None, timeout=600):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def atomic_write(path, data):
    tmp = path + ".tmp_zu_tg"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def main():
    if os.geteuid() != 0:
        print("Запустите от root.", file=sys.stderr)
        sys.exit(2)
    for fn in ("app.py", "zu_workspace.py", "docker-compose.yml"):
        if not os.path.exists(os.path.join(AGENT_DIR, fn)):
            print(f"Не найден {fn} в {AGENT_DIR}. Сначала должен быть установлен ZU_BRIDGE_V1.", file=sys.stderr)
            sys.exit(2)
    app_txt_check = open(os.path.join(AGENT_DIR, "app.py"), encoding="utf-8").read()
    if "import zu_workspace" not in app_txt_check:
        print("В app.py нет модуля zu_workspace: сначала выполните основной установщик ZU_BRIDGE_V1.", file=sys.stderr)
        sys.exit(2)

    try:
        blobs = {}
        for name, exp in EXPECTED.items():
            with urllib.request.urlopen(RAW_BASE + name, timeout=40) as r:
                b = r.read()
            if sha256b(b) != exp:
                raise RuntimeError(f"sha256 {name} не совпал")
            blobs[name] = b
    except Exception as e:
        print(f"DOWNLOAD_ABORT: {e}", file=sys.stderr)
        sys.exit(3)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    bdir = os.path.join(AGENT_DIR, f"backups_zu_tg_{stamp}")
    os.makedirs(bdir, exist_ok=True)
    shutil.copy2(os.path.join(AGENT_DIR, "app.py"), os.path.join(bdir, "app.py"))

    app_path = os.path.join(AGENT_DIR, "app.py")
    old_app = open(app_path, "rb").read()
    ns = {}
    try:
        exec(compile(blobs["zu_tg_patch.py"], "zu_tg_patch_dl.py", "exec"), ns)
        new_app = ns["patch_app"](old_app.decode("utf-8")).encode("utf-8")
    except Exception as e:
        print(f"PATCH_ABORT: {e}. app.py не изменён.", file=sys.stderr)
        sys.exit(4)

    atomic_write(app_path, new_app)
    for name in ("zu_tg_upload.py", "zu_tg_patch.py"):
        atomic_write(os.path.join(AGENT_DIR, name), blobs[name])
    try:
        for fn in ("app.py", "zu_tg_upload.py", "zu_tg_patch.py"):
            py_compile.compile(os.path.join(AGENT_DIR, fn), cfile=os.path.join(bdir, fn + ".pyc"), doraise=True)
    except Exception as e:
        shutil.copy2(os.path.join(bdir, "app.py"), app_path)
        print(f"Ошибка синтаксиса, app.py восстановлен: {e}", file=sys.stderr)
        sys.exit(5)

    print(f"app.py обновлён, бэкап в {bdir}", flush=True)
    cc = ["docker", "compose"]
    rc, _ = run(cc + ["version"], timeout=30)
    if rc != 0:
        cc = ["docker-compose"]

    def rebuild():
        return run(cc + ["up", "-d", "--build"], cwd=AGENT_DIR, timeout=600)

    rc, out = rebuild()
    if rc != 0:
        print("Сбой сборки, откатываю app.py:\n" + out[-2000:], file=sys.stderr)
        shutil.copy2(os.path.join(bdir, "app.py"), app_path)
        rebuild()
        sys.exit(6)

    ok = False
    inner = (
        "import os, json, urllib.request; "
        "r=urllib.request.Request('http://127.0.0.1:8000/workspace/zu', headers={'x-api-key': os.environ['AGENT_KEY']}); "
        "d=json.loads(urllib.request.urlopen(r, timeout=10).read().decode()); "
        "print(json.dumps({'ok': d.get('ok'), 'present_count': d.get('present_count')}))"
    )
    deadline = time.time() + 150
    while time.time() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/openapi.json", timeout=5) as resp:
                json.loads(resp.read().decode())
            rc2, out2 = run(cc + ["exec", "-T", "agent", "python3", "-c", inner], cwd=AGENT_DIR, timeout=30)
            if rc2 == 0 and '"present_count"' in out2:
                print("API контура ЗУ работает: " + out2.strip().splitlines()[-1], flush=True)
                ok = True
                break
        except Exception:
            pass
        time.sleep(3)

    if not ok:
        shutil.copy2(os.path.join(bdir, "app.py"), app_path)
        rebuild()
        print("Проверка не прошла, прежний app.py восстановлен и перезапущен.", file=sys.stderr)
        sys.exit(7)

    print("ZU_TG_UPLOAD_V1_OK")
    print("Теперь в @ForexarhangelBot можно присылать файлы .xlsx и .docx с подписью «ЗУ» (или «ЗУ ПДДС Степанов» и т.п.).")


if __name__ == "__main__":
    main()
