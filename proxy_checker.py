"""
Proxy checker utility for ShopI Checker Bot.
Checks proxies via ip-api.com — returns country, city, response time, live/dead.
All functions are synchronous; call via asyncio.to_thread from async handlers.
"""

from __future__ import annotations

import time
from typing import Any

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

CHECK_URL = "http://ip-api.com/json"
DEFAULT_TIMEOUT = 10


# ── Proxy parsing ─────────────────────────────────────────────────────────────

def _parse_proxy(raw: str) -> dict[str, str] | None:
    """Parse any proxy format into {ip, port, username, password}."""
    raw = (raw or "").strip()
    if not raw:
        return None
    for prefix in ("http://", "https://", "socks5://", "socks4://"):
        if raw.lower().startswith(prefix):
            raw = raw[len(prefix):]
    if "@" in raw:
        auth, hostport = raw.rsplit("@", 1)
        user, pw = auth.split(":", 1) if ":" in auth else (auth, "")
        host, port = hostport.split(":", 1) if ":" in hostport else (hostport, "")
        return {"ip": host, "port": port, "username": user, "password": pw}
    parts = raw.split(":")
    if len(parts) >= 4:
        return {"ip": parts[0], "port": parts[1], "username": parts[2], "password": parts[3]}
    if len(parts) == 2:
        return {"ip": parts[0], "port": parts[1], "username": "", "password": ""}
    return None


def _to_requests_proxies(raw: str) -> dict | None:
    """Convert proxy string to a requests-compatible proxies dict."""
    p = _parse_proxy(raw)
    if not p or not p["ip"] or not p["port"]:
        return None
    if p["username"] and p["password"]:
        url = f"http://{p['username']}:{p['password']}@{p['ip']}:{p['port']}"
    else:
        url = f"http://{p['ip']}:{p['port']}"
    return {"http": url, "https": url}


# ── Country flag ──────────────────────────────────────────────────────────────

def country_flag(code: str) -> str:
    """Convert ISO-2 country code to regional flag emoji."""
    if not code or len(code) != 2:
        return "🌍"
    try:
        return "".join(chr(ord(c.upper()) + 127397) for c in code)
    except Exception:
        return "🌍"


# ── Single proxy check ────────────────────────────────────────────────────────

def check_proxy(proxy_str: str, timeout: int = DEFAULT_TIMEOUT) -> dict[str, Any]:
    """
    Test one proxy. Returns:
    {
        proxy    : str   — original string
        alive    : bool
        ms       : int | None  — response time in ms
        ip       : str | None  — exit IP reported by ip-api
        country  : str | None
        country_code: str | None
        city     : str | None
        isp      : str | None
        error    : str | None
    }
    """
    result: dict[str, Any] = {
        "proxy": proxy_str,
        "alive": False,
        "ms": None,
        "ip": None,
        "country": None,
        "country_code": None,
        "city": None,
        "isp": None,
        "error": None,
    }

    proxies = _to_requests_proxies(proxy_str)
    if not proxies:
        result["error"] = "Invalid format"
        return result

    try:
        t0 = time.time()
        resp = requests.get(
            CHECK_URL,
            proxies=proxies,
            timeout=timeout,
            verify=False,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        ms = int((time.time() - t0) * 1000)

        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") == "success":
                result.update(
                    alive=True,
                    ms=ms,
                    ip=data.get("query"),
                    country=data.get("country"),
                    country_code=data.get("countryCode"),
                    city=data.get("city"),
                    isp=data.get("isp"),
                )
            else:
                result["error"] = data.get("message", "API error")
        else:
            result["error"] = f"HTTP {resp.status_code}"

    except requests.exceptions.ProxyError:
        result["error"] = "Connection refused"
    except requests.exceptions.ConnectTimeout:
        result["error"] = "Timeout"
    except requests.exceptions.ReadTimeout:
        result["error"] = "Read timeout"
    except requests.exceptions.ConnectionError as e:
        msg = str(e)
        if "refused" in msg.lower():
            result["error"] = "Connection refused"
        elif "remote end closed" in msg.lower():
            result["error"] = "Connection closed"
        else:
            result["error"] = "Connection error"
    except Exception as e:
        result["error"] = str(e)[:80]

    return result


# ── Bulk checker ──────────────────────────────────────────────────────────────

def check_proxies_bulk(proxy_list: list[str], timeout: int = DEFAULT_TIMEOUT) -> list[dict[str, Any]]:
    """
    Check multiple proxies sequentially (call via asyncio.to_thread for async use).
    Returns results in the same order as input.
    """
    return [check_proxy(p, timeout) for p in proxy_list]


# ── Format helpers ────────────────────────────────────────────────────────────

def ms_bar(ms: int | None) -> str:
    """Visual latency indicator."""
    if ms is None:
        return ""
    if ms < 300:
        return "🟢"
    if ms < 700:
        return "🟡"
    return "🔴"


def format_proxy_result(r: dict[str, Any], index: int | None = None) -> str:
    """Format a single proxy result as a text block (no HTML tags — plain text)."""
    label = f"[{index}] " if index is not None else ""
    proxy = r["proxy"]
    # Shorten for display: hide password if auth proxy
    p = _parse_proxy(proxy)
    if p and p.get("username") and p.get("password"):
        display = f"{p['ip']}:{p['port']}:****:****"
    else:
        display = proxy

    if r["alive"]:
        flag = country_flag(r.get("country_code") or "")
        country = r.get("country") or "Unknown"
        city = r.get("city") or ""
        ms = r["ms"]
        bar = ms_bar(ms)
        loc = f"{flag} {country}"
        if city:
            loc += f", {city}"
        lines = [
            f"{label}{display}",
            f"  ✅ LIVE  {bar}  ⚡ {ms}ms",
            f"  📍 {loc}",
        ]
        if r.get("ip"):
            lines.append(f"  🔗 Exit IP: {r['ip']}")
        if r.get("isp"):
            lines.append(f"  🏢 ISP: {r['isp']}")
    else:
        err = r.get("error") or "Unknown error"
        lines = [
            f"{label}{display}",
            f"  ❌ DEAD  •  {err}",
        ]
    return "\n".join(lines)


def format_bulk_results(results: list[dict[str, Any]]) -> str:
    """Format all proxy results into a single display box string."""
    live = [r for r in results if r["alive"]]
    dead = [r for r in results if not r["alive"]]
    total = len(results)

    header = (
        "╔══════════════════════════════════╗\n"
        "║  🌐  P R O X Y  C H E C K E R   ║\n"
        "╚══════════════════════════════════╝\n"
        f"\n"
        f"📊 Total: {total}  |  ✅ Live: {len(live)}  |  ❌ Dead: {len(dead)}\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
    )

    blocks = []
    for i, r in enumerate(results, 1):
        blocks.append(format_proxy_result(r, index=i))

    body = "\n\n".join(blocks)

    footer = "\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    if live:
        avg_ms = int(sum(r["ms"] for r in live) / len(live))
        fastest = min(live, key=lambda r: r["ms"])
        footer += f"\n⚡ Avg: {avg_ms}ms  |  🏆 Fastest: {fastest['ms']}ms"

    return header + body + footer
