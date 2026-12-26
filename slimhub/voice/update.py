"""Компоненты голосового поиска: установка, ежедневное обновление, проверка и откат.

    slimhub-voice install          поставить недостающее (вызывает install.sh)
    slimhub-voice update           проверить новые версии и обновить
    slimhub-voice update --timer   то же по расписанию: ночью, не во время просмотра и копирования
    slimhub-voice status           что установлено
    slimhub-voice check            проверить распознавание на тестовых записях

Всегда берётся последняя версия от разработчика. Новая ставится рядом со старой, проходит проверку и только потом
становится рабочей; не прошла — остаётся прежняя, а в «Требует внимания» появляется сообщение. Всё лежит в домашней папке
пользователя экрана (права root не нужны):

  ~/.local/share/slimhub/voice/
    state.json              рабочие версии, прежние (для отката), ошибки
    run.json                ход идущей установки
    versions/<компонент>-<версия>/
    atvvoice                ссылка на рабочий демон микрофона (служба slimhub-voice-remote)

Компоненты: stt — sherpa-onnx (PyPI); model — Parakeet TDT v3 int8 (сборка k2-fsa); youtube — yt-dlp и Deno (PyPI);
remote — демон микрофона пульта ATVVoice (GitHub).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from slimhub import config

from . import SAMPLES, root

log = logging.getLogger("slimhub.voice.update")

NAMES = ("model", "stt", "youtube", "remote")
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
             "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2")
MODEL_KEEP = re.compile(r"\.(onnx|weights|data|config|vocab)$|^tokens\.txt$|^README\.md$")
ATV_API = "https://api.github.com/repos/b0o/ATVVoice/releases/latest"
NEED_FREE = {"model": 2.5e9, "stt": 0.6e9, "youtube": 0.6e9, "remote": 0.1e9}
RETRY_BAD_S = 7 * 86400         # не прошедшую проверку версию повторно не скачиваем неделю
WAIT_BUSY_S = 3 * 3600
UA = {"User-Agent": "slimhub-voice"}
REMOTE_UNIT = "slimhub-voice-remote.service"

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
    for k in ("components", "errors", "bad"):
        if not isinstance(d.get(k), dict):
            d[k] = {}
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
    """Рабочие пути: python и model — распознавание, ytdlp — YouTube, remote — демон микрофона."""
    st = state()
    stt, model, yt, rem = (path(n, st) for n in ("stt", "model", "youtube", "remote"))
    return {"python": str(stt / "bin" / "python") if stt else None, "model": str(model) if model else None,
            "ytdlp": str(yt / "bin" / "yt-dlp") if yt else None, "remote": str(rem) if rem else None}


def summary() -> dict:
    """Для интерфейса: {ready, running, components: {имя: {version, updated}}, errors: {имя: код}, checked}."""
    st = state()
    comp = {n: {"version": c.get("version"), "updated": c.get("ts")} for n, c in st["components"].items() if _ok(n, c)}
    return {"ready": "stt" in comp and "model" in comp, "youtube": "youtube" in comp, "components": comp,
            "errors": {n: e.get("code") for n, e in st["errors"].items()}, "checked": st.get("checked"),
            "running": running()}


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

    def __call__(self, name: str, step: str, pct: int | None = None):
        now = time.monotonic()
        if pct is not None and pct < 100 and now - self.at < 0.7:
            return
        self.at = now
        _write(root() / "run.json", {"name": name, "step": step, "pct": pct, "pid": os.getpid()})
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


def model_latest() -> dict:
    with _open(MODEL_URL) as r:             # тело не читаем: нужны только заголовки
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
    return {"version": f"v3-{day or 'x'}-{fp}", "tag": fp}


def model_install(dest: Path, new: dict, tell) -> None:
    part = root() / "download-model.tar.bz2"
    download(MODEL_URL, part, new["tag"], lambda p: tell("download", p))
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


def stt_check(python: str, model: str) -> dict:
    """Распознать тестовые записи на трёх языках. Возвращает {файл: текст}; не совпало — UpdateError(check)."""
    from . import engine, intent
    w = engine.Worker(python, model)
    out = {}
    try:
        for name, (lang, want) in CHECKS.items():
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


def remote_latest() -> dict:
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if not arch or not shutil.which("dpkg-deb"):
        raise UpdateError("unsupported", platform.machine())
    d = _json(ATV_API)
    a = next((x for x in d.get("assets") or [] if str(x.get("name")).endswith(f"_{arch}.deb")), None)
    if not a:
        raise UpdateError("unsupported", "no deb")
    v = re.sub(r"[^0-9A-Za-z.+-]", "", str(d.get("tag_name") or ""))[:40]
    return {"version": v or "x", "url": a["browser_download_url"], "digest": a.get("digest") or ""}


def remote_install(dest: Path, new: dict, tell) -> None:
    if not new["url"].startswith("https://github.com/"):
        raise UpdateError("unpack", new["url"])
    tell("download", None)
    with _open(new["url"], timeout=60) as r:
        data = r.read()
    if new["digest"].startswith("sha256:") and hashlib.sha256(data).hexdigest() != new["digest"][7:]:
        raise UpdateError("unpack", "sha256")
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".deb") as f:
        f.write(data)
        f.flush()
        r = subprocess.run(["dpkg-deb", "-x", f.name, str(dest)], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise UpdateError("unpack", r.stderr[-300:])


def remote_check(dest: Path) -> None:
    exe = dest / "usr" / "bin" / "atvvoice"
    try:
        r = subprocess.run([str(exe), "--help"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise UpdateError("check", str(e)) from None
    if r.returncode or "--frame-timeout" not in r.stdout:
        raise UpdateError("check", (r.stderr or r.stdout)[-300:])


def remote_activate(dest: Path) -> None:
    link, tmp = root() / "atvvoice", root() / "atvvoice.new"
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(dest / "usr" / "bin" / "atvvoice")
    os.replace(tmp, link)
    if shutil.which("systemctl") and os.environ.get("XDG_RUNTIME_DIR"):
        subprocess.run(["systemctl", "--user", "restart", REMOTE_UNIT], capture_output=True, timeout=30)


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

    def prepare(self, name: str, latest, install, only_missing: bool) -> str | None:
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
            if shutil.disk_usage(root()).free < NEED_FREE[name]:
                raise UpdateError("space", f"нужно {NEED_FREE[name] / 1e9:.1f} ГБ")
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
        self.st["errors"].pop(name, None)
        self.st["bad"].pop(name, None)
        self.save()
        print(f"  {name}: {version}", flush=True)

    def drop(self, name: str):
        d = self.fresh.pop(name, None)
        if d:
            shutil.rmtree(d, ignore_errors=True)

    def speech(self, only_missing: bool):
        """Модель и sherpa-onnx проверяются вместе: новая модель может не работать со старой библиотекой и наоборот."""
        got = {"model": self.prepare("model", model_latest, model_install, only_missing)}
        got["stt"] = self.prepare(
            "stt", lambda: {"version": pypi("sherpa-onnx")},
            lambda dest, new, tell: (tell("install"), make_venv(dest, [f"sherpa-onnx=={new['version']}", "numpy"])),
            only_missing)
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
                stt_check(str(pair["stt"] / "bin" / "python"), str(pair["model"]))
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

    def remote(self, only_missing: bool):
        v = self.prepare("remote", remote_latest, remote_install, only_missing)
        if not v:
            return
        dest = self.fresh["remote"]
        try:
            remote_check(dest)
        except UpdateError as e:
            self.drop("remote")
            self.fail("remote", e, v)
            return
        self.activate("remote", v)
        remote_activate(dest)

    def clean(self):
        """Оставить рабочую и прежнюю версии."""
        keep = {p for c in self.st["components"].values() for p in (c.get("path"), c.get("prev")) if p}
        for d in (root() / "versions").glob("*"):
            if str(d) not in keep:
                shutil.rmtree(d, ignore_errors=True)

    def run(self, only_missing: bool = False) -> bool:
        for step in (self.speech, self.youtube, self.remote):
            try:
                step(only_missing)
            except Exception as e:  # noqa: BLE001 — сбой одного компонента не мешает остальным
                log.exception("обновление")
                self.st["errors"][step.__name__] = {"code": "install", "detail": str(e)[:400], "ts": int(time.time())}
        self.clean()
        if not only_missing:
            self.st["checked"] = int(time.time())
        self.save()
        return not self.st["errors"]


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


def locked_run(only_missing: bool, timer: bool = False) -> int:
    root().mkdir(parents=True, exist_ok=True)
    if timer:
        if (config.load_settings() or {}).get("voiceUpdate") is False:
            print("автоматическое обновление выключено")
            return 0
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
            ok = Updater().run(only_missing)
        finally:
            (root() / "run.json").unlink(missing_ok=True)
    return 0 if ok else 1


def start_background(install: bool = False) -> None:
    """Запуск из лаунчера: отдельным процессом, перезапуск лаунчера его не прерывает."""
    from slimhub import actions
    actions.spawn([sys.executable, "-P", "-m", "slimhub.voice.update", "install" if install else "update"])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-voice", description="Компоненты голосового поиска Slimhub")
    p.add_argument("action", choices=["install", "update", "status", "check"])
    p.add_argument("--timer", action="store_true", help="запуск по расписанию")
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
            for name, text in stt_check(t["python"], t["model"]).items():
                print(f"{name}: {text}")
        except UpdateError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    return locked_run(a.action == "install", a.timer)


if __name__ == "__main__":
    raise SystemExit(main())
