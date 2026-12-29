"""Компоненты голосового поиска: установка, ежедневное обновление, проверка и откат.

    slimhub-voice install          поставить недостающее (вызывает install.sh)
    slimhub-voice install --no-model       то же без модели распознавания (install.sh --no-voice)
    slimhub-voice install --default-model  вернуть модель по умолчанию, если ставили без неё (install.sh)
    slimhub-voice update           проверить обновления YouTube и поставить недостающее
    slimhub-voice update --timer   то же по расписанию: ночью, не во время просмотра и копирования
    slimhub-voice model <имя>      выбрать модель распознавания (при необходимости скачать)
    slimhub-voice status           что установлено
    slimhub-voice check            проверить распознавание на тестовых записях

Обновляется только YouTube (yt-dlp и Deno): берётся последняя версия от разработчика. Библиотека распознавания закреплена
(STT_VERSION) и меняется только вместе со Slimhub; модели скачиваются по выбору пользователя и сами не обновляются. Всё новое
ставится рядом со старым, проходит проверку и только потом становится рабочим; не прошло — остаётся прежнее. Всё лежит в
домашней папке пользователя экрана (права root не нужны):

  ~/.local/share/slimhub/voice/
    state.json              рабочие версии, скачанные модели, выбранная модель, ошибки
    run.json                ход идущей установки
    versions/<компонент>-<версия>/

Компоненты: stt — sherpa-onnx (PyPI); model — выбранная модель из MODELS (сборки k2-fsa); youtube — yt-dlp и Deno (PyPI).
Микрофон пульта отдельной программы не требует (remote.py); прежний компонент remote (демон ATVVoice) убирается сам.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from slimhub import config

from . import SAMPLES, root

log = logging.getLogger("slimhub.voice.update")

NAMES = ("model", "stt", "youtube")
# Версия sherpa-onnx, проверенная со всеми моделями MODELS. Менять только после такой проверки.
STT_VERSION = "2.0.4"
MODEL_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
# size — загрузка, МБ; need — сколько свободного места нужно на время установки; langs — какие тестовые записи проходить
MODELS = {
    "parakeet3": {"name": "Parakeet TDT 0.6B v3", "file": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
                  "langs": ("ru", "de", "en"), "size": 488, "need": 2.5e9, "license": "NVIDIA, CC BY 4.0"},
    "gigaam3": {"name": "GigaAM v3", "file": "sherpa-onnx-nemo-transducer-punct-giga-am-v3-russian-2025-12-16",
                "langs": ("ru",), "size": 170, "need": 0.8e9, "license": "Sber, MIT"},
    "fastconformer-de": {"name": "FastConformer German", "file": "sherpa-onnx-nemo-transducer-stt_de_fastconformer_hybrid_large_pc-int8",
                         "langs": ("de",), "size": 108, "need": 0.5e9, "license": "NVIDIA, CC BY 4.0"},
    "parakeet2": {"name": "Parakeet TDT 0.6B v2", "file": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8",
                  "langs": ("en",), "size": 482, "need": 2.5e9, "license": "NVIDIA, CC BY 4.0"},
}
DEFAULT_MODEL = "parakeet3"


def model_url(mid: str) -> str:
    return MODEL_BASE + MODELS[mid]["file"] + ".tar.bz2"


MODEL_KEEP = re.compile(r"\.(onnx|weights|data|config|vocab)$|^tokens\.txt$|^README\.md$")
NEED_FREE = {"model": 2.5e9, "stt": 0.6e9, "youtube": 0.6e9}      # для модели точнее — MODELS[..]["need"]
RETRY_BAD_S = 7 * 86400         # не прошедшую проверку версию повторно не скачиваем неделю
WAIT_BUSY_S = 3 * 3600
UA = {"User-Agent": "slimhub-voice"}

# Тестовые записи: синтезированы голосами Piper dmitri, thorsten (CC0) и ljspeech (общественное достояние)
CHECKS = {"ru.wav": ("ru", "открой сетевые папки"), "de.wav": ("de", "öffne die netzwerkordner"),
          "en.wav": ("en", "open sound settings")}
CHECK_MATCH = 0.8


class UpdateError(Exception):
    """code: network | space | check | unpack | install | unsupported"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


