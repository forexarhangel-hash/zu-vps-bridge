"""Идемпотентный патч app.py и memory_store.py для контура «Свод по ЗУ» (ZU_BRIDGE_V1)."""


def _replace_once(text, old, new, label):
    cnt = text.count(old)
    if cnt != 1:
        raise RuntimeError(f"Якорь патча ЗУ «{label}» найден {cnt} раз (ожидался 1 раз); файл не изменён")
    return text.replace(old, new, 1)


def patch_memory_store(text):
    if '"зу": "zu"' in text:
        return text
    anchor = '    "svod": "svod",\n'
    addition = (
        '    "зу": "zu", "свод зу": "zu", "свод по зу": "zu", "по зу": "zu",\n'
        '    "земля": "zu", "земли": "zu", "земельные участки": "zu", "земельных участков": "zu",\n'
        '    "пддс": "zu", "по пддс": "zu", "план зу": "zu", "план 2027": "zu",\n'
        '    "план оформления зу": "zu", "оформление зу": "zu", "zu": "zu",\n'
    )
    return _replace_once(text, anchor, anchor + addition, "memory_store._ALIASES")


API_AND_TG_BLOCK = r'''

# ZU_BRIDGE_V1_API
# -------------------- Контур «Свод по ЗУ»: файлы на VPS (отдельно от свода добычи) --------------------
from urllib.parse import quote as _zu_urlquote


@app.get("/workspace/zu")
def zu_workspace_info_api(x_api_key: str = Header(default="")):
    check_memory_key(x_api_key)
    return ZU_WS.info()


@app.get("/workspace/zu/files/{key}")
def zu_workspace_download_api(key: str, x_api_key: str = Header(default="")):
    check_memory_key(x_api_key)
    try:
        data, meta = ZU_WS.file_bytes(key)
    except zu_workspace.ZuWorkspaceError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    quoted = _zu_urlquote(meta["download_name"])
    headers = {
        "X-Zu-SHA256": meta["sha256"],
        "X-Zu-Key": meta["key"],
        "Cache-Control": "no-store",
        "Content-Disposition": f"attachment; filename=\"{meta['key']}.{meta['ext']}\"; filename*=UTF-8''{quoted}",
    }
    return Response(content=data, media_type=meta["media_type"], headers=headers)


@app.put("/workspace/zu/files/{key}")
async def zu_workspace_upload_api(
    key: str,
    request: Request,
    x_api_key: str = Header(default=""),
    x_expected_sha256: str = Header(default=""),
    note: str = "",
    recalc: str = "",
):
    check_memory_key(x_api_key)
    data = await request.body()
    recalc_flag = None
    if recalc.lower() in ("1", "true", "yes"):
        recalc_flag = True
    elif recalc.lower() in ("0", "false", "no"):
        recalc_flag = False
    try:
        return ZU_WS.replace_file(
            key=key,
            data=data,
            expected_sha256=x_expected_sha256.strip(),
            note=note[:1000],
            recalc=recalc_flag,
            memory_add=MEMORY.add,
        )
    except zu_workspace.ZuWorkspaceError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Обновление файла ЗУ не завершено, прежняя версия сохранена: {str(e)[:300]}")


@app.get("/workspace/zu/finplan")
def zu_finplan_download_api(x_api_key: str = Header(default="")):
    return zu_workspace_download_api("finplan", x_api_key=x_api_key)


@app.put("/workspace/zu/finplan")
async def zu_finplan_upload_api(request: Request, x_api_key: str = Header(default=""), x_expected_sha256: str = Header(default=""), note: str = ""):
    return await zu_workspace_upload_api("finplan", request, x_api_key=x_api_key, x_expected_sha256=x_expected_sha256, note=note)


# ZU_BRIDGE_V1_TG_HELPERS
def send_zu_files(chat_id, send_all=False):
    sent = []
    for key in (["finplan"] if not send_all else list(zu_workspace.SLOTS.keys())):
        try:
            data, meta = ZU_WS.file_bytes(key)
        except zu_workspace.ZuWorkspaceError:
            continue
        send_doc_file(chat_id, meta["download_name"], data, caption="Файл ЗУ с VPS: " + meta["download_name"])
        sent.append(meta["key"])
    if not sent:
        send_msg(chat_id, "На сервере пока нет файлов ЗУ. Их загружает Kimi через API или после первичной синхронизации.")
        return
    tail = ""
    if not send_all:
        info = ZU_WS.info()
        others = [k for k in info["files"] if k != "finplan"]
        if others:
            tail = "\nТакже уже на сервере: " + ", ".join(others) + ". Полный пакет: /zu_files all"
        else:
            tail = "\nПолный пакет всех загруженных документов: /zu_files all"
    send_msg(chat_id, f"Отправлено файлов ЗУ: {len(sent)}." + tail)
'''


