"""Клиент Immich для «Фотографий»: вход по почте и паролю, альбомы, список снимков, миниатюры и оригиналы.

Проверено по описанию API Immich 3.4 (/api/spec.json) и на сервере 3.4.3: POST /auth/login, GET /albums,
POST /search/metadata, GET /assets/{id}/thumbnail и /original. Токен сеанса передаётся заголовком Bearer.
В Immich 3.x GET /albums/{id} снимки больше не отдаёт: снимки альбома (и чужого, расшаренного) берутся
поиском с albumIds — он возвращает полные записи с EXIF.
Только стандартная библиотека (urllib), без зависимостей.
"""
from __future__ import annotations

import json
import logging
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

log = logging.getLogger(__name__)

PAGE = 1000               # снимков за один запрос поиска
MAX_ASSETS = 30000        # больше в память ТВ не берём


class ImmichError(Exception):
    """code: network | auth | login | not_found | server | bad_url"""

    def __init__(self, code: str, message: str = "", status: int | None = None):
        super().__init__(message or code)
        self.code, self.status = code, status


def normalize_server(url: str) -> str:
    """«192.168.1.20:2283» → «http://192.168.1.20:2283»; без завершающего «/» и без «/api»."""
    url = (url or "").strip()
    if not url:
        raise ImmichError("bad_url", "empty")
    if "://" not in url:
        url = "http://" + url
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ImmichError("bad_url", url)
    url = url.rstrip("/")
    return url[:-4] if url.endswith("/api") else url


