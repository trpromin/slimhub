"""Страница для телефона: ТВ показывает QR-код, человек вводит данные на телефоне, они приходят на ТВ.

Одна страница на все случаи: вход в Immich, ключи приложения облака, адрес и пароль облака, ключ восстановления.
Страница открывается по локальной сети по HTTP, пока на ТВ открыт экран с QR-кодом. Данные шифруются на самой
странице: одноразовый ключ есть только в QR-коде, в части адреса после «#», которую браузер по сети не передаёт.
WebCrypto по HTTP недоступен, поэтому шифр собран из HMAC-SHA-256 (поток в режиме счётчика, затем проверка
подлинности) — в Python он есть в стандартной библиотеке, на странице — в нескольких строках JavaScript.
Это защищает от прослушивания сети, но не от того, кто может подменить саму страницу.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from slimhub import i18n

log = logging.getLogger(__name__)

PORT = 8420
PORTS = 5                # 8420…8424: одновременно могут быть открыты экран «Фотографий» и окно лаунчера
TTL = 15 * 60            # ссылка живёт столько, дальше нужен новый QR
TRIES = 8                # неудачных отправок на одну ссылку
MAX_BODY = 64 * 1024


class PageError(Exception):
    """Данные не подошли: текст показывается на телефоне, можно исправить и отправить снова."""


def local_ip() -> str:
    """Адрес ТВ в локальной сети (по маршруту наружу; пакеты при этом не отправляются)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def lan_url(url: str) -> str:
    """Адрес службы этого сервера, пригодный для телефона: localhost → адрес в локальной сети."""
    u = urlparse(url)
    if (u.hostname or "") in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        return u._replace(netloc=local_ip() + (f":{u.port}" if u.port else "")).geturl()
    return url


# ---------- шифр ----------
def _keys(key: bytes) -> tuple[bytes, bytes]:
    return hmac.new(key, b"enc", hashlib.sha256).digest(), hmac.new(key, b"mac", hashlib.sha256).digest()