def patch_app(text):
    if "# ZU_BRIDGE_V1_API" in text:
        return text

    text = _replace_once(
        text,
        "import workspace_files\n",
        "import workspace_files\nimport zu_workspace\n",
        "import zu_workspace",
    )
    text = _replace_once(
        text,
        "SVOD_WS = workspace_files.SvodWorkspace(DATA_DIR)\n",
        "SVOD_WS = workspace_files.SvodWorkspace(DATA_DIR)\nZU_WS = zu_workspace.ZuWorkspace(DATA_DIR)\n",
        "ZU_WS init",
    )
    text = _replace_once(
        text,
        "    except Exception:\n        traceback.print_exc()\n    if BOT_TOKEN and OWNER_ID:",
        "    except Exception:\n        traceback.print_exc()\n"
        "    # ZU_BRIDGE_V1_SEED\n"
        "    try:\n"
        "        seed_zu_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), \"seed_zu.json\")\n"
        "        if os.path.exists(seed_zu_path):\n"
        "            with open(seed_zu_path, \"r\", encoding=\"utf-8\") as f:\n"
        "                seed_zu_items = json.load(f)\n"
        "            added_zu = MEMORY.seed_if_empty(\"zu\", seed_zu_items)\n"
        "            if added_zu:\n"
        "                print(f\"Memory seed: added {added_zu} zu records\", flush=True)\n"
        "    except Exception:\n"
        "        traceback.print_exc()\n"
        "    if BOT_TOKEN and OWNER_ID:",
        "lifespan seed",
    )
    text = _replace_once(
        text,
        '        (r"^(?:для\\s+свода|в\\s+свод|свод)\\s*:\\s*(.+)$", "svod"),\n',
        '        (r"^(?:для\\s+свода|в\\s+свод|свод)\\s*:\\s*(.+)$", "svod"),\n'
        '        (r"^(?:для\\s+зу|по\\s+зу|в\\s+зу|для\\s+пддс|по\\s+пддс|зу)\\s*:\\s*(.+)$", "zu"),\n',
        "add memory pattern",
    )
    text = _replace_once(
        text,
        '            body = re.sub(r"^для\\s+свода\\s*[:,]?\\s*", "свод: ", body, flags=re.I)\n',
        '            body = re.sub(r"^для\\s+свода\\s*[:,]?\\s*", "свод: ", body, flags=re.I)\n'
        '            body = re.sub(r"^(?:для|по)\\s+зу\\s*[:,]?\\s*", "зу: ", body, flags=re.I)\n'
        '            body = re.sub(r"^для\\s+пддс\\s*[:,]?\\s*", "зу: ", body, flags=re.I)\n',
        "natural remember zu",
    )
    text = _replace_once(
        text,
        '    m = re.match(r"^память(?:\\s+свода)?\\s*:\\s*(.+)$", text, flags=re.I | re.S)\n',
        '    mz = re.match(r"^память\\s+(?:по\\s+)?(?:зу|пддс)\\s*:\\s*(.+)$", text, flags=re.I | re.S)\n'
        '    if mz:\n'
        '        q = mz.group(1).strip()\n'
        '        try:\n'
        '            ans, _ = MEMORY.answer(q, project="zu", kimi_chat=kimi_chat if MOONSHOT_KEY else None)\n'
        '            send_msg(chat_id, ans)\n'
        '        except Exception:\n'
        '            traceback.print_exc()\n'
        '            send_msg(chat_id, memory_store.format_search_results(MEMORY.search(q, project="zu", limit=6)))\n'
        '        return True\n'
        '    m = re.match(r"^память(?:\\s+свода)?\\s*:\\s*(.+)$", text, flags=re.I | re.S)\n',
        "natural ask zu",
    )
    text = _replace_once(
        text,
        '        elif cmd == "/svod_files":\n            send_svod_files(chat_id)\n',
        '        elif cmd == "/zu":\n            send_msg(chat_id, ZU_WS.status_text())\n            return\n'
        '        elif cmd == "/zu_files":\n            send_zu_files(chat_id, send_all=(text.split(maxsplit=1)[1].strip().lower() == "all" if len(text.split(maxsplit=1)) > 1 else False))\n            return\n'
        '        elif cmd == "/svod_files":\n            send_svod_files(chat_id)\n',
        "commands /zu /zu_files",
    )
    text = _replace_once(
        text,
        '    "• /svod_files — скачать текущую книгу и реестр с сервера; /connect_kimi — приватный файл подключения для Kimi.\\n\\n"',
        '    "• /svod_files — скачать текущую книгу и реестр с сервера; /connect_kimi — приватный файл подключения для Kimi.\\n"\n'
        '    "• Свод по ЗУ: /zu: статус файлов и финплана на сервере, /zu_files: скачать финплан, «Запомни для ЗУ: …» и «Память ЗУ: вопрос» для отдельной памяти ЗУ.\\n\\n"',
        "help text zu",
    )
    return text.rstrip() + "\n" + API_AND_TG_BLOCK.lstrip("\n") + "\n"
