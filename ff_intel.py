"""ff_intel.py — FF Intel: dashboard intelligence module.

External-source clients assembled from the Dec 14, 2026 survey of community
repositories (report §27.12). Each client mirrors a surveyed project's
working recipe:

- ban    : Garena support checker, in-game id ONLY (§27.10)
           pattern from paulafredo/check-ban-freefire-bot
- profile: HL Gaming All-in-One API
           pattern from haroonbrokha1/Free-Fire-Account-Info-And-Stats-API
- like   : RapidAPI free-fire-like1
           pattern from paulafredo/free-freefire-like-bot

Keys are read from the environment (HL_USERUID, HL_API_KEY, RAPIDAPI_KEY)
and are never committed. Every network call goes through an injectable
async `fetcher(url, headers, timeout) -> dict` so the whole module is
testable offline. No game-protocol login is ever performed here: this
module only uses public HTTP APIs (the layer that does not touch accounts
and therefore cannot trip the fresh-account ban wave).
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, Optional

import aiohttp

from test_flow import BAN_HEADERS, BAN_URL, classify_check_response

Fetcher = Callable[[str, Dict[str, str], float], Any]

# our region -> HL Gaming region code (their docs: pk, ind, br, sg, us, ru...)
REGION_MAP = {
    "BD": "bd", "IND": "ind", "ID": "id", "ME": "me", "PK": "pk",
    "VN": "vn", "TH": "th", "BR": "br", "NA": "us", "SG": "sg",
}

HL_PROFILE_URL = ("https://proapis.hlgamingofficial.com/main/games/freefire"
                  "/account/api")
RAPIDAPI_LIKE_HOST = "https://free-fire-like1.p.rapidapi.com"

UID_RE = re.compile(r"^\d{6,14}$")


def valid_uid(uid: Any) -> bool:
    """Pure: numeric FF uid (game id),6–14 digits."""
    return bool(UID_RE.match(str(uid or "").strip()))


async def _default_fetcher(url: str, headers: Dict[str, str],
                           timeout: float) -> dict:
    async with aiohttp.ClientSession(
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout)) as sess:
        async with sess.get(url) as r:
            return await r.json(content_type=None)


# ---------------------------------------------------------------- ban check
async def check_ban(uid: str, fetcher: Optional[Fetcher] = None) -> dict:
    """Garena support checker. `uid` MUST be the in-game id (§27.10)."""
    fetch = fetcher or _default_fetcher
    try:
        doc = await fetch(BAN_URL.format(uid=str(uid).strip()),
                          BAN_HEADERS, 12.0)
    except Exception as e:  # network etc.
        return {"ok": False, "source": "garena-support-checker",
                "error": f"{type(e).__name__}: {e}"}
    verdict, period, msg = classify_check_response(doc)
    return {"ok": verdict != "ERROR", "source": "garena-support-checker",
            "id_type": "in-game", "verdict": verdict, "period": period,
            "msg": msg}


# ------------------------------------------------------------------ profile
def hl_region(region: str) -> Optional[str]:
    """Pure: our region code -> HL region code (None if unknown)."""
    return REGION_MAP.get(str(region or "").strip().upper())


def parse_profile_response(doc: Any) -> dict:
    """Pure: HL AllData response -> flat profile dict (or error passthrough)."""
    if not isinstance(doc, dict):
        return {"ok": False, "error": "non-object response"}
    if doc.get("error"):
        return {"ok": False, "error": str(doc.get("error")),
                "detail": doc.get("details")}
    result = doc.get("result") or {}
    acc = result.get("AccountInfo") or {}
    guild = result.get("GuildInfo") or {}
    cap = result.get("captainBasicInfo") or {}
    if not acc and not cap:
        return {"ok": False, "error": "empty profile payload"}
    return {
        "ok": True,
        "name": acc.get("AccountName") or cap.get("nickname"),
        "level": acc.get("AccountLevel") or cap.get("level"),
        "likes": acc.get("AccountLikes") or cap.get("liked"),
        "region": str(acc.get("AccountRegion") or cap.get("region") or "").upper(),
        "exp": acc.get("AccountEXP") or cap.get("exp"),
        "br_rank_point": acc.get("BrRankPoint") or cap.get("rankingPoints"),
        "cs_rank_point": acc.get("CsRankPoint") or cap.get("csRankingPoints"),
        "create_time": acc.get("AccountCreateTime") or cap.get("createAt"),
        "last_login": acc.get("AccountLastLogin") or cap.get("lastLoginAt"),
        "guild": ({"id": guild.get("Guildid"), "name": guild.get("GuildName"),
                   "level": guild.get("GuildLevel"),
                   "members": guild.get("GuildMember")} if guild else None),
        "source": "hl-gaming-api",
    }


async def get_profile(uid: str, region: str,
                      fetcher: Optional[Fetcher] = None) -> dict:
    useruid = os.environ.get("HL_USERUID", "").strip()
    key = os.environ.get("HL_API_KEY", "").strip()
    if not useruid or not key:
        return {"ok": False, "configured": False,
                "error": "HL_USERUID/HL_API_KEY not configured",
                "source": "hl-gaming-api"}
    reg = hl_region(region)
    if not reg:
        return {"ok": False, "configured": True,
                "error": f"unknown region {region!r}",
                "source": "hl-gaming-api"}
    url = (f"{HL_PROFILE_URL}?sectionName=AllData&PlayerUid="
           f"{str(uid).strip()}&region={reg}&useruid={useruid}&api={key}")
    fetch = fetcher or _default_fetcher
    try:
        doc = await fetch(url, {}, 15.0)
    except Exception as e:
        return {"ok": False, "configured": True,
                "error": f"{type(e).__name__}: {e}",
                "source": "hl-gaming-api"}
    out = parse_profile_response(doc)
    out["configured"] = True
    return out


# --------------------------------------------------------------------- like
def parse_like_response(doc: Any) -> dict:
    """Pure: RapidAPI free-fire-like1 /like response -> flat dict."""
    if not isinstance(doc, dict):
        return {"ok": False, "error": "non-object response"}
    if doc.get("status") == 1:
        return {"ok": True, "player": doc.get("player"),
                "added": doc.get("likes_added", 0),
                "before": doc.get("likes_before"),
                "after": doc.get("likes_after"),
                "source": "rapidapi-free-fire-like1"}
    return {"ok": False, "max_reached": True,
            "error": "maximum likes reached for this uid today",
            "source": "rapidapi-free-fire-like1"}


async def send_likes(uid: str, fetcher: Optional[Fetcher] = None) -> dict:
    key = os.environ.get("RAPIDAPI_KEY", "").strip()
    if not key:
        return {"ok": False, "configured": False,
                "error": "RAPIDAPI_KEY not configured",
                "source": "rapidapi-free-fire-like1"}
    url = f"{RAPIDAPI_LIKE_HOST}/like?uid={str(uid).strip()}"
    headers = {"x-rapidapi-key": key,
               "x-rapidapi-host": "free-fire-like1.p.rapidapi.com"}
    fetch = fetcher or _default_fetcher
    try:
        doc = await fetch(url, headers, 20.0)
    except Exception as e:
        return {"ok": False, "configured": True,
                "error": f"{type(e).__name__}: {e}",
                "source": "rapidapi-free-fire-like1"}
    out = parse_like_response(doc)
    out["configured"] = True
    return out


# ------------------------------------------------------------ source health
# Live-probed during the Dec14,2026 survey (report §27.12). Status reflects
# what THIS deployment can use without extra keys.
SOURCE_HEALTH = [
    {"name": "garena-support-checker", "role": "ban (in-game id)",
     "status": "alive", "note": "our primary, keyless, §27.10"},
    {"name": "hl-gaming-api", "role": "profile/stats",
     "status": "needs-key", "note": "signup at hlgamingofficial.com; set "
     "HL_USERUID + HL_API_KEY"},
    {"name": "rapidapi-free-fire-like1", "role": "likes",
     "status": "needs-key", "note": "set RAPIDAPI_KEY"},
    {"name": "api-check-ban.vercel.app", "role": "ban + nickname",
     "status": "dead", "note": "NOT_FOUND (probe Dec14)"},
    {"name": "raw.thug4ff.xyz", "role": "ban + nickname",
     "status": "needs-key", "note": "400 Invalid or missing API key"},
    {"name": "like2.vercel.app", "role": "profile/likes",
     "status": "needs-key", "note": "Invalid or missing key; source repo "
     "never defines the key"},
    {"name": "info-wotaxxdev-api.vercel.app", "role": "bio/profile",
     "status": "dead", "note": "backend MongoDB DNS failure"},
    {"name": "get-clan-info.vercel.app", "role": "clan info",
     "status": "dead", "note": "FUNCTION_INVOCATION_TIMEOUT ×2"},
    {"name": "freefire-api-six.vercel.app", "role": "profile/stats (0xMe)",
     "status": "broken", "note": "hosted backend cannot resolve its own "
     "loginbp host"},
    {"name": "api.zadtop.com", "role": "code/redeem checker",
     "status": "irrelevant", "note": "checks gift codes, not accounts"},
    {"name": "ffkingbot (rsmithon88)", "role": "squad bot (design ref)",
     "status": "readme-only", "note": "code never published"},
    {"name": "free-fire-bot-guild (node)", "role": "guild bot",
     "status": "simulation", "note": "in-memory toy, no real protocol"},
]


def health_snapshot() -> dict:
    """Pure: registry + configured-key view for the dashboard."""
    configured = {
        "hl_profile": bool(os.environ.get("HL_API_KEY", "").strip()),
        "likes": bool(os.environ.get("RAPIDAPI_KEY", "").strip()),
    }
    return {"ok": True, "sources": SOURCE_HEALTH,
            "configured": configured}
