import base64
import html
import json
import math 
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SOURCES = [
    {
        "name": "Theakres",
        "title": "🇰🇵 Северная корея #1",
        "url": "https://raw.githubusercontent.com/splatedk-web/vless-splate-configs-country/refs/heads/main/subscriptions/ru_youtube.txt",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 10,
    },
    {
        "name": "Vsem",
        "title": "🇰🇵 Северная корея #2",
        "url": "https://raw.githubusercontent.com/splatedk-web/vless-splate-configs-country/refs/heads/main/subscriptions/ai.txt",
        "reject_russian_flag": False,
        "allow_hysteria": True,
        "fill_unverified": False,
        "limit": 5,
    },
    {
        "name": "Frankenstein",
        "title": "🇨🇳 Китай #1",
        "url": "https://raw.githubusercontent.com/splatedk-web/vless-splate-configs-country/refs/heads/main/subscriptions/only_vless.txt",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 10,
        "excluded_countries": {"LV", "RU"},
        "country_caps": {"SE": 1},
    },
    {
        "name": "goose",
        "title": "🇨🇳 Китай #2",
        "url": "https://raw.githubusercontent.com/splatedk-web/vless-splate-configs-country/refs/heads/main/subscriptions/vless.txt",
        "reject_russian_flag": False,
        # Проверяем по порядку подписки и выбираем первые 5 стабильных.
        "prefer_order": True,
        "fill_unverified": False,
        "limit": 5,
    },
    {
        "name": "Sesedi",
        "title": "🇮🇷 Иран #1",
        "url": "https://raw.githubusercontent.com/splatedk-web/vless-splate-configs-country/refs/heads/main/subscriptions/whitelist.txt",
        "reject_russian_flag": False,
        "fill_unverified": True,
        "limit": 10,
    },
    {
        "name": "Rick i Morty",
        "title": "🇮🇷 Иран #2",
        "url": "https://clck.ru/3VbV3Z#Vsem",
        "reject_russian_flag": False,
        "fill_unverified": True,
        "limit": 10,
    },
    {
        "name": "Martusran",
        "title": "🇬🇧 Остров Эпштейна #1",
        "url": "https://free.vpn-from-kirill.workers.dev/",
        "reject_russian_flag": False,
        "fill_unverified": True,
        "limit": 7,
    },
    {
        "name": "Martusran",
        "title": "🇬🇧 Остров Эпштейна #2",
        "url": "https://sub.vlessfo.ru/vlessforu/working_configs.txt",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 7,
    },
    {
        "name": "Martusran",
        "title": "🇧🇳 The Backrooms #1",
        # В сообщении URL этого источника обрезан; оставлен прежний полный адрес.
        "url": "https://havenvpn.vercel.app/api/sub?type=auto&uid=7550216948&k=init&sig=a7ae6dfcf8f42b45",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 7,
    },
    {
        "name": "Martusran",
        "title": "🇧🇳 The Backrooms #2",
        "url": "https://havenvpn.vercel.app/api/sub?type=manual&uid=7550216948&k=init&sig=a7ae6dfcf8f42b45",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 7,
    },
    {
        "name": "Martusran",
        "title": "🇷🇺 Мурино #1",
        "url": "https://happy-decoder.cc/p/https://tgmansion.site/sub/7069714f9f219383",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 7,
    },
    {
        "name": "tashna",
        "title": "🇷🇺 Мурино #2",
        "url": "https://happy-decoder.cc/p/https://tgmansion.site/sub/7069714f9f219383/wl",
        "reject_russian_flag": False,
        "fill_unverified": False,
        "limit": 7,
    },
]

OUTPUT_FILE = Path("cat.txt")
SING_BOX = os.environ.get("SING_BOX", "sing-box")

# True  = в JSON идут все стабильные конфиги, без лимита.
# False = лимит источника ("limit"), берутся самые стабильные.
UNLIMITED = False
# В режиме UNLIMITED: добавлять ли конфиги, которые sing-box проверить не может (xhttp и т.п.)
INCLUDE_UNTESTABLE = False

PER_SOURCE_LIMIT = 10          # если у источника нет своего "limit"
# сколько кандидатов тестировать на источник (None = все)
MAX_CANDIDATES_TO_TEST_PER_SOURCE = None
SOURCE_TIME_BUDGET = 1500                 # сек на один источник (защита от долгого job)
WORKERS = 8                    # параллельных проверок
SOCKS_STARTUP_TIMEOUT = 8
PROBE_TIMEOUT = 10
MIN_SUCCESSES = 1              # первичная проверка: хотя бы один ответ через прокси
MIN_TOTAL_TO_WRITE = 1         # минимум профилей, чтобы перезаписать cat.txt

# --- Проверка стабильности ------------------------------------------------
# Конфиг не просто «ответил раз», а несколько раундов подряд с паузами,
# и по HTTP, и по HTTPS (HTTPS ловит конфиги, где туннель живой, но TLS через него рвётся).
STABILITY_ROUNDS = 6           # раундов проверки
STABILITY_PAUSE = 1.5          # пауза между раундами, сек
MIN_STABILITY = 0.75           # доля успешных запросов, ниже которой конфиг отбрасывается
STABILITY_URLS = [
    "http://cp.cloudflare.com/generate_204",
    "https://www.gstatic.com/generate_204",
]

# --- JSON-режим для Happ -------------------------------------------------
# cat.txt = ЧИСТЫЙ JSON (без #-заголовков, иначе Happ пишет "no server link").
# Название подписки отдаётся HTTP-заголовком через worker.js.
BALANCER_PROBE_URL = "https://www.gstatic.com/generate_204"
BALANCER_PROBE_INTERVAL = "1m"
PROFILE_TITLE = "Кошка жена ВПН 🐈"   # запасное название, если у источника нет "title"

# Откуда считаем «близко»: где живёт аудитория подписки (по умолчанию Москва).
# Пинг с раннера GitHub (США) для пользователей не показателен, поэтому
# при равной стабильности конфиги ранжируются по расстоянию до этой точки.
REFERENCE_LOCATION = (
    float(os.environ.get("REF_LAT", "55.75")),
    float(os.environ.get("REF_LON", "37.62")),
)
GEO_BUCKET_MS = 25   # конфиги в пределах 25 мс считаем равными, дальше решает замер

URI_RE = re.compile(r"""(?i)(?:vless|hysteria2|hy2)://[^\s<>"'`]+""")
# построчный разбор: строка целиком, включая кавычки внутри (JSON в параметре extra)
LINE_URI_RE = re.compile(r"(?im)^\s*((?:vless|hysteria2|hy2)://\S+)\s*$")

# слова в названии конфига, по которым определяем страну (дополнительно к флагу-эмодзи)
COUNTRY_WORDS = {
    "LV": ["latvia", "latvija", "латви"],
    "RU": ["russia", "russian federation", "росси"],
    "SE": ["sweden", "sverige", "швеци"],
}

USER_AGENTS = [
    "sing-box/1.14.4",
    "v2rayN/7.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
]

PROBE_URLS = [
    "https://www.gstatic.com/generate_204",
    "https://cp.cloudflare.com/generate_204",
    "https://www.google.com/generate_204",
    "https://ya.ru",          # на случай серверов «белых списков»
]


def ok_status(code):
    """Любой нормальный HTTP-ответ через прокси = туннель работает."""
    code = str(code).strip()
    return code.isdigit() and 200 <= int(code) < 500

_port_lock = threading.Lock()
_used_ports = set()


# ---------------------------------------------------------------- fetching