def _stream(k: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 32):
        pad = hmac.new(k, nonce + (i // 32).to_bytes(4, "big"), hashlib.sha256).digest()
        out += bytes(a ^ b for a, b in zip(data[i:i + 32], pad))
    return bytes(out)


def seal(key: bytes, data: bytes, nonce: bytes | None = None) -> bytes:
    """То же, что делает страница; в программе нужно только тестам."""
    ke, km = _keys(key)
    nonce = nonce or secrets.token_bytes(16)
    body = nonce + _stream(ke, nonce, data)
    return body + hmac.new(km, body, hashlib.sha256).digest()


def unseal(key: bytes, blob: bytes) -> bytes:
    ke, km = _keys(key)
    if len(blob) < 48 or not hmac.compare_digest(hmac.new(km, blob[:-32], hashlib.sha256).digest(), blob[-32:]):
        raise ValueError("bad seal")
    return _stream(ke, blob[:16], blob[16:-32])


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# Скрипт страницы: SHA-256, HMAC и тот же шифр. Только ES2017, без внешних файлов.
SCRIPT = r"""
(function(){
var K=[],H0=[];(function(){function f(x){return(x-Math.floor(x))*4294967296|0}for(var n=2,c=0;c<64;n++){var p=true;for(var i=2;i*i<=n;i++)if(n%i===0){p=false;break}
if(p){if(c<8)H0.push(f(Math.pow(n,1/2)));K.push(f(Math.pow(n,1/3)));c++}}})();
function sha(m){var l=m.length,n=((l+8>>6)+1)*64,b=new Uint8Array(n);b.set(m);b[l]=128;var v=new DataView(b.buffer);v.setUint32(n-8,Math.floor(l/536870912));v.setUint32(n-4,l<<3>>>0);
var h=H0.slice(),w=new Int32Array(64);for(var o=0;o<n;o+=64){for(var i=0;i<64;i++){if(i<16)w[i]=v.getInt32(o+i*4);else{var x=w[i-15],y=w[i-2];
w[i]=(w[i-16]+((x>>>7|x<<25)^(x>>>18|x<<14)^x>>>3)|0)+(w[i-7]+((y>>>17|y<<15)^(y>>>19|y<<13)^y>>>10)|0)|0}}
var a=h[0],B=h[1],c=h[2],d=h[3],e=h[4],F=h[5],g=h[6],H=h[7];for(i=0;i<64;i++){var t=(H+((e>>>6|e<<26)^(e>>>11|e<<21)^(e>>>25|e<<7))|0)+((e&F^~e&g)+(K[i]+w[i]|0)|0)|0,
u=((a>>>2|a<<30)^(a>>>13|a<<19)^(a>>>22|a<<10))+(a&B^a&c^B&c)|0;H=g;g=F;F=e;e=d+t|0;d=c;c=B;B=a;a=t+u|0}
h=[h[0]+a|0,h[1]+B|0,h[2]+c|0,h[3]+d|0,h[4]+e|0,h[5]+F|0,h[6]+g|0,h[7]+H|0]}
var r=new Uint8Array(32),q=new DataView(r.buffer);h.forEach(function(x,i){q.setInt32(i*4,x)});return r}
function cat(a,b){var r=new Uint8Array(a.length+b.length);r.set(a);r.set(b,a.length);return r}
function mac(k,m){if(k.length>64)k=sha(k);var i=new Uint8Array(64).fill(54),o=new Uint8Array(64).fill(92);for(var n=0;n<k.length;n++){i[n]^=k[n];o[n]^=k[n]}return sha(cat(o,sha(cat(i,m))))}
var T=new TextEncoder();
function b64(a){var s='';a.forEach(function(x){s+=String.fromCharCode(x)});return btoa(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')}
function un(s){s=atob(s.replace(/-/g,'+').replace(/_/g,'/'));var r=new Uint8Array(s.length);for(var i=0;i<s.length;i++)r[i]=s.charCodeAt(i);return r}
function seal(key,data){var ke=mac(key,T.encode('enc')),km=mac(key,T.encode('mac')),n=crypto.getRandomValues(new Uint8Array(16)),r=new Uint8Array(data.length);
for(var i=0;i<data.length;i+=32){var c=new Uint8Array(4);new DataView(c.buffer).setUint32(0,i/32);var p=mac(ke,cat(n,c));for(var j=0;j<32&&i+j<data.length;j++)r[i+j]=data[i+j]^p[j]}
var b=cat(n,r);return cat(b,mac(km,b))}
function open(key,b){var ke=mac(key,T.encode('enc')),km=mac(key,T.encode('mac')),body=b.subarray(0,b.length-32),t=mac(km,body),bad=b.length<48?1:0;
for(var i=0;i<32;i++)bad|=t[i]^b[b.length-32+i];if(bad)throw new Error('seal');var n=body.subarray(0,16),d=body.subarray(16),r=new Uint8Array(d.length);
for(i=0;i<d.length;i+=32){var c=new Uint8Array(4);new DataView(c.buffer).setUint32(0,i/32);var p=mac(ke,cat(n,c));for(var j=0;j<32&&i+j<d.length;j++)r[i+j]=d[i+j]^p[j]}
return new TextDecoder().decode(r)}
window.slimSeal=function(k,s){return b64(seal(un(k),T.encode(s)))};
window.slimOpen=function(k,s){return open(un(k),un(s))};
var f=document.querySelector('form'),m=document.getElementById('m');if(!f)return;var key=location.hash.slice(1),btn=f.querySelector('button'),L=f.dataset;
function say(t,c){m.textContent=t;m.className='m '+c;m.hidden=!t;if(t)m.scrollIntoView({block:'center'})}
var R=document.getElementById('r');
// Финальный экран вместо формы: значок по центру, заголовок, пояснение; retry — кнопка «Повторить».
function show(on){document.querySelectorAll('main>:not(#r):not(#m):not(noscript)').forEach(function(x){x.hidden=!on})}
function result(ok,title,text,retry){show(false);say('','');R.hidden=false;R.querySelector('.i-ok').toggleAttribute('hidden',!ok);
R.querySelector('.i-bad').toggleAttribute('hidden',ok);R.querySelector('h2').textContent=title;R.querySelector('p').textContent=text;R.querySelector('button').hidden=!retry}
R.querySelector('button').addEventListener('click',function(){R.hidden=true;show(true);btn.click()});
if(!key)result(false,L.nokeyTitle,L.nokey)
// Следующий шаг на этой же странице: код входа и кнопка на страницу провайдера. Без HTTPS буфер обмена
// доступен только через execCommand.
function el(tag,cls,text){var x=document.createElement(tag);x.className=cls;x.textContent=text;return x}
function copy(s){var a=el('textarea','',s);a.readOnly=true;document.body.appendChild(a);a.select();a.setSelectionRange(0,s.length);
try{document.execCommand('copy')}catch(e){}a.remove()}
function next(n){if(!/^https:\/\//.test(n.url)&&n.url.indexOf('http://'+location.hostname+':')!==0)return;document.querySelector('h1').textContent=n.title;
var a=el('a','go',n.open);a.href=n.url;a.target='_blank';a.rel='noreferrer noopener';if(n.code)a.addEventListener('click',function(){copy(n.code)});
m.after.apply(m,[el('p','n',n.hint)].concat(n.code?[el('p','code',n.code)]:[],[a]))}
f.addEventListener('submit',function(e){e.preventDefault();var d={};f.querySelectorAll('input,textarea').forEach(function(x){d[x.name]=x.type==='checkbox'?(x.checked?'1':''):x.value});
var s=JSON.stringify(d);while(T.encode(s).length%256)s+=' ';
btn.disabled=true;say(L.wait,'');fetch(location.pathname+location.search,{method:'POST',headers:{'Content-Type':'text/plain'},body:window.slimSeal(key,s)})
.then(function(r){return r.json()}).then(function(r){btn.disabled=false;
if(r.title){f.remove();return result(r.ok,r.title,r.msg)}
say(r.msg,r.ok?'ok':'err');
// Режим «клавиатура» (keep): страница остаётся, текстовые поля очищаются для следующего ввода
if(r.ok&&!r.done){f.querySelectorAll('input:not([type=checkbox]),textarea').forEach(function(x){x.value=''});var t=f.querySelector('input:not([type=checkbox]),textarea');if(t)t.focus()}
if(r.done){f.remove();document.querySelectorAll('.s,.st,.n').forEach(function(x){x.remove()});
if(r.next)next(JSON.parse(window.slimOpen(key,r.next)))}})
.catch(function(){btn.disabled=false;result(false,L.netTitle,L.net,true)})});
// Режим «клавиатура»: итог приходит с ТВ (например, «вход выполнен») — страница спрашивает о нём каждые 1,5 с
if(L.keep){var poll=setInterval(function(){fetch(location.pathname+location.search+'&poll=1').then(function(r){return r.json()})
.then(function(r){if(!r.final)return;clearInterval(poll);f.remove();result(r.ok,r.title,r.msg)}).catch(function(){})},1500)}
})();
"""

STYLE = ("body{margin:0;background:#0B0F14;color:#E6EDF3;font:16px/1.45 system-ui,sans-serif;display:flex;justify-content:center;"
         "padding:32px 20px}main{width:100%;max-width:420px}h1{font-size:24px;line-height:1.2;margin:0 0 6px}.s{color:#8B98A7;margin:0 0 22px}"
         "form{display:flex;flex-direction:column;gap:16px}label{display:flex;flex-direction:column;gap:6px;color:#C9D4DF;font-size:14px}"
         "input,textarea{font:inherit;font-size:16px;padding:13px 14px;border-radius:12px;border:1px solid #2A3644;background:#06080C;color:#E6EDF3;"
         "width:100%;box-sizing:border-box}textarea{min-height:150px;font-family:ui-monospace,monospace;font-size:13px}small{color:#8B98A7}"
         "button{font:inherit;font-weight:600;padding:14px;border:0;border-radius:12px;background:#317F6F;color:#fff}button:disabled{opacity:.5}"
         ".m{margin:0 0 16px;padding:12px 14px;border-radius:12px;background:#111821;color:#C9D4DF;overflow-wrap:anywhere}.err{color:#FCA5A5}.ok{color:#86EFAC}"
         ".n{color:#8B98A7;font-size:13px;margin-top:18px}.st{margin:0 0 22px;padding:16px 16px 16px 34px;border-radius:12px;background:#111821;color:#C9D4DF;"
         "font-size:14px}.st li{margin:0 0 8px}.st a{color:#7FD1BF;overflow-wrap:anywhere}"
         ".code{font:700 34px/1.2 ui-monospace,monospace;letter-spacing:.12em;text-align:center;margin:18px 0;user-select:all;overflow-wrap:anywhere}"
         ".go{display:block;text-align:center;font-weight:600;padding:14px;border-radius:12px;background:#317F6F;color:#fff;text-decoration:none}"
         "[hidden]{display:none!important}.r{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;min-height:70vh;text-align:center}"
         ".r svg{width:128px;height:128px}.r h2{font-size:26px;line-height:1.25;margin:10px 0 0}.r p{margin:0;color:#C9D4DF;overflow-wrap:anywhere}"
         ".r button{align-self:stretch;margin-top:14px}"
         "label.cb{flex-direction:row;align-items:center;gap:12px;font-size:16px;color:#E6EDF3}"
         "label.cb input{width:22px;height:22px;margin:0;accent-color:#317F6F}")


def _icon(cls: str, fill: str, stroke: str, path: str) -> str:
    return (f'<svg class="{cls}" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="12" fill="{fill}"/>'
            f'<path d="{path}" fill="none" stroke="{stroke}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>')


ICON_OK = _icon("i-ok", "#12302A", "#4FC3AB", "M5 12.5l4.5 4.5L19 7.5")
ICON_BAD = _icon("i-bad", "#35181B", "#F87171", "M7 7l10 10M17 7L7 17")


class PhonePage:
    """Одноразовая страница.

    fields: [{name, label, secret, hint, type, multiline, value, optional}]; on_submit(значения) → None или PageError.
    on_submit может вернуть следующий шаг {title, hint, code, url, open, done}: страница покажет код и кнопку. code может быть
    пустым, url — https или другая страница этого же сервера (вторая PhonePage).
    Шаг уходит на телефон зашифрованным тем же одноразовым ключом.
    steps: пункты инструкции — строки, (текст, ссылка) или (текст, ссылка, подпись ссылки).
    keep: режим «клавиатура» — после отправки страница не закрывается, можно отправлять снова (вход в YouTube,
    slimhub/voice/ytbrowser.py); ответ on_submit (строка) показывается на телефоне. Поле type=checkbox — флажок.
    finish(ok, title, msg) — итог для такой страницы: телефон сам узнаёт его опросом и показывает финальный экран.
    """

    def __init__(self, title: str, sub: str, fields: list[dict], on_submit, submit: str, done: str, note: str = "",
                 steps: list | None = None, port: int | None = None, lang: str | None = None, ttl: int = TTL,
                 keep: bool = False):
        self.title, self.sub, self.fields, self.on_submit = title, sub, fields, on_submit
        self.submit, self.done_text, self.note, self.steps = submit, done, note, steps or []
        self.port, self.lang = port, lang
        self.token, self.key = secrets.token_urlsafe(9), secrets.token_bytes(16)
        self.expires = time.monotonic() + ttl
        self.tries, self.done = 0, False
        self.keep = keep
        self.final: dict | None = None      # итог режима keep: {ok, title, msg}
        self.bound = 0
        self.httpd: ThreadingHTTPServer | None = None
        self._lock = threading.Lock()

    def tr(self, key: str) -> str:
        return i18n.tr(self.lang or i18n.get_language(), "phone." + key)

    def finish(self, ok: bool, title: str, msg: str = "") -> None:
        """Итог для страницы-клавиатуры (keep): телефон покажет его вместо формы. Новые отправки не принимаются."""
        self.final = {"ok": bool(ok), "title": title, "msg": msg}

    def alive(self) -> bool:
        return not self.done and time.monotonic() < self.expires and self.tries < TRIES

    def wait(self) -> bool:
        """Ждёт отправки или конца срока. True — данные приняты."""
        while self.alive():
            time.sleep(1)
        return self.done

    @property
    def address(self) -> str:
        """Адрес без ключа — для подписи на экране."""
        return f"{local_ip()}:{self.bound}"

    @property
    def url(self) -> str:
        return f"http://{self.address}/pair?t={self.token}#{b64(self.key)}"

    # ---------- сервер ----------
    def start(self) -> str:
        owner = self

        class H(BaseHTTPRequestHandler):
            timeout = 30

            def log_message(self, *a):          # без записи адресов и тел запросов в журнал
                pass

            def _send(self, code: int, body: str, ctype: str = "text/html"):
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(data)

            def _why_not(self) -> str:
                u = urlparse(self.path)
                if u.path != "/pair" or not hmac.compare_digest(parse_qs(u.query).get("t", [""])[0].encode(), owner.token.encode()):
                    return "bad_link"
                return "" if owner.alive() else "expired"

            def do_GET(self):
                why = self._why_not()
                if why != "bad_link" and "poll=1" in urlparse(self.path).query.split("&"):
                    if owner.final is not None and why != "bad_link":
                        return self._send(200, json.dumps({"final": True, **owner.final}, ensure_ascii=False), "application/json")
                    if why:
                        return self._send(200, json.dumps({"final": True, "ok": False, "title": owner.tr(why + "_title"),
                                                           "msg": owner.tr(why)}, ensure_ascii=False), "application/json")
                    return self._send(200, '{"final": false}', "application/json")
                if why:
                    return self._send(404 if why == "bad_link" else 410, owner.page(error=why))
                self._send(200, owner.page())

            def do_POST(self):
                why = self._why_not()
                if why:
                    return self._final(404 if why == "bad_link" else 410, why)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if not 0 < n <= MAX_BODY:
                        raise ValueError("size")
                    data = json.loads(unseal(owner.key, unb64(self.rfile.read(n).decode("ascii"))))
                    values = {f["name"]: str(data.get(f["name"]) or "") for f in owner.fields}
                    values = {f["name"]: values[f["name"]] if f.get("secret") else values[f["name"]].strip() for f in owner.fields}
                except (ValueError, OSError, AttributeError):
                    owner.tries += 1
                    return self._final(400, "bad_key")
                if any(not values[f["name"]] for f in owner.fields if not f.get("optional")):
                    return self._answer(200, owner.tr("empty"))
                with owner._lock:                # вторая отправка ждёт ответа на первую
                    if owner.final is not None:
                        return self._answer(200, owner.final["msg"], ok=owner.final["ok"], title=owner.final["title"])
                    if not owner.alive():
                        return self._final(410, "expired")
                    try:
                        step = owner.on_submit(values)
                    except PageError as e:
                        owner.tries += 1
                        return self._answer(200, str(e))
                    if owner.keep:
                        return self._answer(200, step if isinstance(step, str) else owner.done_text, ok=True, done=False)
                    owner.done = True
                if not step:
                    return self._answer(200, owner.done_text, ok=True, title=owner.tr("ok"))
                sealed = b64(seal(owner.key, json.dumps(step, ensure_ascii=False).encode()))
                self._answer(200, step["done"], ok=True, next=sealed)

            def _final(self, code: int, why: str):
                """Исправить на этой странице нечего: телефон показывает финальный экран."""
                self._answer(code, owner.tr(why), title=owner.tr(why + "_title"))

            def _answer(self, code: int, msg: str, ok: bool = False, done: bool | None = None, **extra):
                self._send(code, json.dumps({"ok": ok, "done": ok if done is None else done, "msg": msg, **extra},
                                            ensure_ascii=False), "application/json")

        ports = [self.port] if self.port is not None else range(PORT, PORT + PORTS)
        err: OSError | None = None
        for port in ports:
            try:
                self.httpd = ThreadingHTTPServer(("0.0.0.0", port), H)
                break
            except OSError as e:
                err = e
        if not self.httpd:
            raise err or OSError("no port")
        self.httpd.daemon_threads = True
        self.bound = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="phone-page").start()
        return self.url

    def stop(self):
        h, self.httpd = self.httpd, None
        if h:
            def close():
                h.shutdown()
                h.server_close()
            threading.Thread(target=close, daemon=True).start()

    # ---------- страница ----------
    def page(self, error: str = "") -> str:
        """Форма или, если задана ошибка ссылки (ключ phone.*), сразу финальный экран."""
        e = html.escape

        def result(title: str = "", text: str = "", hidden: bool = False) -> str:
            attrs = ' id="r" hidden' if hidden else ""
            return (f'<section class="r" role="status"{attrs}>{ICON_OK if hidden else ""}{ICON_BAD}'
                    f'<h2>{e(title)}</h2><p>{e(text)}</p>' + (f'<button type="button">{e(self.tr("retry"))}</button>' if hidden else "") + "</section>")

        if error:
            body = result(self.tr(error + "_title"), self.tr(error))
        else:
            body = f'<h1>{e(self.title)}</h1><p class="s">{e(self.sub)}</p><p class="m" id="m" role="status" hidden></p>'
            if self.steps:
                items = "".join(f"<li>{e(s)}</li>" if isinstance(s, str) else
                                f'<li>{e(s[0])} <a href="{e(s[1])}" target="_blank" rel="noreferrer">{e(s[2] if len(s) > 2 else s[1].split("//", 1)[-1])}</a></li>'
                                for s in self.steps)
                body += f'<ol class="st">{items}</ol>'
            data = {"wait": "wait", "net": "net", "net-title": "net_title", "nokey": "bad_key", "nokey-title": "bad_key_title"}
            body += ("<form " + " ".join(f'data-{k}="{e(self.tr(v))}"' for k, v in data.items()) + (' data-keep="1"' if self.keep else "") + ">"
                     + "".join(self._field(f) for f in self.fields) + f"<button>{e(self.submit)}</button></form>"
                     f'<p class="n">{e(self.note)} {e(self.tr("sealed"))}</p>' + result(hidden=True)
                     + "<noscript><style>main>:not(noscript){display:none!important}</style>"
                     + result(self.tr("noscript_title"), self.tr("noscript")) + "</noscript>")
        return (f'<!doctype html><html lang="{e(self.lang or i18n.get_language())}"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Slimhub</title>'
                f"<style>{STYLE}</style></head><body><main>{body}</main>" + ("" if error else f"<script>{SCRIPT}</script>") + "</body></html>")

    @staticmethod
    def _field(f: dict) -> str:
        e = html.escape
        req = "" if f.get("optional") else " required"
        hint = f"<small>{e(f['hint'])}</small>" if f.get("hint") else ""
        attrs = f'name="{e(f["name"])}" autocapitalize="none" autocorrect="off" spellcheck="false"{req}'
        if f.get("type") == "checkbox":
            on = " checked" if f.get("value") else ""
            return f'<label class="cb"><input type="checkbox" name="{e(f["name"])}"{on}><span>{e(f["label"])}</span></label>'
        if f.get("multiline"):
            return f'<label>{e(f["label"])}<textarea {attrs}></textarea>{hint}</label>'
        kind = "password" if f.get("secret") else f.get("type") or "text"
        auto = f.get("autocomplete") or "off"
        return (f'<label>{e(f["label"])}<input {attrs} type="{kind}" autocomplete="{e(auto)}" value="{e(f.get("value") or "")}" '
                f'placeholder="{e(f.get("placeholder") or "")}">{hint}</label>')
