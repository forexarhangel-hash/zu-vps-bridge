#!/usr/bin/env python3
"""
Установщик контура «Свод по ЗУ» на VPS (ZU_BRIDGE_V1, кодовая версия).
Запуск на хосте от root: python3 install_zu_v1.py
Скачивает только технические модули из зафиксированного коммита GitHub, проверяет их sha256,
делает бэкап кода, пересобирает контейнер и проверяет API изнутри контейнера.
При сбое откатывает код и пересобирает прежнюю версию. Папка data/ не трогается.
"""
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

RAW_BASE = "https://raw.githubusercontent.com/forexarhangel-hash/zu-vps-bridge/ccad9b47459596f80bebc53376037e7867d208be/"
EXPECTED_SHA256 = {
    "zu_workspace.py": "67f2498c4c26e70eef2f7199a2eb829e97765a66e8a291f45fd48157357fdf1f",
    "zu_patch.py": "38e6df3cf612a4ced8a62da2a652cf08c53dfada7e580235e81adff49ec0c3eb",
}

SKIP_DOCKER = "--skip-docker" in sys.argv
offline_idx = sys.argv.index("--offline-dir") + 1 if "--offline-dir" in sys.argv else None
OFFLINE_DIR = sys.argv[offline_idx] if offline_idx else None
args = [a for i, a in enumerate(sys.argv[1:], 1)
        if not a.startswith("--") and i != offline_idx]
AGENT_DIR = os.path.abspath(args[0]) if args else "/root/agent"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def fetch_module(name):
    if OFFLINE_DIR:
        data = open(os.path.join(OFFLINE_DIR, name), "rb").read()
    else:
        with urllib.request.urlopen(RAW_BASE + name, timeout=40) as resp:
            data = resp.read()
    actual = sha256_bytes(data)
    if actual != EXPECTED_SHA256[name]:
        raise RuntimeError(f"sha256 модуля {name} не совпал: {actual} вместо {EXPECTED_SHA256[name]}")
    return data


def run(cmd, cwd=None, timeout=600):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def compose_cmd():
    rc, _ = run(["docker", "compose", "version"], timeout=30)
    return ["docker", "compose"] if rc == 0 else ["docker-compose"]


def atomic_write(path, data):
    tmp = path + ".tmp_zu_install"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def restore(agent_dir, backup_dir, existed_before):
    for name, existed in existed_before.items():
        dst = os.path.join(agent_dir, name)
        src = os.path.join(backup_dir, name)
        if existed and os.path.exists(src):
            shutil.copy2(src, dst)
        elif not existed and os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass


