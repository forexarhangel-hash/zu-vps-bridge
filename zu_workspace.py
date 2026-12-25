import os
import io
import re
import json
import shutil
import zipfile
import threading
from datetime import datetime

import openpyxl
import svod_crc

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class ZuWorkspaceError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


SLOTS = {
    "finplan": {
        "filename": "finplan_master.xlsx",
        "download_name": "План финансирования 2027-2031.xlsx",
        "kind": "xlsx",
        "title": "План финансирования 2027-2031 (центральный рабочий файл)",
        "recalc_default": True,
    },
    "reestr_stepanov": {
        "filename": "reestr_stepanov.xlsx",
        "download_name": "Сведения о ЗУ Степанов (план продаж 2027-2031).xlsx",
        "kind": "xlsx",
        "title": "Реестр Сведения о ЗУ: ИП Степанов",
    },
    "reestr_nikitin": {
        "filename": "reestr_nikitin.xlsx",
        "download_name": "Сведения о ЗУ Никитин (план продаж 2027-2031).xlsx",
        "kind": "xlsx",
        "title": "Реестр Сведения о ЗУ: ИП Никитин",
    },
    "reestr_greencity": {
        "filename": "reestr_greencity.xlsx",
        "download_name": "Сведения о ЗУ Грин Сити (план продаж 2027-2031).xlsx",
        "kind": "xlsx",
        "title": "Реестр Сведения о ЗУ: ООО Грин Сити",
    },
    "svod_plan": {
        "filename": "svod_plan_2027_2028.xlsx",
        "download_name": "Сводный план 3 лиц 2027-2028.xlsx",
        "kind": "xlsx",
        "title": "Сводный план 3 лиц 2027-2028 (аналитическая база)",
    },
    "grafik_kontrol": {
        "filename": "grafik_kontrol_2027.xlsx",
        "download_name": "График контроля планов работы 2027.xlsx",
        "kind": "xlsx",
        "title": "График контроля планов работы 2027",
    },
    "app_data": {
        "filename": "app_data.xlsx",
        "download_name": "Данные для приложения.xlsx",
        "kind": "xlsx",
        "title": "Комбинированный файл данных для мобильного приложения",
    },
    "zapisnaya": {
        "filename": "zapisnaya_finplan_2027_2031.docx",
        "download_name": "Записка руководителю - план финансирования 2027-2031.docx",
        "kind": "docx",
        "title": "Записка руководителю по плану финансирования 2027-2031",
    },
    "plan_stepanov": {
        "filename": "plan_stepanov_2027.docx",
        "download_name": "План работы ИП Степанова А.В. на 2027 год.docx",
        "kind": "docx",
        "title": "План работы ИП Степанова на 2027 год",
    },
    "plan_nikitin": {
        "filename": "plan_nikitin_2027.docx",
        "download_name": "План работы ИП Никитина на 2027 год.docx",
        "kind": "docx",
        "title": "План работы ИП Никитина на 2027 год",
    },
    "plan_greencity": {
        "filename": "plan_greencity_2027.docx",
        "download_name": "План работы ООО Грин Сити на 2027 год.docx",
        "kind": "docx",
        "title": "План работы ООО Грин Сити на 2027 год",
    },
    "otchet_stepanov": {
        "filename": "otchet_stepanov_2027.xlsx",
        "download_name": "Отчет о выполнении плана работы 2027 - ИП Степанов.xlsx",
        "kind": "xlsx",
        "title": "Отчёт о выполнении плана работы 2027: ИП Степанов",
    },
    "otchet_nikitin": {
        "filename": "otchet_nikitin_2027.xlsx",
        "download_name": "Отчет о выполнении плана работы 2027 - ИП Никитин.xlsx",
        "kind": "xlsx",
        "title": "Отчёт о выполнении плана работы 2027: ИП Никитин",
    },
    "otchet_greencity": {
        "filename": "otchet_greencity_2027.xlsx",
        "download_name": "Отчет о выполнении плана работы 2027 - ООО Грин Сити.xlsx",
        "kind": "xlsx",
        "title": "Отчёт о выполнении плана работы 2027: ООО Грин Сити",
    },
}