# ---------- состояние ----------
def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def state() -> dict:
    d = _read(root() / "state.json")
    for k in ("components", "errors", "bad", "models"):
        if not isinstance(d.get(k), dict):
            d[k] = {}
    for k in ("components", "errors"):      # прежние компоненты (remote — демон ATVVoice) забываем, clean() удалит файлы
        d[k] = {n: v for n, v in d[k].items() if n in NAMES}
    d["models"] = {n: v for n, v in d["models"].items() if n in MODELS}
    c = d["components"].get("model")
    if c:                                   # установка до выбора моделей: это модель по умолчанию
        c.setdefault("id", DEFAULT_MODEL)
        d["models"].setdefault(c["id"], {k: c.get(k) for k in ("path", "version", "ts")})
    d["noModel"] = bool(d.get("noModel")) and not c      # ставили без модели и ещё не выбрали
    if d.get("active") not in MODELS:
        d["active"] = c["id"] if c else DEFAULT_MODEL
    if d["noModel"]:
        d["active"] = None
    return d


def _alive(pid) -> bool:
    try:
        return "slimhub" in Path(f"/proc/{int(pid)}/cmdline").read_text(errors="replace")
    except (OSError, TypeError, ValueError):
        return False


def running() -> dict | None:
    """Идущая установка: {name, step, pct} или None."""
    r = _read(root() / "run.json")
    return r if r.get("name") and _alive(r.get("pid")) else None


PY = f"{sys.version_info[0]}.{sys.version_info[1]}"


def _ok(name: str, c: dict | None) -> bool:
    """Компонент на месте. Окружения Python привязаны к версии Python системы: после обновления Ubuntu они ставятся заново."""
    if not c or not c.get("path") or not os.path.isdir(c["path"]):
        return False
    return name not in ("stt", "youtube") or c.get("py") == PY


def path(name: str, st: dict | None = None) -> Path | None:
    c = (st or state())["components"].get(name)
    return Path(c["path"]) if _ok(name, c) else None


def tools() -> dict:
    """Рабочие пути: python и model — распознавание, ytdlp — YouTube."""
    st = state()
    stt, model, yt = (path(n, st) for n in ("stt", "model", "youtube"))
    return {"python": str(stt / "bin" / "python") if stt else None, "model": str(model) if model else None,
            "ytdlp": str(yt / "bin" / "yt-dlp") if yt else None}


def summary() -> dict:
    """Для интерфейса: {ready, youtube, running, components: {имя: {version, updated}}, models: [...], errors: {имя: код},
    modelError: {id, code} | None, checked}."""
    st = state()
    comp = {n: {"version": c.get("version"), "updated": c.get("ts")} for n, c in st["components"].items() if _ok(n, c)}
    models = [{"id": mid, "name": m["name"], "langs": list(m["langs"]), "size": m["size"], "license": m["license"],
               "installed": os.path.isdir((st["models"].get(mid) or {}).get("path") or ""),
               "active": mid == st["active"]} for mid, m in MODELS.items()]
    bad = st["errors"].get("model") or {}
    return {"ready": "stt" in comp and "model" in comp, "youtube": "youtube" in comp, "components": comp, "models": models,
            "errors": {n: e.get("code") for n, e in st["errors"].items()},
            "modelError": {"id": bad.get("id") or st["active"], "code": bad.get("code")} if bad else None,
            "noModel": st["noModel"], "checked": st.get("checked"), "running": running()}


# ---------- сеть ----------
def _open(url: str, headers: dict | None = None, timeout: float = 30):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=dict(UA, **(headers or {}))), timeout=timeout)
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError("network", f"{url}: {e}") from None


def _json(url: str) -> dict:
    with _open(url) as r:
        try:
            return json.load(r)
        except ValueError as e:
            raise UpdateError("network", f"{url}: {e}") from None


def pypi(name: str) -> str:
    v = str(_json(f"https://pypi.org/pypi/{name}/json")["info"]["version"])
    if not re.fullmatch(r"[0-9A-Za-z.+!-]{1,40}", v):
        raise UpdateError("network", f"{name}: version {v!r}")
    return v


class Progress:
    def __init__(self):
        self.at = 0.0
        self.model = None       # какая модель ставится: интерфейс показывает ход в её строке

    def __call__(self, name: str, step: str, pct: int | None = None):
        now = time.monotonic()
        if pct is not None and pct < 100 and now - self.at < 0.7:
            return
        self.at = now
        _write(root() / "run.json", {"name": name, "step": step, "pct": pct, "pid": os.getpid(), "id": self.model})
        if pct is None or sys.stdout.isatty():
            print(f"  {name}: {step}" + (f" {pct} %" if pct is not None else ""), flush=True)


