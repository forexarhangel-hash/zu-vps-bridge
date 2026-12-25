import re
import zu_workspace

PERSON_NAMES = {
    "stepanov": "ИП Степанов",
    "nikitin": "ИП Никитин",
    "greencity": "ООО Грин Сити",
}


def _norm(value):
    return (value or "").lower().replace("ё", "е")


def _detect_person(text):
    found = []
    if "степанов" in text or "stepanov" in text:
        found.append("stepanov")
    if "никитин" in text or "nikitin" in text:
        found.append("nikitin")
    if "грин" in text or "сити" in text or "greencity" in text or "grin" in text or re.search(r"(?<![a-zа-я0-9])гс(?![a-zа-я0-9])", text):
        found.append("greencity")
    if len(found) == 1:
        return found[0]
    return None


def detect_slot(caption, filename, ws):
    cap_raw = (caption or "").strip()
    t = _norm(cap_raw + " " + (filename or ""))

    # 1) Явный ключ слота в подписи (латиницей), например: ЗУ pdss_gs или ЗУ reestr_stepanov.
    for token in re.findall(r"[a-z][a-z0-9_]{1,40}", _norm(cap_raw)):
        try:
            if token in ("zu", "up", "tg"):
                continue
            key = ws.normalize_key(token)
            if key in zu_workspace.SLOTS or token in ("pdss_gs", "pdss_stepanov", "pdss_nikitin", "pdss_greencity"):
                return key, "явный ключ из подписи"
        except Exception:
            pass

    person = _detect_person(t)

    # 2) ПДДС от бухгалтера: отдельные слоты, чтобы не перепутать с расчётным финпланом.
    if "пддс" in t:
        if person:
            return f"pdss_{person}", f"ПДДС {PERSON_NAMES[person]}"
        return None, "В подписи указано «ПДДС», но непонятно по какому лицу. Напишите подпись, например: ЗУ ПДДС Степанов (или Никитин / Грин Сити)."

    if "данные для приложения" in t:
        return "app_data", "комбинированные данные для приложения"
    if "сводный план" in t or "3 лиц" in t or "трех лиц" in t:
        return "svod_plan", "Сводный план 3 лиц"
    if "график контроля" in t:
        return "grafik_kontrol", "График контроля"
    if "записка" in t:
        return "zapisnaya", "Записка руководителю"

    if "финансирования" in t or "финансирование" in t or "финплан" in t or "finplan" in t:
        fname_low = _norm(filename)
        if fname_low.startswith("!") and person:
            return f"pdss_{person}", f"ПДДС финансирования {PERSON_NAMES[person]} (файл бухгалтера с «!»)"
        return "finplan", "План финансирования 2027-2031 (master)"

    if "сведения" in t or "реестр зу" in t:
        if person:
            return f"reestr_{person}", f"Сведения о ЗУ {PERSON_NAMES[person]}"
        return None, "Похоже на реестр «Сведения о ЗУ», но лицо не указано. Подпись примера: ЗУ Сведения Степанов."

    if "отчет" in t:
        if person:
            return f"otchet_{person}", f"Отчёт о выполнении плана работы 2027 {PERSON_NAMES[person]}"
        return None, "Похоже на отчёт исполнителя, но лицо не указано. Подпись примера: ЗУ Отчет Степанов."

    if "план работы" in t:
        if person:
            return f"plan_{person}", f"План работы 2027 {PERSON_NAMES[person]}"
        return None, "Похоже на «План работы 2027», но лицо не указано. Подпись примера: ЗУ План работы Никитин."

    if "деревн" in t or "апрельк" in t or "утренние зори" in t:
        return "derevni", "Реестр по деревням (выкуп домов)"

    return None, (
        "Не смог точно определить, в какой слот ЗУ положить этот файл, и ничего не перезаписал.\n"
        "Уточните подпись и пришлите файл ещё раз, например:\n"
        "• ЗУ финплан: план финансирования (master);\n"
        "• ЗУ ПДДС Степанов / ЗУ ПДДС Никитин / ЗУ ПДДС Грин Сити;\n"
        "• ЗУ Сведения Степанов (Никитин / Грин Сити);\n"
        "• ЗУ План работы ... или ЗУ Отчет ... (только 2027 г.);\n"
        "• ЗУ График контроля, ЗУ Сводный план, ЗУ Записка;\n"
        "• ЗУ reestr_stepanov или другой точный ключ слота латиницей."
    )