KEY_ALIASES = {
    "master": "finplan",
    "plan": "finplan",
    "finplan_master": "finplan",
    "финплан": "finplan",
    "svod": "svod_plan",
    "svod_plan_2027_2028": "svod_plan",
    "stepanov": "reestr_stepanov",
    "nikitin": "reestr_nikitin",
    "greencity": "reestr_greencity",
    "grin_city": "reestr_greencity",
    "reestr_gs": "reestr_greencity",
    "app": "app_data",
    "zapiska": "zapisnaya",
}

_FINPLAN_REQUIRED_SHEETS = {"Кратко для руководителя", "Свод", "Продажа ЗУ"}


def sha256_bytes(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_kind(data):
    if not data or len(data) < 500:
        raise ZuWorkspaceError("Файл пустой или слишком маленький (меньше 500 байт)")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            bad = zf.testzip()
            if bad:
                raise ZuWorkspaceError(f"Архив Office повреждён (первый сбойный элемент: {bad})", 400)
            names = set(zf.namelist())
            if "xl/workbook.xml" in names:
                return "xlsx"
            if "word/document.xml" in names:
                return "docx"
    except zipfile.BadZipFile:
        raise ZuWorkspaceError("Файл не является корректным .xlsx или .docx (ожидается ZIP-контейнер Office)", 400)
    raise ZuWorkspaceError("Внутри архива не найдено ни книги Excel, ни документа Word", 400)


def finplan_summary(path):
    """Краткая сводка по листу «Кратко для руководителя» из пересчитанной книги."""
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb["Кратко для руководителя"]
        rows = list(ws.iter_rows(min_row=1, max_row=min(ws.max_row or 120, 120), max_col=7, values_only=True))
        blocks = []
        current = None
        targets = {"ИП Степанов", "ИП Никитин", "ООО «Грин Сити»", "Всего"}
        for row in rows:
            label = row[0]
            if isinstance(label, str) and label.strip() in targets and str(row[1]) in ("2027", "2027.0"):
                current = {"name": label.strip(), "years": [2027, 2028, 2029, 2030, 2031]}
                blocks.append(current)
                continue
            if current is None or not isinstance(label, str):
                continue
            key = None
            if label.startswith("Итого доходы"):
                key = "income_2027_2031"
            elif label.startswith("Итого расходы"):
                key = "expense_2027_2031"
            elif label.upper().startswith("ОСТАТОК"):
                key = "balance_end_2027_2031"
            elif label.startswith("Выплата участнику"):
                key = "payout_2027_2031"
            if key:
                vals = []
                for v in row[1:6]:
                    if isinstance(v, (int, float)):
                        vals.append(round(float(v), 1))
                    else:
                        vals.append(None)
                current[key] = vals
        return {
            "sheet_count": len(wb.sheetnames),
            "sheets": list(wb.sheetnames),
            "kratko_blocks": blocks,
        }
    finally:
        wb.close()


class ZuWorkspace:
    def __init__(self, data_dir):
        self.root = os.path.join(data_dir, "zu")
        self.backup_dir = os.path.join(self.root, "backups")
        self.lock = threading.RLock()
        os.makedirs(self.backup_dir, exist_ok=True)

    def normalize_key(self, key):
        raw = (key or "").strip().lower()
        raw = KEY_ALIASES.get(raw, raw)
        if raw in SLOTS:
            return raw
        if re.match(r"^[a-z][a-z0-9_]{1,40}$", raw):
            return raw
        raise ZuWorkspaceError(
            "Недопустимый ключ файла. Для известных документов используйте ключи из /workspace/zu "
            "или короткий латинский ключ (например pdss_gs, pdss_stepanov).",
            400,
        )

    def _slot_spec(self, key):
        return SLOTS.get(key, {"title": f"Дополнительный файл {key}"})

    def _slot_path(self, key):
        spec = SLOTS.get(key)
        if spec:
            return os.path.join(self.root, spec["filename"])
        for ext in (".xlsx", ".docx"):
            p = os.path.join(self.root, key + ext)
            if os.path.exists(p):
                return p
        return os.path.join(self.root, key + ".xlsx")

    def _meta_for_path(self, key, path, extra_title=""):
        spec = self._slot_spec(key)
        st = os.stat(path)
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        return {
            "key": key,
            "title": extra_title or spec.get("title") or key,
            "size": st.st_size,
            "sha256": sha256_file(path),
            "modified_iso": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "ext": ext,
            "media_type": XLSX_MIME if ext == "xlsx" else DOCX_MIME,
            "download_name": spec.get("download_name") or f"{key}.{ext}",
        }

    def list_files(self):
        with self.lock:
            result = []
            for key in SLOTS:
                p = self._slot_path(key)
                if os.path.exists(p):
                    result.append(self._meta_for_path(key, p))
            known_names = {spec["filename"] for spec in SLOTS.values()}
            if os.path.isdir(self.root):
                for name in sorted(os.listdir(self.root)):
                    if name in known_names or name.endswith(".json") or name.startswith("."):
                        continue
                    p = os.path.join(self.root, name)
                    if not os.path.isfile(p):
                        continue
                    stem, ext = os.path.splitext(name)
                    if ext.lower() in (".xlsx", ".docx") and re.match(r"^[a-z][a-z0-9_]{1,40}$", stem):
                        if not any(item["key"] == stem for item in result):
                            result.append(self._meta_for_path(stem, p))
            return result

    def info(self):
        with self.lock:
            files = {item["key"]: item for item in self.list_files()}
            fin = files.get("finplan")
            summary = None
            if fin:
                try:
                    summary = finplan_summary(self._slot_path("finplan"))
                except Exception as e:
                    summary = {"error": str(e)[:200]}
            return {
                "ok": True,
                "project": "zu",
                "root": self.root,
                "finplan": fin,
                "finplan_summary": summary,
                "files": files,
                "present_count": len(files),
                "catalog": {
                    k: {"title": v["title"], "download_name": v["download_name"], "kind": v["kind"], "present": k in files}
                    for k, v in SLOTS.items()
                },
            }

    def file_bytes(self, key):
        key = self.normalize_key(key)
        with self.lock:
            p = self._slot_path(key)
            if not os.path.exists(p):
                raise ZuWorkspaceError(f"Файл «{key}» на сервере ещё не сохранён", 404)
            meta = self._meta_for_path(key, p)
            with open(p, "rb") as f:
                data = f.read()
            return data, meta

    def replace_file(self, key, data, expected_sha256="", note="", title="", memory_add=None, recalc=None):
        key = self.normalize_key(key)
        kind = detect_kind(data)
        limit = 30 * 1024 * 1024 if kind == "xlsx" else 20 * 1024 * 1024
        if len(data) > limit:
            raise ZuWorkspaceError(f"Файл больше допустимого размера ({limit // (1024 * 1024)} МБ)", 413)

        spec = self._slot_spec(key)
        if "kind" in spec and spec["kind"] != kind:
            raise ZuWorkspaceError(f"Для слота {key} ожидается .{spec['kind']}, получен .{kind}", 400)

        target = self._slot_path(key)
        if kind == "docx" and target.endswith(".xlsx"):
            target = os.path.join(self.root, key + ".docx")
        elif kind == "xlsx" and target.endswith(".docx"):
            target = os.path.join(self.root, key + ".xlsx")

        tmp_path = os.path.join(self.root, f"zu_upload_{os.getpid()}_{datetime.now().strftime('%H%M%S%f')}.{kind}")
        try:
            with open(tmp_path, "wb") as f:
                f.write(data)

            if kind == "xlsx":
                try:
                    wb = openpyxl.load_workbook(tmp_path, read_only=True, data_only=False)
                    sheetnames = list(wb.sheetnames)
                    wb.close()
                except Exception as e:
                    raise ZuWorkspaceError(f"Excel-файл не открывается: {str(e)[:200]}", 400)
                if key == "finplan":
                    missing = sorted(_FINPLAN_REQUIRED_SHEETS - set(sheetnames))
                    if missing:
                        raise ZuWorkspaceError(
                            "Это не похоже на план финансирования: нет листов " + ", ".join(missing), 400
                        )

            recalc_msg = "не требовался (исходные байты сохранены без перезаписи)"
            do_recalc = (key == "finplan") if recalc is None else bool(recalc)
            if kind == "xlsx" and do_recalc:
                recalc_ok, recalc_msg = svod_crc.recalc_with_libreoffice(tmp_path)
                if not recalc_ok and key == "finplan":
                    raise ZuWorkspaceError(f"Пересчёт LibreOffice финплана не прошёл, старая версия сохранена: {recalc_msg}", 422)
                if not recalc_ok:
                    recalc_msg = "пересчёт не применён, сохранён исходный файл: " + recalc_msg

            with self.lock:
                cur_exists = os.path.exists(target)
                cur_sha = sha256_file(target) if cur_exists else ""
                expected = (expected_sha256 or "").strip()
                if cur_exists:
                    if not expected:
                        raise ZuWorkspaceError(
                            "Файл уже есть на сервере. Для защиты правок нужен заголовок x-expected-sha256 текущей версии (см. GET /workspace/zu).",
                            428,
                        )
                    if expected != cur_sha:
                        raise ZuWorkspaceError(
                            "Файл на сервере уже изменился с момента вашего скачивания. Загрузите свежую версию; ваш файл НЕ перезаписан.",
                            409,
                        )

                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_rel = ""
                if cur_exists:
                    ext = os.path.splitext(target)[1]
                    backup_name = f"{key}_before_{stamp}{ext}"
                    backup_path = os.path.join(self.backup_dir, backup_name)
                    shutil.copy2(target, backup_path)
                    backup_rel = os.path.relpath(backup_path, self.root)

                os.replace(tmp_path, target)
                new_meta = self._meta_for_path(key, target, extra_title=(title or "").strip()[:200])
                new_meta["recalc"] = recalc_msg
                new_meta["backup"] = backup_rel

            if memory_add:
                try:
                    content = (
                        f"Файл ЗУ на VPS обновлён через API ({new_meta['key']} «{new_meta['download_name']}»). "
                        f"Время: {datetime.now().strftime('%d.%m.%Y %H:%M')}. Размер: {new_meta['size']} байт. "
                        f"Пересчёт: {recalc_msg}. sha256: {new_meta['sha256']}."
                    )
                    if backup_rel:
                        content += f" Резервная копия прежней версии: {backup_rel}."
                    note_clean = (note or "").strip()[:1000]
                    if note_clean:
                        content += " Комментарий: " + note_clean
                    memory_add(
                        project="zu",
                        content=content,
                        title=f"Обновление файла ЗУ {new_meta['key']} ({datetime.now().strftime('%d.%m.%Y %H:%M')})",
                        tags="авто,файл на VPS,ЗУ,обновление",
                        source="API файлов ЗУ на VPS, автоматическая запись",
                    )
                except Exception:
                    pass

            return {"ok": True, "file": new_meta, "recalc": recalc_msg}
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def status_text(self):
        info = self.info()
        lines = [f"Свод по ЗУ на VPS: сохранено файлов {info['present_count']} из основного комплекта {len(SLOTS)}."]
        fin = info.get("finplan")
        if fin:
            lines.append(f"Финплан: {fin['size']} байт, sha256 {fin['sha256'][:12]}..., изменён {fin['modified_iso']}.")
            summ = info.get("finplan_summary") or {}
            for b in summ.get("kratko_blocks") or []:
                inc = (b.get("income_2027_2031") or [None])[0]
                exp = (b.get("expense_2027_2031") or [None])[0]
                bal = (b.get("balance_end_2027_2031") or [None])[0]
                if inc is not None:
                    lines.append(f"• {b['name']}, 2027: доходы {inc:,.1f}, расходы {exp:,.1f}, остаток {bal:,.1f} тыс.руб".replace(",", " "))
        else:
            lines.append("Основная книга finplan ещё не загружена.")
        for key, item in info["files"].items():
            if key != "finplan":
                lines.append(f"• {key}: {item['size']} байт, {item['modified_iso'][:16]}")
        missing = [k for k, v in info["catalog"].items() if not v["present"]]
        if missing:
            lines.append("Пока нет на сервере: " + ", ".join(missing))
        return "\n".join(lines)