class Client:
    def __init__(self, server: str, token: str | None = None, timeout: float = 20.0):
        self.server = normalize_server(server)
        self.token = token
        self.timeout = timeout

    # ---------- HTTP ----------
    def raw(self, method: str, path: str, params: dict | None = None, body=None, timeout: float | None = None):
        """(status, bytes, content_type). Ошибки сети и HTTP → ImmichError."""
        q = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        url = self.server + "/api" + path + ("?" + urlencode(q) if q else "")
        headers = {"Accept": "application/json"}
        data = None
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = Request(url, data=data, method=method, headers=headers)
        try:
            with urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, r.read(), r.headers.get("Content-Type") or ""
        except HTTPError as e:
            status = e.code
            try:
                e.read()
                e.close()
            except OSError:
                pass
            if status in (401, 403):
                raise ImmichError("auth", f"HTTP {status}", status) from None
            if status in (404, 405):
                raise ImmichError("not_found", f"HTTP {status}", status) from None
            raise ImmichError("server", f"HTTP {status}", status) from None
        except (URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            raise ImmichError("network", str(getattr(e, "reason", e))) from None

    def call(self, method: str, path: str, params: dict | None = None, body=None, timeout: float | None = None):
        status, data, _ctype = self.raw(method, path, params, body, timeout)
        if not data or status == 204:
            return None
        try:
            return json.loads(data)
        except ValueError:
            raise ImmichError("server", "bad json") from None

    # ---------- вход ----------
    def ping(self) -> dict:
        """Версия сервера: без токена, годится для поиска Immich."""
        v = self.call("GET", "/server/version", timeout=4)
        if not isinstance(v, dict) or "major" not in v:
            raise ImmichError("not_found", "not immich")
        return v

    def login(self, email: str, password: str) -> dict:
        try:
            r = self.call("POST", "/auth/login", body={"email": email, "password": password})
        except ImmichError as e:
            if e.code == "auth":
                raise ImmichError("login", "wrong credentials", e.status) from None
            raise
        if not isinstance(r, dict) or not r.get("accessToken"):
            raise ImmichError("server", "no token")
        self.token = r["accessToken"]
        return {"token": r["accessToken"], "userName": r.get("name") or r.get("userEmail") or "",
                "userEmail": r.get("userEmail") or ""}

    def logout(self) -> None:
        try:
            self.call("POST", "/auth/logout")
        except ImmichError:
            pass            # токен всё равно забываем на ТВ

    def me(self) -> dict:
        return self.call("GET", "/users/me") or {}

    # ---------- снимки ----------
    @staticmethod
    def compact(a: dict) -> dict:
        """Короткая запись снимка для интерфейса: id, дата (местная), размеры, имя файла, размер в байтах."""
        exif = a.get("exifInfo") or {}
        return {"id": a["id"], "t": a.get("localDateTime") or a.get("fileCreatedAt") or "",
                "w": a.get("width") or exif.get("exifImageWidth") or 0, "h": a.get("height") or exif.get("exifImageHeight") or 0,
                "n": a.get("originalFileName") or "", "s": exif.get("fileSizeInByte") or 0}

    def photos(self, limit: int = MAX_ASSETS, album_id: str | None = None, person_ids: list[str] | None = None,
               year: int | None = None) -> list[dict]:
        """Снимки пользователя или одного альбома (не видео, не корзина, не архив), новые первыми.
        person_ids — только снимки с этими людьми (распознавание лиц Immich), year — снятые в этот год."""
        out: list[dict] = []
        page = 1
        while page and len(out) < limit:
            body = {"type": "IMAGE", "order": "desc", "withExif": True, "size": PAGE, "page": page}
            if album_id:
                body["albumIds"] = [album_id]
            if person_ids:
                body["personIds"] = list(person_ids)
            if year:
                body["takenAfter"] = f"{int(year)}-01-01T00:00:00.000Z"
                body["takenBefore"] = f"{int(year) + 1}-01-01T00:00:00.000Z"
            r = self.call("POST", "/search/metadata", body=body, timeout=60)
            block = (r or {}).get("assets") or {}
            out += [self.compact(a) for a in block.get("items") or [] if a.get("id")]
            nxt = block.get("nextPage")
            page = int(nxt) if nxt not in (None, "") else 0
        return out

    def albums(self) -> list[dict]:
        """Свои альбомы и расшаренные с пользователем, без пустых; свежие первыми."""
        seen: dict[str, dict] = {}
        for params in (None, {"shared": "true"}):
            try:
                res = self.call("GET", "/albums", params) or []
            except ImmichError as e:
                if e.code == "auth" or params is None:
                    raise
                continue
            for a in res:
                if a.get("id") and (a.get("assetCount") or 0) > 0:
                    seen[a["id"]] = {"id": a["id"], "n": a.get("albumName") or "", "c": a.get("assetCount") or 0,
                                     "cover": a.get("albumThumbnailAssetId") or "", "from": a.get("startDate") or "",
                                     "to": a.get("endDate") or "", "shared": bool(a.get("shared"))}
        return sorted(seen.values(), key=lambda a: a["to"], reverse=True)

    def people(self) -> list[dict]:
        """Люди с именами (распознавание лиц Immich), без скрытых: [{id, name}]."""
        out, page = [], 1
        while page and page <= 20:
            r = self.call("GET", "/people", {"withHidden": "false", "size": 500, "page": page}) or {}
            out += [{"id": x["id"], "name": str(x.get("name") or "").strip()} for x in r.get("people") or []
                    if x.get("id") and str(x.get("name") or "").strip() and not x.get("isHidden")]
            page = page + 1 if r.get("hasNextPage") else 0
        return out

    def album(self, album_id: str) -> list[dict]:
        return self.photos(album_id=album_id)

    def comment(self, album_id: str, asset_id: str, text: str) -> str:
        """Комментарий к снимку в альбоме (Immich хранит их как «активность» альбома; вне альбома комментариев нет)."""
        r = self.call("POST", "/activities", body={"albumId": album_id, "assetId": asset_id, "type": "comment", "comment": text})
        return (r or {}).get("id") or ""

    def delete_activity(self, activity_id: str) -> None:
        self.call("DELETE", f"/activities/{activity_id}")

    # ---------- файлы ----------
    def thumbnail(self, asset_id: str, size: str = "thumbnail") -> tuple[bytes, str]:
        """size: thumbnail (малая) | preview (для просмотра на экране)."""
        status, data, ctype = self.raw("GET", f"/assets/{asset_id}/thumbnail", {"size": size}, timeout=40)
        return data, ctype

    def original(self, asset_id: str) -> tuple[bytes, str]:
        status, data, ctype = self.raw("GET", f"/assets/{asset_id}/original", timeout=120)
        return data, ctype
