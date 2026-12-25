"""Мини-патч Telegram-маршрута документов для контура ЗУ (ZU_TG_UPLOAD_V1)."""


def _replace_once(text, old, new, label):
    cnt = text.count(old)
    if cnt != 1:
        raise RuntimeError(f"Якорь ZU_TG «{label}» найден {cnt} раз (ожидался 1); файл не изменён")
    return text.replace(old, new, 1)


HELPER_BLOCK = '''

# ZU_TG_UPLOAD_V1_HANDLER
def handle_zu_document_tg(chat_id, doc, caption):
    zu_tg_upload.handle_telegram(chat_id, doc, caption, globals_mod())


def globals_mod():
    import sys
    return sys.modules[__name__]
'''


def patch_app(text):
    if "# ZU_TG_UPLOAD_V1" in text:
        return text
    text = _replace_once(
        text,
        "import zu_workspace\n",
        "import zu_workspace\nimport zu_tg_upload\n",
        "import zu_tg_upload",
    )
    old_doc = (
        "    if msg.get(\"document\"):\n"
        "        try:\n"
        "            handle_svod_document(chat_id, msg[\"document\"], msg.get(\"caption\") or \"\")\n"
    )
    new_doc = (
        "    if msg.get(\"document\"):\n"
        "        try:\n"
        "            cap_doc = msg.get(\"caption\") or \"\"\n"
        "            # ZU_TG_UPLOAD_V1: файлы с подписью «ЗУ …» идут в контур ЗУ, остальные как раньше в свод добычи.\n"
        "            if zu_tg_upload.is_zu_caption(cap_doc):\n"
        "                handle_zu_document_tg(chat_id, msg[\"document\"], cap_doc)\n"
        "            else:\n"
        "                handle_svod_document(chat_id, msg[\"document\"], cap_doc)\n"
    )
    text = _replace_once(text, old_doc, new_doc, "document routing")
    return text.rstrip() + "\n" + HELPER_BLOCK.lstrip("\n") + "\n"