def decode_base64_text(value):
    compact = re.sub(r"\s+", "", value)

    if len(compact) < 20:
        return None

    if not re.fullmatch(r"[A-Za-z0-9_+/=-]+", compact):
        return None

    try:
        padded = compact + "=" * (-len(compact) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        decoded = raw.decode("utf-8-sig")
        probe = decoded.lstrip()
        looks_like_json = (
            probe.startswith("{") or probe.startswith("[")
        ) and any(marker in decoded for marker in ("outbounds", "proxies", '"protocol"', '"type"'))
        return decoded if ("://" in decoded or looks_like_json) else None
    except Exception:
        return None


def dedupe_list(items):
    cleaned = []
    seen = set()

    for item in items:
        if item and item not in seen:
            seen.add(item)
            cleaned.append(item)

    return cleaned


def extract_line_uris(text):
    """Ссылки по одной на строку: берём строку целиком (кавычки внутри допустимы)."""
    return dedupe_list(
        match.rstrip(",;") for match in LINE_URI_RE.findall(text)
    )


def extract_regex_uris(text):
    """Запасной вариант: ссылки внутри HTML/JSON, где кавычка = конец ссылки."""
    return dedupe_list(
        item.rstrip(",;)]}，。") for item in URI_RE.findall(text)
    )


def _quote_uri_value(value):
    return urllib.parse.quote(str(value), safe="")


def xray_outbound_to_uri(outbound):
    """Преобразует поддерживаемый VLESS/Hysteria2 outbound из Xray JSON в URI."""
    if not isinstance(outbound, dict):
        return None

    protocol = str(outbound.get("protocol", "")).lower()
    settings = outbound.get("settings") or {}
    stream = outbound.get("streamSettings") or {}
    network = str(stream.get("network") or "tcp").lower()
    security = str(stream.get("security") or "none").lower()
    params = {}

    if protocol == "vless":
        vnext = settings.get("vnext") or []
        if not vnext or not isinstance(vnext[0], dict):
            return None
        server_data = vnext[0]
        users = server_data.get("users") or []
        if not users or not isinstance(users[0], dict):
            return None
        server = server_data.get("address")
        port = server_data.get("port")
        user_id = users[0].get("id")
        if not server or not port or not user_id:
            return None

        params["encryption"] = users[0].get("encryption") or "none"
        if users[0].get("flow"):
            params["flow"] = users[0]["flow"]

        if network in {"raw", ""}:
            network = "tcp"
        params["type"] = network

        if network == "ws":
            ws = stream.get("wsSettings") or {}
            if ws.get("path"):
                params["path"] = ws["path"]
            headers = ws.get("headers") or {}
            if headers.get("Host"):
                params["host"] = headers["Host"]
        elif network == "httpupgrade":
            hu = stream.get("httpupgradeSettings") or {}
            if hu.get("path"):
                params["path"] = hu["path"]
            if hu.get("host"):
                params["host"] = hu["host"]
        elif network == "grpc":
            grpc = stream.get("grpcSettings") or {}
            if grpc.get("serviceName"):
                params["serviceName"] = grpc["serviceName"]
            if grpc.get("multiMode"):
                params["mode"] = "multi"
        elif network == "xhttp":
            xh = stream.get("xhttpSettings") or stream.get("splithttpSettings") or {}
            if xh.get("path"):
                params["path"] = xh["path"]
            if xh.get("host"):
                params["host"] = xh["host"]
            if xh.get("mode"):
                params["mode"] = xh["mode"]
            if xh.get("extra") is not None:
                params["extra"] = json.dumps(xh["extra"], separators=(",", ":"))
        elif network == "tcp":
            tcp = stream.get("tcpSettings") or {}
            header = tcp.get("header") or {}
            request = header.get("request") or {}
            if header.get("type") == "http":
                params["headerType"] = "http"
                paths = request.get("path") or []
                if paths:
                    params["path"] = paths[0]
                hosts = (request.get("headers") or {}).get("Host") or []
                if hosts:
                    params["host"] = ",".join(hosts)
        else:
            return None

        if security == "tls":
            tls = stream.get("tlsSettings") or {}
            params["security"] = "tls"
            if tls.get("serverName"):
                params["sni"] = tls["serverName"]
            if tls.get("allowInsecure"):
                params["allowInsecure"] = "1"
            if tls.get("fingerprint"):
                params["fp"] = tls["fingerprint"]
            if tls.get("alpn"):
                params["alpn"] = ",".join(tls["alpn"])
        elif security == "reality":
            reality = stream.get("realitySettings") or {}
            params["security"] = "reality"
            if reality.get("serverName"):
                params["sni"] = reality["serverName"]
            if reality.get("publicKey"):
                params["pbk"] = reality["publicKey"]
            if reality.get("shortId"):
                params["sid"] = reality["shortId"]
            if reality.get("spiderX"):
                params["spx"] = reality["spiderX"]
            if reality.get("fingerprint"):
                params["fp"] = reality["fingerprint"]
        elif security not in {"none", ""}:
            return None

        fragment = outbound.get("tag") or "JSON config"
        host_text = f"[{server}]" if ":" in str(server) and not str(server).startswith("[") else str(server)
        return "vless://{}@{}:{}?{}#{}".format(
            _quote_uri_value(user_id), host_text, int(port),
            urllib.parse.urlencode(params, doseq=True),
            _quote_uri_value(fragment),
        )

    if protocol in {"hysteria", "hysteria2"}:
        hysteria = stream.get("hysteriaSettings") or {}
        version = hysteria.get("version") or settings.get("version")
        if version not in (2, "2", None) and protocol == "hysteria":
            return None
        server = settings.get("address") or settings.get("server")
        port = settings.get("port") or settings.get("server_port")
        auth = hysteria.get("auth") or settings.get("auth")
        if not server or not port or not auth:
            return None
        tls = stream.get("tlsSettings") or {}
        params["sni"] = tls.get("serverName") or server
        if tls.get("allowInsecure"):
            params["insecure"] = "1"
        if tls.get("alpn"):
            params["alpn"] = ",".join(tls["alpn"])
        host_text = f"[{server}]" if ":" in str(server) and not str(server).startswith("[") else str(server)
        return "hy2://{}@{}:{}?{}#{}".format(
            _quote_uri_value(auth), host_text, int(port),
            urllib.parse.urlencode(params, doseq=True),
            _quote_uri_value(outbound.get("tag") or "JSON config"),
        )

    return None


def xray_outbound_to_uris(outbound):
    """Извлекает все комбинации серверов/пользователей из одного Xray outbound."""
    if not isinstance(outbound, dict):
        return []
    protocol = str(outbound.get("protocol", "")).lower()
    if protocol != "vless":
        uri = xray_outbound_to_uri(outbound)
        return [uri] if uri else []

    settings = outbound.get("settings") or {}
    vnext_items = settings.get("vnext") or []
    found = []
    for server_item in vnext_items:
        if not isinstance(server_item, dict):
            continue
        users = server_item.get("users") or []
        for user in users:
            if not isinstance(user, dict):
                continue
            clone = dict(outbound)
            clone_settings = dict(settings)
            server_copy = dict(server_item)
            server_copy["users"] = [user]
            clone_settings["vnext"] = [server_copy]
            clone["settings"] = clone_settings
            uri = xray_outbound_to_uri(clone)
            if uri:
                found.append(uri)
    return dedupe_list(found)


def clash_proxy_to_uri(proxy):
    """Поддержка распространённых VLESS/Hysteria2 записей из Clash/Mihomo JSON/YAML-подобного JSON."""
    if not isinstance(proxy, dict):
        return None
    kind = str(proxy.get("type", "")).lower()
    server = proxy.get("server")
    port = proxy.get("port")
    if not server or not port:
        return None
    params = {}

    if kind == "vless":
        user_id = proxy.get("uuid")
        if not user_id:
            return None
        params["encryption"] = proxy.get("encryption") or "none"
        if proxy.get("flow"):
            params["flow"] = proxy["flow"]
        network = str(proxy.get("network") or "tcp").lower()
        params["type"] = network
        if network == "ws":
            ws = proxy.get("ws-opts") or {}
            if ws.get("path"):
                params["path"] = ws["path"]
            headers = ws.get("headers") or {}
            if headers.get("Host"):
                params["host"] = headers["Host"]
        elif network == "grpc":
            grpc = proxy.get("grpc-opts") or {}
            if grpc.get("grpc-service-name"):
                params["serviceName"] = grpc["grpc-service-name"]
        elif network not in {"tcp", "raw", "xhttp", "httpupgrade"}:
            return None
        if network in {"xhttp", "httpupgrade"}:
            opts = proxy.get("xhttp-opts") or proxy.get("httpupgrade-opts") or {}
            if opts.get("path"):
                params["path"] = opts["path"]
            if opts.get("host"):
                params["host"] = opts["host"]
            if opts.get("mode"):
                params["mode"] = opts["mode"]
        if proxy.get("tls"):
            params["security"] = "tls"
            if proxy.get("servername"):
                params["sni"] = proxy["servername"]
            if proxy.get("client-fingerprint"):
                params["fp"] = proxy["client-fingerprint"]
            alpn = proxy.get("alpn")
            if alpn:
                params["alpn"] = ",".join(alpn) if isinstance(alpn, list) else str(alpn)
        reality = proxy.get("reality-opts") or {}
        if reality:
            params["security"] = "reality"
            if reality.get("public-key"):
                params["pbk"] = reality["public-key"]
            if reality.get("short-id"):
                params["sid"] = reality["short-id"]
            if proxy.get("servername"):
                params["sni"] = proxy["servername"]
            params["fp"] = proxy.get("client-fingerprint") or "chrome"
        host_text = f"[{server}]" if ":" in str(server) and not str(server).startswith("[") else str(server)
        return "vless://{}@{}:{}?{}#{}".format(
            _quote_uri_value(user_id), host_text, int(port),
            urllib.parse.urlencode(params, doseq=True),
            _quote_uri_value(proxy.get("name") or "Clash VLESS"),
        )

    if kind in {"hysteria2", "hy2"}:
        password = proxy.get("password")
        if not password:
            return None
        params["sni"] = proxy.get("sni") or proxy.get("servername") or server
        if proxy.get("skip-cert-verify"):
            params["insecure"] = "1"
        obfs = proxy.get("obfs")
        obfs_password = proxy.get("obfs-password")
        if obfs:
            params["obfs"] = obfs
            if obfs_password:
                params["obfs-password"] = obfs_password
        host_text = f"[{server}]" if ":" in str(server) and not str(server).startswith("[") else str(server)
        return "hy2://{}@{}:{}?{}#{}".format(
            _quote_uri_value(password), host_text, int(port),
            urllib.parse.urlencode(params, doseq=True),
            _quote_uri_value(proxy.get("name") or "Clash Hysteria2"),
        )
    return None

def singbox_outbound_to_uri(outbound):
    """Преобразует распространённые VLESS/Hysteria2 outbounds из sing-box JSON."""
    if not isinstance(outbound, dict):
        return None
    kind = str(outbound.get("type", "")).lower()
    server = outbound.get("server")
    port = outbound.get("server_port")
    if not server or not port:
        return None

    params = {}
    if kind == "vless":
        user_id = outbound.get("uuid")
        if not user_id:
            return None
        params["encryption"] = outbound.get("encryption") or "none"
        if outbound.get("flow"):
            params["flow"] = outbound["flow"]

        transport = outbound.get("transport") or {}
        network = str(transport.get("type") or "tcp").lower()
        params["type"] = network
        if network in {"ws", "httpupgrade"}:
            if transport.get("path"):
                params["path"] = transport["path"]
            headers = transport.get("headers") or {}
            if headers.get("Host"):
                params["host"] = headers["Host"]
        elif network == "grpc":
            if transport.get("service_name"):
                params["serviceName"] = transport["service_name"]
        elif network == "xhttp":
            if transport.get("path"):
                params["path"] = transport["path"]
            if transport.get("host"):
                params["host"] = transport["host"]
            if transport.get("mode"):
                params["mode"] = transport["mode"]
            if transport.get("extra") is not None:
                params["extra"] = json.dumps(transport["extra"], separators=(",", ":"))
        elif network != "tcp":
            return None

        tls = outbound.get("tls") or {}
        if tls.get("enabled"):
            reality = tls.get("reality") or {}
            if reality.get("enabled"):
                params["security"] = "reality"
                if reality.get("public_key"):
                    params["pbk"] = reality["public_key"]
                if reality.get("short_id"):
                    params["sid"] = reality["short_id"]
            else:
                params["security"] = "tls"
            if tls.get("server_name"):
                params["sni"] = tls["server_name"]
            if tls.get("insecure"):
                params["allowInsecure"] = "1"
            utls = tls.get("utls") or {}
            if utls.get("fingerprint"):
                params["fp"] = utls["fingerprint"]
            if tls.get("alpn"):
                params["alpn"] = ",".join(tls["alpn"])
        fragment = outbound.get("tag") or "sing-box JSON"
        host_text = f"[{server}]" if ":" in str(server) and not str(server).startswith("[") else str(server)
        return "vless://{}@{}:{}?{}#{}".format(
            _quote_uri_value(user_id), host_text, int(port),
            urllib.parse.urlencode(params, doseq=True), _quote_uri_value(fragment),
        )

    if kind == "hysteria2":
        password = outbound.get("password")
        if not password:
            return None
        tls = outbound.get("tls") or {}
        params["sni"] = tls.get("server_name") or server
        if tls.get("insecure"):
            params["insecure"] = "1"
        if tls.get("alpn"):
            params["alpn"] = ",".join(tls["alpn"])
        obfs = outbound.get("obfs") or {}
        if obfs.get("type"):
            params["obfs"] = obfs["type"]
            if obfs.get("password"):
                params["obfs-password"] = obfs["password"]
        host_text = f"[{server}]" if ":" in str(server) and not str(server).startswith("[") else str(server)
        return "hy2://{}@{}:{}?{}#{}".format(
            _quote_uri_value(password), host_text, int(port),
            urllib.parse.urlencode(params, doseq=True),
            _quote_uri_value(outbound.get("tag") or "sing-box JSON"),
        )
    return None


def extract_json_uris(text):
    """Извлекает узлы из Xray, sing-box и распространённого Clash/Mihomo JSON."""
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except (TypeError, ValueError):
        return []

    found = []
    visited = set()

    def add_outbound(outbound):
        if not isinstance(outbound, dict):
            return
        protocol = str(outbound.get("protocol", "")).lower()
        if protocol:
            found.extend(xray_outbound_to_uris(outbound))
            return
        kind = str(outbound.get("type", "")).lower()
        if kind:
            uri = singbox_outbound_to_uri(outbound)
            if not uri:
                uri = clash_proxy_to_uri(outbound)
            if uri:
                found.append(uri)

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        identity = id(node)
        if identity in visited:
            return
        visited.add(identity)

        # Xray/sing-box config: outbounds[]
        outbounds = node.get("outbounds")
        if isinstance(outbounds, list):
            for outbound in outbounds:
                add_outbound(outbound)
        # Clash/Mihomo config: proxies[]
        proxies = node.get("proxies")
        if isinstance(proxies, list):
            for proxy in proxies:
                uri = clash_proxy_to_uri(proxy)
                if uri:
                    found.append(uri)
        # Some providers return one outbound directly instead of outbounds[].
        if "protocol" in node or ("type" in node and "server" in node):
            add_outbound(node)

        for key in ("config", "profile", "data", "profiles", "result", "nodes"):
            child = node.get(key)
            if isinstance(child, (dict, list)):
                walk(child)

    walk(data)
    return dedupe_list(found)


def _clean_json_text(text):
    """Мягкая очистка JSON: BOM, комментарии и trailing commas."""
    value = text.lstrip("\ufeff").strip()
    value = re.sub(r"(?m)^\s*//.*$", "", value)
    value = re.sub(r"/\*.*?\*/", "", value, flags=re.S)
    value = re.sub(r",\s*([}\]])", r"\1", value)
    return value


def extract_uris(body):
    text = html.unescape(body).replace("\\/", "/").strip()

    # Полноценный JSON проверяем первым, затем его мягко очищенную версию.
    found = extract_json_uris(text)
    if not found:
        cleaned = _clean_json_text(text)
        if cleaned != text:
            found = extract_json_uris(cleaned)
    if found:
        return found

    found = extract_line_uris(text)
    if not found:
        found = extract_regex_uris(text)

    if not found:
        decoded = decode_base64_text(text)
        if decoded:
            decoded = html.unescape(decoded).replace("\\/", "/")
            found = extract_json_uris(decoded)
            if not found:
                found = extract_json_uris(_clean_json_text(decoded))
            if not found:
                found = extract_line_uris(decoded) or extract_regex_uris(decoded)

    if not found:
        fragments = re.findall(r"[A-Za-z0-9_+/=-]{80,}", text)
        for fragment in fragments:
            decoded = decode_base64_text(fragment)
            if decoded:
                decoded = html.unescape(decoded).replace("\\/", "/")
                extracted = extract_json_uris(decoded)
                if not extracted:
                    extracted = extract_json_uris(_clean_json_text(decoded))
                if not extracted:
                    extracted = extract_line_uris(decoded) or extract_regex_uris(decoded)
                found.extend(extracted)

    return dedupe_list(found)


def fetch_source(source):
    # конфиги вставлены прямо в скрипт: подписку не скачиваем
    inline = source.get("configs")

    if inline:
        uris = extract_uris(inline)
        print(f"{source['name']}: {len(uris)} inline configs (no subscription)")
        return uris

    errors = []
    source_url = str(source.get("url") or "").strip()
    if not source_url:
        raise RuntimeError(f"{source['name']}: empty subscription URL")
    if not re.match(r"^https?://", source_url, re.I):
        source_url = "https://" + source_url.lstrip("/")

    for user_agent in USER_AGENTS:
        request = urllib.request.Request(
            source_url,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/plain, */*",
                "Cache-Control": "no-cache",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                body = response.read(12 * 1024 * 1024).decode(
                    "utf-8-sig", errors="replace"
                )

            # Определяем JSON до общего извлечения: для JSON-подписок лимит
            # источника не применяется — проверяем все найденные outbounds.
            json_uris = extract_json_uris(body)
            if not json_uris:
                decoded_body = decode_base64_text(body)
                if decoded_body:
                    json_uris = extract_json_uris(decoded_body)

            if json_uris:
                source["_json_detected"] = True
                uris = json_uris
            else:
                uris = extract_uris(body)

            if uris:
                print(f"{source['name']}: extracted {len(uris)} configs (URI/Xray/sing-box JSON)")
                return uris

            errors.append(f"{user_agent}: no supported links in response")

        except Exception as exc:
            errors.append(f"{user_agent}: {exc}")

    raise RuntimeError(
        f"{source['name']}: couldn't extract VLESS/Hysteria2 links. "
        "The URL may be an HTML/QR page instead of a raw subscription. "
        + " | ".join(errors)
    )


# ------------------------------------------------------- uri -> sing-box

def query_dict(parsed):
    values = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    return {key: items[-1] for key, items in values.items() if items}


def truthy(value):
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def make_singbox_outbound(uri):
    parsed = urllib.parse.urlsplit(uri)
    scheme = parsed.scheme.lower()
    query = query_dict(parsed)

    try:
        server = parsed.hostname
        port = parsed.port
    except ValueError:
        return None

    if not server or not port:
        return None

    # ---------------- VLESS
    if scheme == "vless":
        user_id = urllib.parse.unquote(parsed.username or "")

        if not user_id:
            return None

        # новое vless-шифрование (mlkem и т.п.) sing-box не умеет
        encryption = query.get("encryption", "none").lower()
        if encryption not in {"none", ""}:
            return None

        outbound = {
            "type": "vless",
            "tag": "tested-proxy",
            "server": server,
            "server_port": port,
            "uuid": user_id,
        }

        flow = query.get("flow")
        if flow:
            outbound["flow"] = flow

        network = query.get("type", "tcp").lower()

        if network in {"ws", "httpupgrade"}:
            transport = {"type": network}

            path = query.get("path")
            host_header = query.get("host")

            if path:
                transport["path"] = urllib.parse.unquote(path)

            if host_header:
                transport["headers"] = {"Host": host_header}

            outbound["transport"] = transport

        elif network == "grpc":
            transport = {"type": "grpc"}

            service_name = query.get("serviceName") or query.get("service_name")
            if service_name:
                transport["service_name"] = service_name

            outbound["transport"] = transport

        elif network not in {"tcp", "raw", ""}:
            return None

        security = query.get("security", "none").lower()

        if security in {"tls", "reality"}:
            tls = {
                "enabled": True,
                "server_name": (
                    query.get("sni") or query.get("serverName") or server
                ),
            }

            if truthy(query.get("allowInsecure", "")) or truthy(
                query.get("insecure", "")
            ):
                tls["insecure"] = True

            alpn = query.get("alpn")
            if alpn:
                tls["alpn"] = [
                    v for v in urllib.parse.unquote(alpn).split(",") if v
                ]

            fingerprint = query.get("fp") or query.get("fingerprint")
            if fingerprint:
                tls["utls"] = {"enabled": True, "fingerprint": fingerprint}

            if security == "reality":
                public_key = query.get("pbk") or query.get("publicKey")

                if not public_key:
                    return None

                reality = {"enabled": True, "public_key": public_key}

                short_id = query.get("sid") or query.get("shortId")
                if short_id:
                    reality["short_id"] = short_id

                tls["reality"] = reality

                # reality без utls не работает — ставим по умолчанию
                if "utls" not in tls:
                    tls["utls"] = {"enabled": True, "fingerprint": "chrome"}

            outbound["tls"] = tls

        elif security not in {"none", ""}:
            return None

        return outbound

    # ---------------- Hysteria2
    if scheme in {"hy2", "hysteria2"}:
        username = urllib.parse.unquote(parsed.username or "")
        password_part = urllib.parse.unquote(parsed.password or "")

        auth = f"{username}:{password_part}" if password_part else username

        if not auth:
            return None

        tls = {
            "enabled": True,
            "server_name": query.get("sni") or server,
        }

        if truthy(query.get("insecure", "")):
            tls["insecure"] = True

        alpn = query.get("alpn")
        if alpn:
            tls["alpn"] = [v for v in alpn.split(",") if v]

        outbound = {
            "type": "hysteria2",
            "tag": "tested-proxy",
            "server": server,
            "server_port": port,
            "password": auth,
            "tls": tls,
        }

        obfs_type = query.get("obfs", "").lower()
        obfs_password = query.get("obfs-password") or query.get("obfs_password")

        if obfs_type:
            if obfs_type != "salamander" or not obfs_password:
                return None

            outbound["obfs"] = {"type": "salamander", "password": obfs_password}

        return outbound

    return None


# ------------------------------------------------------- uri -> xray json

def make_xray_hysteria_outbound(parsed, query, tag):
    """hy2:// -> outbound xray (protocol hysteria, version 2).
    Нужен свежий xray-core; в старых версиях Happ такой конфиг не заведётся."""
    try:
        server = parsed.hostname
        port = parsed.port
    except ValueError:
        return None

    username = urllib.parse.unquote(parsed.username or "")
    password_part = urllib.parse.unquote(parsed.password or "")
    auth = f"{username}:{password_part}" if password_part else username

    if not server or not port or not auth:
        return None

    tls = {"serverName": query.get("sni") or server}

    if truthy(query.get("insecure", "")) or truthy(query.get("allowInsecure", "")):
        tls["allowInsecure"] = True

    alpn = query.get("alpn")
    tls["alpn"] = [v for v in urllib.parse.unquote(alpn).split(",") if v] if alpn else ["h3"]

    stream = {
        "network": "hysteria",
        "security": "tls",
        "tlsSettings": tls,
        "hysteriaSettings": {"version": 2, "auth": auth},
    }

    obfs_type = query.get("obfs", "").lower()
    obfs_password = query.get("obfs-password") or query.get("obfs_password")

    if obfs_type:
        if obfs_type != "salamander" or not obfs_password:
            return None
        stream["finalmask"] = {
            "udp": [{"type": "salamander", "settings": {"password": obfs_password}}]
        }

    return {
        "tag": tag,
        "protocol": "hysteria",
        "settings": {"version": 2, "address": server, "port": port},
        "streamSettings": stream,
    }


def make_xray_outbound(uri, tag, allow_hysteria=False):
    """vless:// (и hy2://, если разрешено) -> outbound в формате xray."""
    parsed = urllib.parse.urlsplit(uri)
    scheme = parsed.scheme.lower()

    if scheme in {"hy2", "hysteria2"}:
        if not allow_hysteria:
            return None
        return make_xray_hysteria_outbound(parsed, query_dict(parsed), tag)

    if scheme != "vless":
        return None

    query = query_dict(parsed)

    try:
        server = parsed.hostname
        port = parsed.port
    except ValueError:
        return None

    user_id = urllib.parse.unquote(parsed.username or "")

    if not server or not port or not user_id:
        return None

    user = {
        "id": user_id,
        "encryption": query.get("encryption") or "none",
    }

    flow = query.get("flow")
    if flow:
        user["flow"] = flow

    network = (query.get("type") or "tcp").lower()
    if network in {"raw", ""}:
        network = "tcp"

    stream = {"network": network}

    path = urllib.parse.unquote(query.get("path", ""))
    host_header = query.get("host", "")

    if network == "ws":
        ws = {}
        if path:
            ws["path"] = path
        if host_header:
            ws["headers"] = {"Host": host_header}
        stream["wsSettings"] = ws

    elif network == "httpupgrade":
        hu = {}
        if path:
            hu["path"] = path
        if host_header:
            hu["host"] = host_header
        stream["httpupgradeSettings"] = hu

    elif network == "grpc":
        grpc = {}
        service_name = query.get("serviceName") or query.get("service_name")
        if service_name:
            grpc["serviceName"] = service_name
        if truthy(query.get("multiMode", "")) or query.get("mode") == "multi":
            grpc["multiMode"] = True
        stream["grpcSettings"] = grpc

    elif network in {"xhttp", "splithttp"}:
        stream["network"] = "xhttp"
        xh = {}
        if path:
            xh["path"] = path
        if host_header:
            xh["host"] = host_header
        if query.get("mode"):
            xh["mode"] = query["mode"]
        extra = query.get("extra")
        if extra:
            try:
                xh["extra"] = json.loads(urllib.parse.unquote(extra))
            except ValueError:
                pass
        stream["xhttpSettings"] = xh

    elif network == "tcp":
        if (query.get("headerType") or "").lower() == "http":
            request = {"path": [path or "/"]}
            if host_header:
                request["headers"] = {"Host": host_header.split(",")}
            stream["tcpSettings"] = {
                "header": {"type": "http", "request": request}
            }

    else:
        return None

    security = (query.get("security") or "none").lower()
    fingerprint = query.get("fp") or query.get("fingerprint")
    sni = query.get("sni") or query.get("serverName") or server

    if security == "tls":
        tls = {"serverName": sni}

        if truthy(query.get("allowInsecure", "")) or truthy(
            query.get("insecure", "")
        ):
            tls["allowInsecure"] = True

        alpn = query.get("alpn")
        if alpn:
            tls["alpn"] = [
                v for v in urllib.parse.unquote(alpn).split(",") if v
            ]

        if fingerprint:
            tls["fingerprint"] = fingerprint

        stream["security"] = "tls"
        stream["tlsSettings"] = tls

    elif security == "reality":
        public_key = query.get("pbk") or query.get("publicKey")

        if not public_key:
            return None

        reality = {
            "serverName": sni,
            "fingerprint": fingerprint or "chrome",
            "publicKey": public_key,
            "shortId": query.get("sid") or query.get("shortId") or "",
            "spiderX": urllib.parse.unquote(query.get("spx", "")),
        }

        stream["security"] = "reality"
        stream["realitySettings"] = reality

    elif security in {"none", ""}:
        stream["security"] = "none"

    else:
        return None

    return {
        "tag": tag,
        "protocol": "vless",
        "settings": {
            "vnext": [{"address": server, "port": port, "users": [user]}]
        },
        "streamSettings": stream,
    }


def build_happ_json(source_name, uris, allow_hysteria=False, title=None):
    """Один xray-JSON: все конфиги + автовыбор по пингу."""
    proxies = []

    for uri in uris:
        outbound = make_xray_outbound(
            uri, f"proxy-{len(proxies) + 1}", allow_hysteria
        )
        if outbound is not None:
            proxies.append(outbound)

    if not proxies:
        return None

    config = {
        "remarks": title or PROFILE_TITLE,
        "log": {"loglevel": "warning"},
        "dns": {"servers": ["1.1.1.1", "8.8.8.8"], "queryStrategy": "UseIP"},
        "inbounds": [
            {
                "tag": "socks",
                "port": 10808,
                "listen": "127.0.0.1",
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": True},
                "sniffing": {
                    "enabled": True,
                    "destOverride": ["http", "tls", "quic"],
                },
            },
            {
                "tag": "http",
                "port": 10809,
                "listen": "127.0.0.1",
                "protocol": "http",
                "sniffing": {
                    "enabled": True,
                    "destOverride": ["http", "tls", "quic"],
                },
            },
        ],
        "outbounds": proxies
        + [
            {"tag": "direct", "protocol": "freedom"},
            {"tag": "block", "protocol": "blackhole"},
        ],
        "observatory": {
            "subjectSelector": ["proxy-"],
            "probeUrl": BALANCER_PROBE_URL,
            "probeInterval": BALANCER_PROBE_INTERVAL,
            "enableConcurrency": True,
        },
        "routing": {
            "domainStrategy": "IPIfNonMatch",
            "balancers": [
                {
                    "tag": "auto",
                    "selector": ["proxy-"],
                    "strategy": {"type": "leastPing"},
                    "fallbackTag": "proxy-1",
                }
            ],
            "rules": [
                {
                    "type": "field",
                    "network": "tcp,udp",
                    "balancerTag": "auto",
                }
            ],
        },
    }

    return config


# ------------------------------------------------------------- probing

def free_local_port():
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        with _port_lock:
            if port not in _used_ports:
                _used_ports.add(port)
                return port


def wait_for_port(process, port):
    deadline = time.monotonic() + SOCKS_STARTUP_TIMEOUT

    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False

        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.1)

    return False


def build_config(outbound, port, modern):
    config = {
        "log": {"level": "error"},
        "inbounds": [
            {
                "type": "socks",
                "tag": "local-socks",
                "listen": "127.0.0.1",
                "listen_port": port,
            }
        ],
        "outbounds": [outbound],
        "route": {"final": "tested-proxy"},
    }

    if modern:
        # sing-box 1.12+: нужен резолвер для доменных адресов серверов
        config["dns"] = {
            "servers": [
                {"type": "udp", "tag": "dns-direct", "server": "8.8.8.8"}
            ]
        }
        config["route"]["default_domain_resolver"] = "dns-direct"

    return config


def tail(text, limit=200):
    text = (text or "").strip().replace("\n", " | ")
    return text[-limit:]


def measure_stability(port):
    """Несколько раундов с паузами, HTTP + HTTPS.
    Возвращает (доля успешных запросов, медианная задержка | None).
    Выходит раньше, если стабильность уже не набрать."""
    total = STABILITY_ROUNDS * len(STABILITY_URLS)
    max_failures = int(total * (1 - MIN_STABILITY))
    failures = 0
    samples = []

    for round_index in range(STABILITY_ROUNDS):
        if round_index:
            time.sleep(STABILITY_PAUSE)

        for url in STABILITY_URLS:
            try:
                result = subprocess.run(
                    [
                        "curl",
                        "--silent",
                        "--connect-timeout", "5",
                        "--max-time", "8",
                        "--proxy", f"socks5h://127.0.0.1:{port}",
                        "--output", "/dev/null",
                        "--write-out", "%{http_code}|%{time_total}",
                        url,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=11,
                )

                code, _, elapsed = result.stdout.strip().partition("|")

                if result.returncode == 0 and ok_status(code):
                    samples.append(float(elapsed))
                    continue

            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass

            failures += 1

            if failures > max_failures:
                return (total - failures) / total, None

    ratio = len(samples) / total

    if not samples:
        return 0.0, None

    samples.sort()
    return ratio, samples[len(samples) // 2]


def probe_through_singbox(outbound):
    """Возвращает ((latency, stability) | None, причина)."""
    port = free_local_port()

    try:
        with tempfile.TemporaryDirectory(prefix="cat-vpn-check-") as tmp:
            config_path = None
            check_err = ""

            for modern in (True, False):
                candidate_path = Path(tmp) / f"config_{int(modern)}.json"
                candidate_path.write_text(
                    json.dumps(build_config(outbound, port, modern)),
                    encoding="utf-8",
                )

                checked = subprocess.run(
                    [SING_BOX, "check", "-c", str(candidate_path)],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )

                if checked.returncode == 0:
                    config_path = candidate_path
                    break

                check_err = tail(checked.stderr or checked.stdout)

            if config_path is None:
                return None, f"config rejected: {check_err}"

            log_path = Path(tmp) / "sing-box.log"

            with open(log_path, "wb") as log_file:
                process = subprocess.Popen(
                    [SING_BOX, "run", "-c", str(config_path)],
                    stdout=log_file,
                    stderr=log_file,
                )

                try:
                    if not wait_for_port(process, port):
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                        log = log_path.read_text(errors="replace")
                        return None, f"sing-box didn't start: {tail(log)}"

                    successes = 0
                    last_error = ""

                    for url in PROBE_URLS:
                        try:
                            result = subprocess.run(
                                [
                                    "curl",
                                    "--silent",
                                    "--show-error",
                                    "--location",
                                    "--connect-timeout", "10",
                                    "--max-time", str(PROBE_TIMEOUT),
                                    "--proxy", f"socks5h://127.0.0.1:{port}",
                                    "--output", "/dev/null",
                                    "--write-out", "%{http_code}",
                                    url,
                                ],
                                capture_output=True,
                                text=True,
                                timeout=PROBE_TIMEOUT + 3,
                            )

                            status = result.stdout.strip()

                            if result.returncode == 0 and ok_status(status):
                                successes += 1
                            else:
                                last_error = (
                                    f"curl rc={result.returncode} "
                                    f"http={status} {tail(result.stderr, 80)}"
                                )

                        except (subprocess.TimeoutExpired, OSError) as exc:
                            last_error = f"probe error: {exc}"

                        if successes >= MIN_SUCCESSES:
                            break

                    if successes < MIN_SUCCESSES:
                        log = log_path.read_text(errors="replace")
                        return None, f"{last_error} | sing-box: {tail(log, 300)}"

                    # туннель ответил: теперь проверяем, насколько он стабилен
                    ratio, latency = measure_stability(port)

                    if latency is None or ratio < MIN_STABILITY:
                        return None, f"unstable: {ratio:.0%} of requests ok"

                    return (latency, ratio), "ok"

                finally:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=2)

    except Exception as exc:
        return None, f"exception: {exc}"

    finally:
        with _port_lock:
            _used_ports.discard(port)


# ---------------------------------------------------------- geo ranking

def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def geolocate(hosts):
    """host -> (lat, lon, country). Бесплатный ip-api.com, пачками по 100."""
    resolved = {}

    for host in hosts:
        if not host:
            continue
        try:
            resolved[host] = socket.gethostbyname(host)
        except OSError:
            pass

    ips = sorted(set(resolved.values()))
    by_ip = {}

    for i in range(0, len(ips), 100):
        chunk = ips[i:i + 100]
        try:
            request = urllib.request.Request(
                "http://ip-api.com/batch?fields=status,query,countryCode,lat,lon",
                data=json.dumps([{"query": ip} for ip in chunk]).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                for row in json.loads(response.read().decode()):
                    if row.get("status") == "success":
                        by_ip[row["query"]] = (
                            row["lat"], row["lon"], row.get("countryCode", "??")
                        )
        except Exception as exc:
            print(f"  geolocation failed: {exc}")

    return {
        host: by_ip[ip] for host, ip in resolved.items() if ip in by_ip
    }


def estimate_ping_ms(host, geo):
    """Примерный пинг от аудитории до сервера по расстоянию. (мс, страна)."""
    info = geo.get(host)

    if not info:
        return 150.0, "??"   # неизвестно: считаем средним

    km = haversine_km(REFERENCE_LOCATION[0], REFERENCE_LOCATION[1], info[0], info[1])
    return 10 + km / 60, info[2]


def geo_bucket(uri, geo):
    host, _ = uri_endpoint(uri)
    est, _ = estimate_ping_ms(host, geo)
    return round(est / GEO_BUCKET_MS)


# ------------------------------------------------------ country rules

def name_countries(uri):
    """Коды стран только по названию конфига (часть после #):
    флаги-эмодзи и слова из COUNTRY_WORDS."""
    fragment = urllib.parse.unquote(
        html.unescape(urllib.parse.urlsplit(uri).fragment)
    )
    codes = set()

    # флаги-эмодзи: пара региональных индикаторов = код страны
    indicators = [
        chr(ord(ch) - 0x1F1E6 + ord("A"))
        for ch in fragment
        if 0x1F1E6 <= ord(ch) <= 0x1F1FF
    ]
    for i in range(0, len(indicators) - 1, 2):
        codes.add(indicators[i] + indicators[i + 1])

    # названия стран словами
    low = fragment.lower()
    for code, words in COUNTRY_WORDS.items():
        if any(word in low for word in words):
            codes.add(code)

    return codes


def uri_countries(uri, geo):
    """Множество кодов стран конфига: по названию (флаг/слова)
    и по геолокации IP сервера (если она есть в geo)."""
    codes = name_countries(uri)

    host, _ = uri_endpoint(uri)
    info = geo.get(host)
    if info and info[2] and info[2] != "??":
        codes.add(info[2].upper())

    return codes


def matches_only(uri, geo, only):
    """Для «только эти страны»: если в названии конфига есть страна, верим названию
    (несколько конфигов на одном IP могут называться разными странами);
    если страны в названии нет, смотрим на IP сервера."""
    by_name = name_countries(uri)

    if by_name:
        return bool(by_name & set(only))

    return bool(uri_countries(uri, geo) & set(only))


def source_has_country_rules(source):
    return bool(
        source.get("excluded_countries")
        or source.get("country_caps")
        or source.get("only_countries")
    )


def rules_accept(source, uri, geo, counts):
    """Проверяет правила стран источника: only_countries, excluded_countries
    и country_caps. Если конфиг подходит, учитывает его в counts и возвращает True."""
    only = source.get("only_countries") or set()
    excluded = source.get("excluded_countries") or set()
    caps = source.get("country_caps") or {}

    if only and not matches_only(uri, geo, only):
        return False

    codes = uri_countries(uri, geo)

    if codes & set(excluded):
        return False

    for code, cap in caps.items():
        if code in codes and counts.get(code, 0) >= cap:
            return False

    for code in caps:
        if code in codes:
            counts[code] = counts.get(code, 0) + 1

    return True


def apply_country_rules(source, ordered_uris, geo, limit, counts=None):
    """Идёт по списку в порядке приоритета и берёт подходящие, пока не наберёт limit
    (limit=None = без ограничения по количеству)."""
    if counts is None:
        counts = {}

    selected = []
    dropped = 0

    for uri in ordered_uris:
        if limit is not None and len(selected) >= limit:
            break

        if rules_accept(source, uri, geo, counts):
            selected.append(uri)
        else:
            dropped += 1

    if dropped and source_has_country_rules(source):
        print(
            f"{source['name']}: country rules skipped {dropped} configs "
            f"(only {sorted(source.get('only_countries') or [])}, "
            f"excluded {sorted(source.get('excluded_countries') or [])}, "
            f"caps {source.get('country_caps') or {}})"
        )

    return selected


# ---------------------------------------------------------- selection

def matches_country(uri, markers):
    """Проверяет только название конфига (часть после #), не всю ссылку."""
    fragment = urllib.parse.unquote(
        html.unescape(urllib.parse.urlsplit(uri).fragment)
    ).lower()

    return any(marker.lower() in fragment for marker in markers)


def tcp_rtt(host, port):
    """Время TCP-подключения к серверу в секундах (None = порт закрыт)."""
    if not host or not port:
        return None
    if host.startswith("127.") or host in {"localhost", "0.0.0.0"}:
        return None

    started = time.monotonic()

    try:
        with socket.create_connection((host, port), timeout=5):
            return time.monotonic() - started
    except OSError:
        return None


def tcp_open(host, port):
    return tcp_rtt(host, port) is not None


def dedupe_key(uri):
    """Один и тот же сервер с разными fp= считаем одним конфигом."""
    try:
        parsed = urllib.parse.urlsplit(uri)
        query = query_dict(parsed)
        return (
            parsed.scheme.lower(),
            parsed.username,
            (parsed.hostname or "").lower(),
            parsed.port,
            query.get("type", "tcp"),
            query.get("security", ""),
            query.get("sni", ""),
            query.get("pbk", ""),
            query.get("path", ""),
            query.get("serviceName", ""),
            query.get("flow", ""),
        )
    except ValueError:
        return uri


def uri_endpoint(uri):
    try:
        parsed = urllib.parse.urlsplit(uri)
        return parsed.hostname, parsed.port
    except ValueError:
        return None, None


def take_first_n(source, candidates, n, allow_hysteria):
    """Без каких-либо проверок: первые n конфигов подписки по порядку.
    Пропускаются только дубли, заглушки (127.0.0.1 и т.п.) и ссылки,
    которые нельзя превратить в xray-JSON (иначе в профиле было бы меньше n)."""
    selected = []
    seen = set()

    for uri in candidates:
        key = dedupe_key(uri)
        if key in seen:
            continue

        host, _ = uri_endpoint(uri)
        if not host or host.startswith("127.") or host in {"0.0.0.0", "localhost"}:
            continue

        if make_xray_outbound(uri, "check", allow_hysteria) is None:
            continue

        seen.add(key)
        selected.append(uri)

        if len(selected) >= n:
            break

    print(
        f"{source['name']}: first_n mode, took first {len(selected)} configs "
        f"without any checks (wanted {n})"
    )
    return selected


def get_working(source):
    allow_hysteria = source.get("allow_hysteria", False)
    candidates = fetch_source(source)

    # Лимит одинаково действует на URI- и JSON-подписки.
    # Формат JSON не должен случайно отключать limit источника.
    limit = None if UNLIMITED else source.get("limit", PER_SOURCE_LIMIT)

    # источники без поддержки hysteria: выкидываем hy2 сразу,
    # чтобы они не занимали места в выборке
    if not allow_hysteria:
        candidates = [
            item for item in candidates if item.lower().startswith("vless://")
        ]

    if source["reject_russian_flag"]:
        candidates = [
            item
            for item in candidates
            if "\U0001F1F7\U0001F1FA" not in urllib.parse.unquote(html.unescape(item))
        ]

    allowed = source.get("allowed_countries")

    if allowed:
        before = len(candidates)
        candidates = [
            item for item in candidates if matches_country(item, allowed)
        ]
        print(
            f"{source['name']}: country filter kept "
            f"{len(candidates)} of {before} links"
        )

    # быстрый отсев исключённых стран по названию конфига (до тестирования,
    # чтобы не тратить время на заведомо ненужные). Страну по IP проверим позже
    excluded = source.get("excluded_countries")

    if excluded:
        before = len(candidates)
        candidates = [
            item for item in candidates
            if not (name_countries(item) & set(excluded))
        ]
        print(
            f"{source['name']}: excluded countries {sorted(excluded)} by name, "
            f"kept {len(candidates)} of {before} links"
        )

    # «только эти страны»: определяем страну каждого кандидата (название, а если
    # его нет, то IP) и оставляем только подходящие, ещё до тестирования
    only = source.get("only_countries")

    if only:
        before = len(candidates)
        geo_pre = geolocate({uri_endpoint(item)[0] for item in candidates})
        candidates = [
            item for item in candidates
            if matches_only(item, geo_pre, only)
        ]
        print(
            f"{source['name']}: only countries {sorted(only)}, "
            f"kept {len(candidates)} of {before} links"
        )

    # Устаревший first_n намеренно не используется: теперь каждый источник
    # проходит реальную проверку, а limit означает число стабильных узлов.
    if source.get("first_n"):
        print(f"{source['name']}: legacy first_n ignored; using health checks")

    jobs = []          # (index, uri, outbound | None)
    seen = set()

    for uri in candidates:
        key = dedupe_key(uri)
        if key in seen:
            continue
        seen.add(key)

        host, _ = uri_endpoint(uri)
        if not host or host.startswith("127.") or host in {"0.0.0.0", "localhost"}:
            continue   # заглушки

        outbound = make_singbox_outbound(uri)

        # то, что sing-box проверить не может (xhttp и т.п.), оставляем
        # только для vless: такие конфиги работают в Happ/xray
        if outbound is None and not uri.lower().startswith("vless://"):
            continue

        jobs.append((len(jobs) + 1, uri, outbound))

        if (
            MAX_CANDIDATES_TO_TEST_PER_SOURCE is not None
            and len(jobs) >= MAX_CANDIDATES_TO_TEST_PER_SOURCE
        ):
            break

    testable = [j for j in jobs if j[2] is not None]
    untestable = [j for j in jobs if j[2] is None]

    print(
        f"{source['name']}: {len(testable)} testable, "
        f"{len(untestable)} untestable (xhttp etc.)"
    )

    passed = []        # (latency, uri, stability)
    failed = []
    closed = set()
    reasons = {}
    skipped_by_time = 0
    deadline = time.monotonic() + SOURCE_TIME_BUDGET

    prefer_order = source.get("prefer_order", False)

    # случайный порядок, чтобы лимит по времени не резал одни и те же конфиги
    # (для prefer_order порядок подписки сохраняется: начало = лучшие конфиги)
    if not prefer_order:
        random.shuffle(testable)

    order = {uri: index for index, uri, _ in jobs}   # позиция в подписке

    def work(index, uri, outbound):
        if time.monotonic() > deadline:
            return index, uri, None, "skipped"

        # быстрый отсев: если TCP-порт сервера закрыт, sing-box запускать не надо
        # (для hysteria2 это UDP, поэтому TCP-проверка только для vless)
        if outbound["type"] == "vless" and not tcp_open(
            outbound["server"], outbound["server_port"]
        ):
            return index, uri, None, "tcp port closed"

        result, reason = probe_through_singbox(outbound)

        # второй заход: бесплатные узлы часто отвечают не с первого раза
        # (нестабильные конфиги повторно не проверяем: они и так отсеяны)
        if (
            result is None
            and not reason.startswith("config rejected")
            and not reason.startswith("unstable")
        ):
            time.sleep(1)
            result, reason = probe_through_singbox(outbound)

        return index, uri, result, reason

    # prefer_order: проверяем пачками по порядку и останавливаемся, как только
    # набрали лимит стабильных: конфиги из конца подписки тогда не тестируются
    # (при правилах стран пачками не останавливаемся: часть прошедших может
    # отсеяться по стране, поэтому проверяем всё)
    has_country_rules = source_has_country_rules(source)

    if prefer_order and limit is not None and not has_country_rules:
        batch_size = WORKERS * 2
        batches = [
            testable[i:i + batch_size] for i in range(0, len(testable), batch_size)
        ]
    else:
        batches = [testable]

    not_tested = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for batch_no, batch in enumerate(batches):
            futures = [
                pool.submit(work, index, uri, outbound)
                for index, uri, outbound in batch
            ]

            for future in as_completed(futures):
                index, uri, result, reason = future.result()

                if reason == "skipped":
                    skipped_by_time += 1
                    continue

                if result is not None:
                    latency, stability = result
                    print(
                        f"{source['name']} #{index}: PASS "
                        f"({latency:.2f}s, stable {stability:.0%})"
                    )
                    passed.append((latency, uri, stability))
                else:
                    print(f"{source['name']} #{index}: FAIL - {reason}")
                    failed.append((index, uri, reason))

                    if reason == "tcp port closed":
                        closed.add(index)

                    kind = reason.split(":")[0][:30]
                    reasons[kind] = reasons.get(kind, 0) + 1

            if (
                prefer_order
                and limit is not None
                and not has_country_rules
                and len(passed) >= limit
            ):
                not_tested = sum(len(b) for b in batches[batch_no + 1:])
                break

    if not_tested:
        print(
            f"{source['name']}: got {limit} stable configs, "
            f"{not_tested} later configs not tested (prefer_order)"
        )

    if skipped_by_time:
        print(
            f"WARNING: {source['name']}: {skipped_by_time} configs not checked "
            f"(SOURCE_TIME_BUDGET={SOURCE_TIME_BUDGET}s exceeded)"
        )

    # сначала самые стабильные, потом ближайшие к аудитории, потом по замеру
    # (пинг с раннера из США для пользователей не показателен)
    geo = geolocate({uri_endpoint(uri)[0] for _, uri, _ in passed})
    if prefer_order:
        # порядок подписки: чем раньше конфиг в списке, тем он приоритетнее
        passed.sort(key=lambda item: order.get(item[1], 10 ** 9))
    else:
        passed.sort(
            key=lambda item: (
                -round(item[2], 2),
                geo_bucket(item[1], geo),
                item[0],
            )
        )

    if reasons:
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(reasons.items()))
        print(f"{source['name']}: failure reasons -> {summary}")

    print(f"{source['name']}: {len(passed)} stable, best:")
    top_n = 10 if limit is None else limit + 3
    for latency, uri, stability in passed[:top_n]:
        host, _ = uri_endpoint(uri)
        est, country = estimate_ping_ms(host, geo)
        print(
            f"    stable {stability:.0%}, ~{est:.0f} ms from audience ({country}), "
            f"runner {latency:.2f}s  {host}"
        )

    # правила стран (только нужные страны, исключённые, лимиты на страну)
    # применяются к уже отсортированному списку: берём лучшие подходящие,
    # пока не наберём limit
    country_counts = {}
    selected = apply_country_rules(
        source, [uri for _, uri, _ in passed], geo, limit, country_counts
    )

    verified = len(selected)

    # режим без лимитов: только прошедшие проверку.
    # Непроверяемые (xhttp и т.п.) добавляются лишь по флагу INCLUDE_UNTESTABLE.
    if limit is None:
        if INCLUDE_UNTESTABLE or source.get("fill_unverified", False):
            for index, uri, _ in untestable:
                host, port = uri_endpoint(uri)
                if tcp_open(host, port) and rules_accept(
                    source, uri, geo, country_counts
                ):
                    print(f"{source['name']} #{index}: UNTESTABLE (tcp open, added)")
                    selected.append(uri)

        print(
            f"{source['name']}: selected {len(selected)} configs "
            f"({verified} verified, {len(selected) - verified} unverified)"
        )
        return selected

    # добираем непроверенными, если источник это разрешает: в первую очередь
    # xhttp-конфиги, которые sing-box проверить не может. Берём серверы
    # с открытым TCP-портом, ближайшие к аудитории идут первыми
    if source.get("fill_unverified") and len(selected) < limit:
        # Добираем только те VLESS, которые sing-box не умеет проверить,
        # либо где был сетевой probe-сбой. Ошибочные JSON, отклонённые
        # конфиги и нестабильные узлы не добавляем по одному открытому TCP-порту.
        network_failure_prefixes = ("curl rc=", "probe error:")
        pool_unverified = [
            (index, uri)
            for index, uri, reason in failed
            if index not in closed and reason.startswith(network_failure_prefixes)
        ] + [(index, uri) for index, uri, _ in untestable]

        # hy2 работает по UDP, TCP-пинг к нему не показателен: в добор не берём
        pool_unverified = [
            item for item in pool_unverified
            if item[1].lower().startswith("vless://")
        ]

        def rtt_of(item):
            host, port = uri_endpoint(item[1])
            return item, tcp_rtt(host, port)

        ranked = []

        with ThreadPoolExecutor(max_workers=8) as rtt_pool:
            for item, rtt in rtt_pool.map(rtt_of, pool_unverified):
                if rtt is not None:
                    ranked.append((rtt, item))

        geo_fill = geolocate({uri_endpoint(item[1])[0] for _, item in ranked})
        ranked.sort(
            key=lambda entry: (geo_bucket(entry[1][1], geo_fill), entry[0])
        )

        geo_all = {**geo, **geo_fill}

        for rtt, (index, uri) in ranked:
            if len(selected) >= limit:
                break

            if not rules_accept(source, uri, geo_all, country_counts):
                continue

            print(
                f"{source['name']} #{index}: UNVERIFIED "
                f"(tcp {rtt * 1000:.0f} ms, added as filler)"
            )
            selected.append(uri)

    if len(selected) < limit:
        print(
            f"WARNING: {source['name']}: only {len(selected)} configs "
            f"(wanted {limit})"
        )

    print(
        f"{source['name']}: selected {len(selected)} configs "
        f"({verified} verified, {len(selected) - verified} unverified)"
    )
    return selected


def print_environment():
    """Диагностика раннера: версии, прямой доступ в интернет, страна/провайдер."""
    print("=== environment ===")

    for name, cmd in (
        ("sing-box", [SING_BOX, "version"]),
        ("curl", ["curl", "--version"]),
    ):
        try:
            out = subprocess.run(
                cmd, capture_output=True, text=True, timeout=10
            ).stdout.strip().splitlines()
            print(f"{name}: {out[0] if out else 'no output'}")
        except Exception as exc:
            print(f"{name}: ERROR {exc}")

    try:
        result = subprocess.run(
            [
                "curl", "--silent", "--max-time", "8",
                "--output", "/dev/null", "--write-out", "%{http_code}",
                "https://www.gstatic.com/generate_204",
            ],
            capture_output=True, text=True, timeout=12,
        )
        print(f"direct gstatic probe (no proxy): http={result.stdout.strip()} rc={result.returncode}")
    except Exception as exc:
        print(f"direct probe: ERROR {exc}")

    try:
        with urllib.request.urlopen("https://ipinfo.io/json", timeout=8) as response:
            info = json.loads(response.read().decode("utf-8", errors="replace"))
        print(
            f"runner location: {info.get('country')} / {info.get('region')} / "
            f"{info.get('org')}"
        )
    except Exception as exc:
        print(f"runner location: unknown ({exc})")

    print("===================")


def main():
    print_environment()

    profiles = []   # по одному xray-JSON на источник

    for source in SOURCES:
        try:
            uris = get_working(source)
        except Exception as exc:
            print(f"ERROR in source {source['name']}: {exc}")
            continue

        profile = build_happ_json(
            source["name"],
            uris,
            source.get("allow_hysteria", False),
            source.get("title"),
        )

        if profile is None:
            print(
                f"{source['name']}: no configs convertible to xray JSON, skipping"
            )
            continue

        count = len(profile["outbounds"]) - 2   # минус direct и block
        skipped = len(uris) - count
        print(
            f"{source['name']}: JSON profile with {count} configs "
            f"({skipped} skipped: unsupported)"
        )
        profiles.append(profile)

    if len(profiles) < MIN_TOTAL_TO_WRITE:
        print("No working configs found; keeping existing cat.txt")
        sys.exit(1)

    # ВАЖНО: только чистый JSON, без #-заголовков, иначе Happ не распознает подписку
    body = json.dumps(profiles, ensure_ascii=False, indent=2)
    OUTPUT_FILE.write_text(body + "\n", encoding="utf-8")

    print(f"Done: wrote {len(profiles)} JSON profiles to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