def main():
    if os.geteuid() != 0 and not SKIP_DOCKER:
        print("Запустите от root.", file=sys.stderr)
        sys.exit(2)
    for req in ("app.py", "memory_store.py", "docker-compose.yml"):
        if not os.path.exists(os.path.join(AGENT_DIR, req)):
            print(f"Не найден {req} в {AGENT_DIR}.", file=sys.stderr)
            sys.exit(2)

    try:
        ws_bytes = fetch_module("zu_workspace.py")
        patch_bytes = fetch_module("zu_patch.py")
    except Exception as e:
        print(f"DOWNLOAD_ABORT: не удалось получить или проверить модули кода: {e}", file=sys.stderr)
        sys.exit(3)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_dir = os.path.join(AGENT_DIR, f"backups_zu_v1_{stamp}")
    os.makedirs(backup_dir, exist_ok=True)
    names = ["app.py", "memory_store.py", "zu_workspace.py", "seed_zu.json"]
    existed_before = {}
    for name in names:
        p = os.path.join(AGENT_DIR, name)
        existed_before[name] = os.path.exists(p)
        if existed_before[name]:
            shutil.copy2(p, os.path.join(backup_dir, name))

    app_path = os.path.join(AGENT_DIR, "app.py")
    mem_path = os.path.join(AGENT_DIR, "memory_store.py")
    old_app = open(app_path, "rb").read()
    old_mem = open(mem_path, "rb").read()

    ns = {}
    try:
        exec(compile(patch_bytes, "zu_patch_dl.py", "exec"), ns)
        new_app = ns["patch_app"](old_app.decode("utf-8")).encode("utf-8")
        new_mem = ns["patch_memory_store"](old_mem.decode("utf-8")).encode("utf-8")
    except Exception as e:
        print(f"PATCH_ABORT: {e}. Рабочие файлы не изменялись (бэкап в {backup_dir}).", file=sys.stderr)
        sys.exit(4)

    atomic_write(app_path, new_app)
    atomic_write(mem_path, new_mem)
    atomic_write(os.path.join(AGENT_DIR, "zu_workspace.py"), ws_bytes)
    try:
        for fn in ("app.py", "memory_store.py", "zu_workspace.py"):
            py_compile.compile(os.path.join(AGENT_DIR, fn),
                               cfile=os.path.join(backup_dir, fn + ".pyc"), doraise=True)
    except Exception as e:
        print(f"Синтаксическая ошибка, откат файлов: {e}", file=sys.stderr)
        restore(AGENT_DIR, backup_dir, existed_before)
        sys.exit(5)

    print(f"Код обновлён. Бэкап прежних файлов: {backup_dir}", flush=True)
    if SKIP_DOCKER:
        print("ZU_BRIDGE_V1_FILES_OK")
        return

    cc = compose_cmd()
    rc, out = run(cc + ["up", "-d", "--build"], cwd=AGENT_DIR, timeout=600)
    if rc != 0:
        print("Ошибка пересборки контейнера, откатываю код:\n" + out[-2500:], file=sys.stderr)
        restore(AGENT_DIR, backup_dir, existed_before)
        run(cc + ["up", "-d", "--build"], cwd=AGENT_DIR, timeout=600)
        sys.exit(6)

    ok = False
    last_err = ""
    inner_check = (
        "import os, json, urllib.request; "
        "base='http://127.0.0.1:8000'; k=os.environ['AGENT_KEY']; "
        "r=urllib.request.Request(base+'/workspace/zu', headers={'x-api-key': k}); "
        "d=json.loads(urllib.request.urlopen(r, timeout=10).read().decode()); "
        "print(json.dumps({'ok': d.get('ok'), 'present_count': d.get('present_count')}))"
    )
    deadline = time.time() + 150
    while time.time() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/openapi.json", timeout=5) as resp:
                spec = json.loads(resp.read().decode("utf-8"))
            if "/workspace/zu/files/{key}" not in (spec.get("paths") or {}):
                last_err = "маршрут /workspace/zu не найден в openapi"
                time.sleep(3)
                continue
            rc2, out2 = run(cc + ["exec", "-T", "agent", "python3", "-c", inner_check], cwd=AGENT_DIR, timeout=30)
            if rc2 == 0 and '"ok": true' in out2.replace("True", "true"):
                print("Проверка API изнутри контейнера пройдена: " + out2.strip().splitlines()[-1], flush=True)
                ok = True
                break
            last_err = out2[-300:]
        except Exception as e:
            last_err = str(e)[:200]
        time.sleep(3)

    if not ok:
        _, logs = run(cc + ["logs", "--tail=60", "agent"], cwd=AGENT_DIR, timeout=30)
        print("Проверка не прошла, откатываю прежний код. Логи:\n" + logs[-2500:], file=sys.stderr)
        print("Причина: " + last_err, file=sys.stderr)
        restore(AGENT_DIR, backup_dir, existed_before)
        run(cc + ["up", "-d", "--build"], cwd=AGENT_DIR, timeout=600)
        sys.exit(7)

    print("ZU_BRIDGE_V1_OK")
    print("Прежний контур свода добычи не менялся. Данные в data/zu/ переживают пересборку контейнера.")


if __name__ == "__main__":
    main()