def download(url: str, dest: Path, tag: str, tell) -> None:
    """Скачать с продолжением прерванной загрузки. tag — отпечаток файла на сервере: сменился — начинаем сначала."""
    mark = dest.with_name(dest.name + ".tag")
    if not dest.exists() or not mark.exists() or mark.read_text() != tag:
        dest.unlink(missing_ok=True)
        mark.write_text(tag)
    for attempt in range(4):
        have = dest.stat().st_size if dest.exists() else 0
        try:
            r = _open(url, {"Range": f"bytes={have}-"} if have else {}, 60)
        except UpdateError as e:
            if have and "416" in str(e):        # файл уже скачан целиком
                return
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
            continue
        with r:
            if r.status != 206:
                have = 0
            total = have + int(r.headers.get("Content-Length") or 0)
            try:
                with open(dest, "ab" if have else "wb") as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                        have += len(b)
                        if total:
                            tell(min(99, have * 100 // total))
            except (OSError, urllib.error.URLError) as e:
                log.warning("загрузка прервалась: %s", e)
                continue
        if not total or have >= total:
            return
    raise UpdateError("network", "download incomplete")


# ---------- компоненты ----------
def make_venv(dest: Path, pkgs: list[str]) -> None:
    """Окружение Python с готовыми пакетами. Только wheel: код установки из пакетов не выполняется."""
    for argv in ([sys.executable, "-m", "venv", str(dest)],
                 [str(dest / "bin" / "python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                  "--no-input", "--only-binary", ":all:", *pkgs]):
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=1200, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise UpdateError("install", str(e)) from None
        if r.returncode:
            text = (r.stderr or r.stdout).strip()
            raise UpdateError("network" if re.search(r"connection|timed out|resolve", text, re.I) else "install", text[-400:])


def model_latest(mid: str) -> dict:
    with _open(model_url(mid)) as r:             # тело не читаем: нужны только заголовки
        tag = (r.headers.get("ETag") or "").strip('"')
        date = r.headers.get("Last-Modified") or ""
        size = r.headers.get("Content-Length") or ""
    if not tag and not date:
        raise UpdateError("network", "model: no version")
    try:
        day = time.strftime("%Y-%m-%d", time.strptime(date, "%a, %d %b %Y %H:%M:%S GMT"))
    except ValueError:
        day = ""
    fp = hashlib.sha1(f"{tag}|{date}|{size}".encode()).hexdigest()[:8]
    return {"version": f"{mid}-{day or 'x'}-{fp}", "tag": fp, "id": mid}


def model_install(dest: Path, new: dict, tell) -> None:
    part = root() / f"download-model-{new['id']}.tar.bz2"
    download(model_url(new["id"]), part, new["tag"], lambda p: tell("download", p))
    tell("unpack", None)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(part, "r|bz2") as t:
            for m in t:
                name = os.path.basename(m.name)
                if m.isfile() and "/test_wavs/" not in m.name and MODEL_KEEP.search(name):
                    with t.extractfile(m) as src, open(dest / name, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
    except (tarfile.TarError, OSError, EOFError) as e:
        raise UpdateError("unpack", str(e)) from None
    finally:
        part.unlink(missing_ok=True)
        part.with_name(part.name + ".tag").unlink(missing_ok=True)
    if not (dest / "tokens.txt").is_file():
        raise UpdateError("unpack", "tokens.txt")


def stt_check(python: str, model: str, mid: str = DEFAULT_MODEL) -> dict:
    """Распознать тестовые записи на языках модели. Возвращает {файл: текст}; не совпало — UpdateError(check)."""
    from . import engine, intent
    w = engine.Worker(python, model)
    out = {}
    try:
        for name, (lang, want) in CHECKS.items():
            if lang not in MODELS[mid]["langs"]:
                continue
            with wave.open(str(SAMPLES / name)) as f:
                pcm = f.readframes(f.getnframes())
            r = w.recognize(pcm, intent.hotwords(lang))
            out[name] = r["text"]
            if intent.similar(r["text"], want) < CHECK_MATCH:
                raise UpdateError("check", f"{name}: «{r['text']}», ожидалось «{want}»")
    except engine.EngineError as e:
        raise UpdateError("check", f"{e.code}: {e}") from None
    finally:
        w.close()
    return out


def youtube_latest() -> dict:
    return {"version": f"{pypi('yt-dlp')}+deno{pypi('deno')}"}


def youtube_check(dest: Path) -> None:
    """Пробный поиск и получение адреса видео: ломается обычно второе."""
    from slimhub.cinema.providers import ProviderError, youtube
    try:
        found = youtube.search("music", 3, exe=str(dest / "bin" / "yt-dlp"))
        if not found:
            raise UpdateError("check", "empty search")
        youtube.resolve(youtube.TEST_VIDEO, exe=str(dest / "bin" / "yt-dlp"))
    except ProviderError as e:
        raise UpdateError("network" if e.code == "network" else "check", f"{e.code}: {e}") from None


# ---------- обновление ----------
class Updater:
    def __init__(self, tell=None):
        self.tell = tell or Progress()
        self.st = state()
        self.fresh: dict[str, Path] = {}       # установленные, но ещё не проверенные версии

    def save(self):
        _write(root() / "state.json", self.st)

    def current(self, name: str) -> Path | None:
        return path(name, self.st)

    def fail(self, name: str, e: UpdateError, version: str | None = None):
        log.warning("%s: %s: %s", name, e.code, e)
        print(f"  {name}: {e.code}: {e}", flush=True)
        self.st["errors"][name] = {"code": e.code, "detail": str(e)[:400], "ts": int(time.time()), "version": version}
        if version and e.code in ("check", "unpack", "install"):
            self.st["bad"][name] = {"version": version, "ts": int(time.time())}
        self.save()

    def prepare(self, name: str, latest, install, only_missing: bool, need: float | None = None) -> str | None:
        """Поставить новую версию рядом со старой. Возвращает её номер или None, если ставить нечего."""
        cur = self.current(name)
        if cur and only_missing:
            return None
        try:
            new = latest()
        except UpdateError as e:
            if not cur or e.code != "network":      # нет сети и всё уже стоит — не ошибка, попробуем завтра
                self.fail(name, e)
            return None
        v = new["version"]
        if cur and self.st["components"][name].get("version") == v:
            self.st["errors"].pop(name, None)
            return None
        bad = self.st["bad"].get(name) or {}
        if cur and bad.get("version") == v and time.time() - bad.get("ts", 0) < RETRY_BAD_S:
            return None
        dest = root() / "versions" / f"{name}-{v}"
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            need = NEED_FREE[name] if need is None else need
            if shutil.disk_usage(root()).free < need:
                raise UpdateError("space", f"нужно {need / 1e9:.1f} ГБ")
            shutil.rmtree(dest, ignore_errors=True)
            install(dest, new, lambda step, pct=None: self.tell(name, step, pct))
        except (UpdateError, OSError) as e:
            shutil.rmtree(dest, ignore_errors=True)
            self.fail(name, e if isinstance(e, UpdateError) else UpdateError("install", str(e)), v)
            return None
        self.fresh[name] = dest
        return v

    def activate(self, name: str, version: str):
        old = self.st["components"].get(name) or {}
        dest = self.fresh.pop(name)
        self.st["components"][name] = {"version": version, "path": str(dest), "py": PY, "ts": int(time.time()),
                                       "prev": old.get("path") if _ok(name, old) else None}
        if name == "model":         # скачанные модели хранятся все (до удаления), прежняя версия отдельно не нужна
            mid = self.st["active"]
            self.st["components"][name].update(id=mid, prev=None)
            self.st["models"][mid] = {"path": str(dest), "version": version, "ts": int(time.time())}
        self.st["errors"].pop(name, None)
        self.st["bad"].pop(name, None)
        self.save()
        print(f"  {name}: {version}", flush=True)

    def drop(self, name: str):
        d = self.fresh.pop(name, None)
        if d:
            shutil.rmtree(d, ignore_errors=True)

    def install_model(self, mid: str, only_missing: bool) -> str | None:
        return self.prepare("model", lambda: model_latest(mid), model_install, only_missing, MODELS[mid]["need"])

    def speech(self, only_missing: bool = True):
        """Выбранная модель (если её нет) и закреплённая версия sherpa-onnx; вместе проверяются, потому что могут не
        подойти друг другу. Уже стоящее не обновляется: only_missing здесь ничего не меняет."""
        mid = self.st["active"]
        got = {"model": self.install_model(mid, True) if mid else None}     # без модели — только библиотека
        got["stt"] = self.prepare(
            "stt", lambda: {"version": STT_VERSION},
            lambda dest, new, tell: (tell("install"), make_venv(dest, [f"sherpa-onnx=={new['version']}", "numpy"])),
            False)
        fresh = [n for n in ("model", "stt") if got[n]]
        if not fresh:
            return
        self.tell("stt", "check")
        err = None
        for use in (fresh, ["stt"], ["model"]) if len(fresh) == 2 else (fresh,):
            pair = {n: self.fresh[n] if n in use else self.current(n) for n in ("model", "stt")}
            if not all(pair.values()):
                continue
            try:
                stt_check(str(pair["stt"] / "bin" / "python"), str(pair["model"]), mid)
            except UpdateError as e:
                err = err or e
                continue
            for n in use:
                self.activate(n, got[n])
            break
        for n in fresh:
            if n in self.fresh:
                if err:
                    self.fail(n, err, got[n])
                    self.drop(n)
                else:               # вторая половина ещё не установлена: эта подождёт следующего запуска
                    self.activate(n, got[n])

    def use_default(self, with_model: bool):
        """install.sh: --no-voice (with_model=False) не качает модель по умолчанию; уже скачанную не трогает."""
        if with_model:
            if self.st.get("noModel"):
                self.st.update(noModel=False, active=DEFAULT_MODEL)
        elif not self.current("model"):
            self.st.update(noModel=True, active=None)
            self.st["components"].pop("model", None)
            self.st["errors"].pop("model", None)

    def switch(self, mid: str):
        """Выбрать модель: скачать, если нет, проверить и только потом сделать рабочей."""
        self.st["errors"].pop("model", None)
        stt = self.current("stt")
        if not stt:                 # библиотеки ещё нет: ставим всё вместе
            self.st.update(noModel=False, active=mid)
            self.st["components"].pop("model", None)
            have = self.st["models"].get(mid) or {}
            if os.path.isdir(have.get("path") or ""):
                self.st["components"]["model"] = dict(have, id=mid)
            self.speech()
            return
        python = str(stt / "bin" / "python")
        have = self.st["models"].get(mid) or {}
        old = self.st["active"]
        version = None
        if not os.path.isdir(have.get("path") or ""):
            self.st["models"].pop(mid, None)
            self.st["bad"].pop("model", None)       # пользователь выбрал сам: пробуем, даже если недавно не вышло
            self.st["active"] = mid
            version = self.install_model(mid, False)
            self.st["active"] = old
            if not version:
                if "model" in self.st["errors"]:
                    self.st["errors"]["model"]["id"] = mid
                    self.st["bad"].pop("model", None)
                return
        dest = self.fresh["model"] if version else Path(have["path"])
        self.tell("model", "check")
        try:
            stt_check(python, str(dest), mid)
        except UpdateError as e:
            self.drop("model")
            self.fail("model", e)
            self.st["errors"]["model"]["id"] = mid
            return
        self.st.update(noModel=False, active=mid)
        if version:
            self.activate("model", version)
        else:
            self.st["components"]["model"] = dict(have, id=mid, prev=None)

    def youtube(self, only_missing: bool):
        v = self.prepare("youtube", youtube_latest,
                         lambda dest, new, tell: (tell("install"), make_venv(dest, [
                             f"yt-dlp[default,deno]=={new['version'].split('+')[0]}"])), only_missing)
        cur = self.current("youtube")
        if not v:
            if cur and self.st["components"]["youtube"].get("unchecked") and not only_missing:
                try:                    # при установке YouTube не отвечал: проверяем ту же версию ещё раз
                    youtube_check(cur)
                    self.st["components"]["youtube"].pop("unchecked")
                except UpdateError as e:
                    self.fail("youtube", e)
            return
        self.tell("youtube", "check")
        try:
            youtube_check(self.fresh["youtube"])
        except UpdateError as e:
            if cur is None:             # первой установке сравнивать не с чем: ставим, а проверка повторится завтра
                self.activate("youtube", v)
                self.st["components"]["youtube"]["unchecked"] = True
                self.fail("youtube", e)
                return
            self.drop("youtube")
            if e.code == "check":
                try:                    # прежняя тоже не работает — дело в YouTube или сети, а не в новой версии
                    youtube_check(cur)
                    self.fail("youtube", e, v)
                except UpdateError:
                    self.fail("youtube", e)
            return
        self.activate("youtube", v)

    def clean(self):
        """Оставить рабочую и прежнюю версии."""
        keep = {p for c in self.st["components"].values() for p in (c.get("path"), c.get("prev")) if p}
        keep |= {m.get("path") for m in self.st["models"].values()}
        for d in (root() / "versions").glob("*"):
            if str(d) not in keep:
                shutil.rmtree(d, ignore_errors=True)
        (root() / "atvvoice").unlink(missing_ok=True)       # ссылка прежнего демона микрофона

    def run(self, only_missing: bool = False) -> bool:
        """only_missing — не трогать то, что уже стоит (install; ночью при выключенном автообновлении YouTube)."""
        for step in (self.speech, self.youtube):
            try:
                step(only_missing)
            except Exception as e:  # noqa: BLE001 — сбой одного компонента не мешает остальным
                log.exception("обновление")
                name = "stt" if step.__name__ == "speech" else step.__name__
                self.st["errors"][name] = {"code": "install", "detail": str(e)[:400], "ts": int(time.time())}
        self.clean()
        if not only_missing:
            self.st["checked"] = int(time.time())
        self.save()
        return not any(n in self.st["errors"] for n in ("stt", "youtube")) and bool(self.current("model") or self.st.get("noModel"))


def media_busy() -> bool:
    """Идёт просмотр (mpv) или резервное копирование: обновление по расписанию подождёт."""
    try:
        if subprocess.run(["pgrep", "-x", "mpv"], capture_output=True, timeout=5).returncode == 0:
            return True
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        from slimhub import backup
        return bool(backup.hint().get("busy"))
    except Exception:  # noqa: BLE001 — резервные копии не установлены
        return False


def locked_run(only_missing: bool, timer: bool = False, model: str | None = None, with_model: bool | None = None) -> int:
    root().mkdir(parents=True, exist_ok=True)
    if timer:
        only_missing = (config.load_settings() or {}).get("youtubeUpdate") is False
        end = time.monotonic() + WAIT_BUSY_S
        while media_busy():
            if time.monotonic() > end:
                print("сервер занят — попробую завтра")
                return 0
            time.sleep(300)
    with open(root() / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("обновление уже идёт")
            return 0
        try:
            os.nice(10)
            if model:
                progress = Progress()
                progress.model = model
                progress("model", "download", 0)
                u = Updater(progress)
                u.switch(model)
                u.clean()
                u.save()
                ok = u.st["active"] == model and "model" not in u.st["errors"]
            else:
                u = Updater()
                if with_model is not None:
                    u.use_default(with_model)
                ok = u.run(only_missing)
        finally:
            (root() / "run.json").unlink(missing_ok=True)
    return 0 if ok else 1


def remove_model(mid: str) -> bool:
    """Удалить скачанную модель (не выбранную). False — нельзя или идёт установка."""
    root().mkdir(parents=True, exist_ok=True)
    with open(root() / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        st = state()
        if mid == st["active"] or mid not in st["models"]:
            return False
        p = Path(st["models"].pop(mid).get("path") or "")
        if p.parent == root() / "versions":
            shutil.rmtree(p, ignore_errors=True)
        _write(root() / "state.json", st)
    return True


def start_background(install: bool = False, model: str | None = None) -> None:
    """Запуск из лаунчера: отдельным процессом, перезапуск лаунчера его не прерывает."""
    from slimhub import actions
    args = ["model", model] if model else ["install" if install else "update"]
    actions.spawn([sys.executable, "-P", "-m", "slimhub.voice.update", *args])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-voice", description="Компоненты голосового поиска Slimhub")
    p.add_argument("action", choices=["install", "update", "model", "status", "check"])
    p.add_argument("name", nargs="?", choices=list(MODELS), help="модель для action=model")
    p.add_argument("--timer", action="store_true", help="запуск по расписанию")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--no-model", dest="with_model", action="store_false", default=None, help="не ставить модель распознавания")
    g.add_argument("--default-model", dest="with_model", action="store_true", help="поставить модель по умолчанию")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)
    if a.action == "status":
        print(json.dumps(summary(), ensure_ascii=False, indent=2))
        return 0
    if a.action == "check":
        t = tools()
        if not t["python"] or not t["model"]:
            print("распознавание не установлено: slimhub-voice install", file=sys.stderr)
            return 1
        try:
            for name, text in stt_check(t["python"], t["model"], state()["active"]).items():
                print(f"{name}: {text}")
        except UpdateError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if a.action == "model":
        if not a.name:
            p.error("укажите модель: " + ", ".join(MODELS))
        return locked_run(False, model=a.name)
    return locked_run(a.action == "install", a.timer, with_model=a.with_model)


if __name__ == "__main__":
    raise SystemExit(main())