def is_zu_caption(caption):
    c = (caption or "").strip()
    return bool(re.match(r"^зу(?:\s|:|$)", c, flags=re.I)) or c.lower().startswith("/zu_up")


def handle_telegram(chat_id, doc, caption, app_mod):
    fname = doc.get("file_name") or "file"
    ext = fname.lower().rsplit(".", 1)[-1] if "." in fname else ""
    if ext not in ("xlsx", "docx"):
        app_mod.send_msg(chat_id, "Контур ЗУ принимает файлы .xlsx и .docx.")
        return

    clean_cap = re.sub(r"^\s*/zu_up\s*", " ", caption or "", flags=re.I)
    clean_cap = re.sub(r"^\s*зу\s*:?\s*", " ", clean_cap, flags=re.I).strip()
    slot, why = detect_slot(clean_cap, fname, app_mod.ZU_WS)
    if not slot:
        app_mod.send_msg(chat_id, why)
        return

    app_mod.send_msg(chat_id, f"Принимаю как «{why}» (слот {slot}). Скачиваю {fname} из Telegram…")
    try:
        data = app_mod.download_tg_file(doc["file_id"])
    except Exception as e:
        app_mod.send_msg(chat_id, f"Не удалось скачать файл из Telegram: {str(e)[:200]}")
        return

    try:
        cur = app_mod.ZU_WS.info().get("files", {}).get(slot)
        expected = cur["sha256"] if cur else ""
        res = app_mod.ZU_WS.replace_file(
            key=slot,
            data=data,
            expected_sha256=expected,
            note=f"Отправлено через Telegram бота с подписью «{clean_cap[:120]}». Исходное имя файла: {fname}.",
            memory_add=app_mod.MEMORY.add,
        )
    except zu_workspace.ZuWorkspaceError as e:
        app_mod.send_msg(chat_id, f"Файл не сохранён ({slot}): {e}")
        return
    except Exception as e:
        app_mod.send_msg(chat_id, f"Ошибка сохранения файла ЗУ: {str(e)[:250]}")
        return

    meta = res["file"]
    lines = [
        f"Сохранено в контур ЗУ на VPS: {meta['download_name']} (слот {meta['key']}).",
        f"Размер: {meta['size']} байт, sha256 {meta['sha256'][:16]}…",
        "Пересчёт: " + str(res.get("recalc") or meta.get("recalc", "")),
    ]
    if meta.get("backup"):
        lines.append("Прежняя версия этого слота сохранена в резервную копию.")
    if slot == "finplan":
        try:
            blocks = (app_mod.ZU_WS.info().get("finplan_summary") or {}).get("kratko_blocks") or []
            lines.append("Контроль за 2027 (тыс.руб):")
            for b in blocks:
                inc = (b.get("income_2027_2031") or [None])[0]
                exp = (b.get("expense_2027_2031") or [None])[0]
                bal = (b.get("balance_end_2027_2031") or [None])[0]
                if inc is not None:
                    s = f"• {b['name']}: доходы {inc:,.1f}, расходы {exp:,.1f}, остаток {bal:,.1f}".replace(",", " ")
                    lines.append(s)
        except Exception:
            pass
    lines.append("Событие записано в память ЗУ сервера, Kimi видит новую версию через /workspace/zu.")
    app_mod.send_msg(chat_id, "\n".join(lines))
