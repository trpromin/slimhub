"""Список источников «Фильмотеки»: хранение, переключение, добавление, проверка. Без GTK.

cinema.json (права 600, в нём токены):
    {"version": 2, "active": "<id>", "startup": "last" | "<id>",
     "sources": [{"id", "type", "name", "nameAuto", …поля и учётные данные типа…}]}

Прежний формат (одна учётная запись Jellyfin: server, token, deviceId…) переносится при первом чтении:
становится источником «Jellyfin» с тем же токеном, входить заново не нужно.
Если источников нет, создаётся пустой источник Jellyfin — поведение как раньше: поиск сервера и вход.
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path

from .providers import SEARCH_MAX, Context, Provider, ProviderError, Registry, clean_choice, text
from .service import write_private
from slimhub.voice.intent import numbers_to_digits, rank as intent_rank
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

SEARCH_ALL_S = 12.0       # с на источник при поиске во всех источниках

log = logging.getLogger(__name__)

FAVORITES_MAX = 500
FAVORITE_KEYS = ("id", "type", "name", "originalName", "sort", "year", "genres", "minutes", "age", "rating", "overview",
                 "tagline", "poster", "backdrop", "added", "children")

STARTUP_LAST = "last"
NAME_MAX = 60
FIELD_MAX = 500
QUERY_MAX = 200


def new_id() -> str:
    return "src-" + uuid.uuid4().hex[:10]


def migrate(data) -> dict:
    """Любой прежний cinema.json → формат версии 2."""
    if not isinstance(data, dict):
        data = {}
    if isinstance(data.get("sources"), list):
        data.setdefault("version", 2)
        data.setdefault("startup", STARTUP_LAST)
        data["sources"] = [s for s in data["sources"] if isinstance(s, dict) and s.get("id") and s.get("type")]
        return data
    out = {"version": 2, "startup": STARTUP_LAST, "sources": []}
    if any(data.get(k) for k in ("server", "token", "deviceId")):
        src = {k: v for k, v in data.items() if k in ("server", "token", "userId", "userName", "serverName", "deviceId")}
        src.update(id=new_id(), type="jellyfin", name=data.get("serverName") or "Jellyfin", nameAuto=True)
        out["sources"].append(src)
        out["active"] = src["id"]
    return out


class Sources:
    def __init__(self, path: Path, version: str = "0.1.0", lang: str = "ru", docker: str | None = None,
                 runtipi: dict | None = None, registry: Registry | None = None):
        self.path = Path(path)
        self.version, self.lang, self.docker, self.runtipi = version, lang, docker, runtipi
        self.registry = registry or Registry()
        self.lock = threading.RLock()
        self.on_event = lambda kind, data: None
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            raw = {}
        self.data = migrate(raw)
        changed = self.data != raw
        if not self.data["sources"]:
            self.data["sources"].append(self._blank("jellyfin", "Jellyfin", auto=True))
            changed = True
        ids = [s["id"] for s in self.data["sources"]]
        start = self.data.get("startup") or STARTUP_LAST
        if start != STARTUP_LAST and start in ids:
            self.data["active"] = start
        if self.data.get("active") not in ids:
            self.data["active"] = ids[0]
            changed = True
        self.instances: dict[str, Provider | None] = {}
        for conf in self.data["sources"]:
            self.instances[conf["id"]] = self._make(conf)
        if changed:
            self.save()

    # ---------- хранение ----------
    def save(self):
        with self.lock:
            write_private(self.path, self.data)

    def _blank(self, t: str, name: str, auto: bool = False) -> dict:
        return {"id": new_id(), "type": t, "name": name, "nameAuto": auto}

    def context(self) -> Context:
        return Context(version=self.version, lang=self.lang, save=self.save, docker=self.docker, runtipi=self.runtipi)

    def _make(self, conf: dict) -> Provider | None:
        cls = self.registry.get(conf.get("type"))
        if cls is None:
            log.warning("Источник %s: тип %s не установлен", conf.get("name"), conf.get("type"))
            return None
        try:
            p = cls(conf, self.context())
        except Exception as e:  # noqa: BLE001 — сломанный модуль не мешает остальным источникам
            log.exception("Источник %s не запустился: %s", conf.get("name"), e)
            return None
        sid = conf["id"]
        p.on_event = lambda kind, data, sid=sid: self.on_event(kind, dict(data or {}, source=sid))
        return p

    def conf(self, sid: str) -> dict | None:
        return next((s for s in self.data["sources"] if s["id"] == sid), None)

    # ---------- избранное ----------
    # Один список на все источники (cinema-favorites.json): удержание OK на фильме или сериале. Хранится карточка,
    # чтобы список открывался без обращения к источникам.
    def _favorites(self) -> list[dict]:
        try:
            d = json.loads(self.path.with_name("cinema-favorites.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items = d.get("items") if isinstance(d, dict) else None
        return [x for x in items or [] if isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("source"), str)]

    def cmd_favorites(self, a) -> dict:
        """→ {items}: новые первыми; из убранных источников не показываются."""
        with self.lock:
            names = {c["id"]: c.get("name") or "" for c in self.data["sources"]}
            return {"ok": True, "items": [dict(x, sourceName=names[x["source"]]) for x in self._favorites() if x["source"] in names]}

    def cmd_favorite(self, a) -> dict:
        """{item, source, on} — добавить в избранное или убрать; ответ как у favorites."""
        item = a.get("item")
        sid = a.get("source") if isinstance(a.get("source"), str) else self.active_id
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not self.conf(sid):
            return {"ok": False, "code": "bad_args"}
        with self.lock:
            rest = [x for x in self._favorites() if (x["source"], x["id"]) != (sid, item["id"])]
            if a.get("on"):
                rest.insert(0, dict({k: item[k] for k in FAVORITE_KEYS if item.get(k) is not None}, source=sid))
            write_private(self.path.with_name("cinema-favorites.json"), {"items": rest[:FAVORITES_MAX]})
        return self.cmd_favorites({})

    # ---------- доступ ----------
    @property
    def active_id(self) -> str:
        return self.data["active"]

    def get(self, sid: str | None = None) -> Provider:
        """Источник для команды: указанный или текущий. Тип не установлен — ProviderError(missing_module)."""
        sid = sid or self.active_id
        if sid not in self.instances:
            raise ProviderError("no_source", "unknown source")
        p = self.instances[sid]
        if p is None:
            raise ProviderError("missing_module", "provider type is not installed")
        return p

    def active(self) -> Provider | None:
        return self.instances.get(self.active_id)

    def public(self, conf: dict) -> dict:
        p = self.instances.get(conf["id"])
        cls = self.registry.get(conf.get("type"))
        out = {"id": conf["id"], "type": conf.get("type"), "name": conf.get("name") or "",
               "typeTitle": text(cls.TITLE, self.lang) if cls else conf.get("type"),
               "icon": cls.ICON if cls else "server", "login": cls.LOGIN if cls else "",
               "caps": cls.caps() if cls else {}, "missing": p is None, "active": conf["id"] == self.active_id,
               "fields": {f["key"]: conf.get(f["key"]) or "" for f in (cls.FIELDS if cls else [])}}
        if p is not None:
            out["address"] = p.address()
            out["account"] = p.account_public()
        else:
            out["address"], out["account"] = "", {"loggedIn": False}
        return out

    def summary(self) -> dict:
        return {"sources": [self.public(c) for c in self.data["sources"]], "active": self.active_id,
                "startup": self.data.get("startup") or STARTUP_LAST}

    def close(self):
        for p in self.instances.values():
            if p is not None:
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass

    # ---------- проверка полей ----------
    def _values(self, cls: type[Provider], a: dict) -> dict:
        fields = a.get("fields") if isinstance(a.get("fields"), dict) else {}
        out = {}
        for f in cls.FIELDS:
            v = fields.get(f["key"], f.get("default") or "")
            v = (v if isinstance(v, str) else str(v or "")).strip()[:FIELD_MAX]
            if f.get("required") and not v:
                raise ProviderError("field_required", f["key"])
            if v and f.get("kind") == "url":
                if "://" not in v:
                    v = "http://" + v
                if not v.startswith(("http://", "https://")):
                    raise ProviderError("bad_url", f["key"])
                v = v.rstrip("/")
            out[f["key"]] = v
        return out

    @staticmethod
    def _name(a: dict) -> str:
        n = a.get("name")
        return (n if isinstance(n, str) else "").strip()[:NAME_MAX]

    # ---------- команды ----------
    def cmd_sources(self, a) -> dict:
        return dict(self.summary(), ok=True)

    def cmd_sourceTypes(self, a) -> dict:
        return {"ok": True, "types": self.registry.manifests(self.lang), "errors": self.registry.errors}

    def cmd_sourceSwitch(self, a) -> dict:
        sid = a.get("id")
        with self.lock:
            if not isinstance(sid, str) or self.conf(sid) is None:
                return {"ok": False, "code": "no_source"}
            self.data["active"] = sid
            self.save()
        return dict(self.summary(), ok=True, source=self.public(self.conf(sid)))

    def cmd_sourceAdd(self, a) -> dict:
        cls = self.registry.get(a.get("type"))
        if cls is None:
            return {"ok": False, "code": "missing_module"}
        values = self._values(cls, a)
        name = self._name(a)
        auto = not name
        conf = dict(self._blank(cls.TYPE, name or text(cls.TITLE, self.lang), auto), **values)
        with self.lock:
            self.data["sources"].append(conf)
            p = self._make(conf)
            if p is None:
                self.data["sources"].remove(conf)
                return {"ok": False, "code": "internal"}
            self.instances[conf["id"]] = p
            if a.get("activate"):
                self.data["active"] = conf["id"]
            self.save()
        return dict(self.summary(), ok=True, source=self.public(conf))

    def cmd_sourceUpdate(self, a) -> dict:
        sid = a.get("id")
        conf = self.conf(sid) if isinstance(sid, str) else None
        if conf is None:
            return {"ok": False, "code": "no_source"}
        cls = self.registry.get(conf["type"])
        if cls is None:
            return {"ok": False, "code": "missing_module"}
        values = self._values(cls, a)
        name = self._name(a)
        with self.lock:
            changed = any((conf.get(k) or "") != v for k, v in values.items())
            if name:
                conf["name"], conf["nameAuto"] = name, False
            if changed:
                old = self.instances.get(sid)
                if old is not None:
                    old.close()
                conf.update(values)
                if cls.LOGIN:              # другой адрес — прежний вход недействителен
                    for k in ("token", "userId", "userName", "serverName"):
                        conf.pop(k, None)
                self.instances[sid] = self._make(conf)
            self.save()
        return dict(self.summary(), ok=True, source=self.public(conf))

    def cmd_sourceRemove(self, a) -> dict:
        sid = a.get("id")
        conf = self.conf(sid) if isinstance(sid, str) else None
        if conf is None:
            return {"ok": False, "code": "no_source"}
        with self.lock:
            if len(self.data["sources"]) <= 1:
                return {"ok": False, "code": "last_source"}
            p = self.instances.pop(sid, None)
            if p is not None:
                p.close()
            self.data["sources"].remove(conf)
            if self.data["active"] == sid:
                self.data["active"] = self.data["sources"][0]["id"]
            if self.data.get("startup") == sid:
                self.data["startup"] = STARTUP_LAST
            self.save()
        return dict(self.summary(), ok=True)

    def cmd_sourceStartup(self, a) -> dict:
        v = a.get("value")
        if v != STARTUP_LAST and (not isinstance(v, str) or self.conf(v) is None):
            return {"ok": False, "code": "bad_args"}
        with self.lock:
            self.data["startup"] = v
            self.save()
        return dict(self.summary(), ok=True)

    def cmd_sourceTest(self, a) -> dict:
        """Проверка подключения: сохранённого источника ({id}) или ещё не сохранённых полей ({type, fields}).
        Ответ: {ok: true, state: online|login|auth, detail} или {ok: false, code}."""
        sid = a.get("id")
        if isinstance(sid, str):
            if self.conf(sid) is None:
                return {"ok": False, "code": "no_source"}
            p = self.get(sid)
        else:
            cls = self.registry.get(a.get("type"))
            if cls is None:
                return {"ok": False, "code": "missing_module"}
            p = cls(dict(self._values(cls, a), id="test"), Context(version=self.version, lang=self.lang,
                                                                   docker=self.docker, runtipi=self.runtipi))
        try:
            res = p.test() or {}
        except ProviderError as e:
            return {"ok": False, "code": e.code, "error": str(e)[:200]}
        except Exception as e:  # noqa: BLE001 — ошибка модуля: показать, а не уронить Фильмотеку
            log.exception("Проверка источника")
            return {"ok": False, "code": "internal", "error": str(e)[:200]}
        return {"ok": True, "state": res.get("state") or "online", "detail": str(res.get("detail") or "")[:200]}

    # ---------- поиск и варианты потока (CAPS search, streamOptions) ----------
    # Команды каталога обычно идут источнику напрямую (app.py); эти две проходят здесь: ответы модуля
    # приводятся к виду, который ждёт интерфейс, а источник без нужной возможности получает понятный отказ.
    def _capable(self, a: dict, cap: str) -> Provider:
        p = self.get(a.get("source") if isinstance(a.get("source"), str) else None)
        if not p.caps().get(cap):
            raise ProviderError("not_supported")
        return p

    def cmd_search(self, a) -> dict:
        """{query, kind, parent, source} → {query, items}. Пустой запрос — пустой ответ без обращения к источнику."""
        p = self._capable(a, "search")
        q = " ".join(str(a.get("query") or "").split())[:QUERY_MAX]
        if not q:
            return {"ok": True, "query": q, "items": []}
        args = {"query": q}
        for k in ("kind", "parent"):
            if isinstance(a.get(k), str):
                args[k] = a[k]
        res = p.cmd_search(args) or {}
        items = [x for x in (res.get("items") or []) if isinstance(x, dict) and isinstance(x.get("id"), str)]
        # Числа словами («ноль ноль семь», «две тысячи двенадцатый») источник не найдёт: дополнительный поиск цифрами, без повторов
        digits = " ".join(numbers_to_digits(q).split())
        if digits.lower() != q.lower():
            try:
                more = p.cmd_search(dict(args, query=digits)) or {}
            except ProviderError:
                more = {}
            have = {x["id"] for x in items}
            items += [x for x in (more.get("items") or []) if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] not in have]
        return {"ok": True, "query": q, "items": items[:SEARCH_MAX]}

    def cmd_searchAll(self, a) -> dict:
        """{query, except} → {groups: [{source, name, items}]}: поиск во всех остальных источниках (голосовой поиск
        Фильмотеки, «Все медиатеки»). Источник с поиском (CAPS search) ищет у себя, остальные — по своим спискам
        (названия, как в голосовом поиске лаунчера). Недоступный или требующий входа источник пропускается."""
        q = " ".join(str(a.get("query") or "").split())[:QUERY_MAX]
        skip = a.get("except") if isinstance(a.get("except"), str) else self.active_id
        if not q:
            return {"ok": True, "groups": []}
        todo = [(c, self.instances.get(c["id"])) for c in self.data["sources"] if c["id"] != skip]
        todo = [(c, p) for c, p in todo if p is not None and c.get("type") != "youtube" and not p.needs_login()]

        def one(conf, p):
            try:
                if p.caps().get("search"):
                    items = self.cmd_search({"source": conf["id"], "query": q})["items"]
                else:
                    items = []
                    for v in (p.cmd_views({}) or {}).get("views") or []:
                        items += [x for x in (p.cmd_items({"kind": v["kind"], "parent": v["id"]}) or {}).get("items") or []
                                  if isinstance(x, dict) and isinstance(x.get("id"), str)]
                    items = intent_rank(q, items, limit=SEARCH_MAX)
            except ProviderError as e:
                log.info("поиск во всех источниках: %s — %s", conf.get("name"), e.code)
                return None
            except Exception:  # noqa: BLE001 — модуль источника упал: остальные источники важнее
                log.exception("поиск во всех источниках: %s", conf.get("name"))
                return None
            return {"source": conf["id"], "name": conf.get("name") or "", "items": items[:SEARCH_MAX]} if items else None

        groups = []
        if todo:
            with ThreadPoolExecutor(max_workers=min(4, len(todo))) as ex:
                futs = [ex.submit(one, c, p) for c, p in todo]
                for f in futs:
                    try:
                        g = f.result(timeout=SEARCH_ALL_S)
                    except FuturesTimeout:
                        g = None
                    if g:
                        groups.append(g)
        return {"ok": True, "groups": groups}

    def cmd_streamOptions(self, a) -> dict:
        """{id, choice, source} → {id, groups, message}: группы с вариантами, у каждой выбранный value."""
        if not isinstance(a.get("id"), str):
            return {"ok": False, "code": "bad_args"}
        p = self._capable(a, "streamOptions")
        res = p.cmd_streamOptions({"id": a["id"], "choice": clean_choice(a.get("choice")) or {}}) or {}
        groups = []
        for g in res.get("groups") or []:
            if not isinstance(g, dict) or not isinstance(g.get("id"), str):
                continue
            opts = [{"id": o["id"], "label": text(o.get("label"), self.lang) or o["id"],
                     "sub": text(o.get("sub"), self.lang)}
                    for o in g.get("options") or [] if isinstance(o, dict) and isinstance(o.get("id"), str)]
            if not opts:
                continue
            value = g.get("value") if any(o["id"] == g.get("value") for o in opts) else opts[0]["id"]
            groups.append({"id": g["id"], "label": text(g.get("label"), self.lang) or g["id"], "value": value,
                           "options": opts})
        return {"ok": True, "id": a["id"], "groups": groups[:8], "message": text(res.get("message"), self.lang)[:300]}

    def play(self, player, a: dict) -> dict:
        """Команда play: {id, fromStart, option, source}. option (выбор «Воспроизведение») передаётся только
        источнику с CAPS streamOptions — модули без этой возможности объявляют play без option."""
        item_id = a.get("id")
        if not isinstance(item_id, str):
            return {"ok": False, "code": "bad_args"}
        p = self.get(a.get("source") if isinstance(a.get("source"), str) else None)
        option = clean_choice(a.get("option"))
        if option and p.caps().get("streamOptions"):
            return p.play(player, item_id, bool(a.get("fromStart")), option=option)
        return p.play(player, item_id, bool(a.get("fromStart")))
