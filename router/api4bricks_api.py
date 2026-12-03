import urllib.parse
import urllib.request
import json
import asyncio
import logging
from typing import Dict, Any, Optional

from config import Config

logger = logging.getLogger("RVIS_API4BricksRouter")


class API4BricksRouter:
    """Handles market price guide lookups via the API4Bricks Discord Bot API."""

    _lock: Optional[asyncio.Lock] = None

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        return cls._lock

    @classmethod
    def _parse_price_value(cls, val: Any) -> str:
        if val is not None and str(val).strip() not in ["", "None", "N/A"]:
            try:
                return f"${float(val):.2f}"
            except Exception:
                return f"${val}"
        return "N/A"

    @classmethod
    async def fetch_api4bricks_price_guide(
        cls,
        item_id: str,
        color_id: Optional[str] = "0",
        item_type: str = "part",
        guild_id: Optional[str] = None,
        guild_name: Optional[str] = None,
        member_count: Optional[Any] = None
    ) -> Optional[Dict[str, str]]:
        """
        Executes a price guide lookup using the API4Bricks Discord Bot endpoint:
        GET {API4BRICKS_BASE_URL}/api/pricing/discord/lookup?item_no={item_id}&color_id={color_id}&condition=BOTH
        Returns CURRENT (active inventory) and SOLD (cleared sales) for New & Used conditions,
        including quantity-weighted medians, in a single round-trip.
        """
        api_key = Config.API4BRICKS_API_KEY
        if not api_key:
            return None

        it_lower = str(item_type).lower()
        if it_lower in ["minifig", "minifigure", "figure", "fig", "m"]:
            type_code = "M"
        elif it_lower in ["set", "sets", "building set", "s"] or ("-" in item_id and not item_id.startswith(("sw", "sh", "col"))):
            type_code = "S"
        elif it_lower in ["gear", "apparel", "keychain", "g"]:
            type_code = "G"
        elif it_lower in ["book", "books", "b"]:
            type_code = "B"
        else:
            type_code = "P"

        try:
            c_id = int(color_id) if color_id and str(color_id) not in ["0", "None", ""] else 0
        except (ValueError, TypeError):
            c_id = 0

        base_url = Config.API4BRICKS_BASE_URL.rstrip("/")
        query_str = urllib.parse.urlencode({
            "item_no": str(item_id),
            "color_id": str(c_id),
            "condition": "BOTH",
            "item_type": type_code
        })
        url = f"{base_url}/api/pricing/discord/lookup?{query_str}"

        def _execute_lookup() -> Optional[Dict[str, Any]]:
            headers = {
                "x-api-key": api_key,
                "User-Agent": "RVIS-LUG-Bot/1.0"
            }
            if guild_id:
                headers["x-discord-guild-id"] = str(guild_id)
            if guild_name:
                headers["x-discord-guild-name"] = urllib.parse.quote(str(guild_name))
            if member_count:
                headers["guild-member-count"] = str(member_count)
                headers["x-discord-guild-member-count"] = str(member_count)

            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    res_body = response.read().decode("utf-8")
                    return json.loads(res_body)
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8")
                logger.warning(f"API4Bricks discord lookup HTTP {e.code}: {err_body}")
                return None
            except Exception as e:
                logger.warning(f"API4Bricks discord lookup request error: {e}")
                return None

        loop = asyncio.get_event_loop()
        res_data = await loop.run_in_executor(None, _execute_lookup)

        if not res_data or not isinstance(res_data, dict):
            return None

        result_market = res_data.get("result", {}).get("market")
        if not result_market or not isinstance(result_market, dict):
            return None

        new_info = result_market.get("new") or {}
        used_info = result_market.get("used") or {}

        def _get_val(tree: Dict[str, Any], section: str, metrics: list[str]) -> str:
            sec_dict = tree.get(section) or {}
            for m in metrics:
                val = sec_dict.get(m)
                if val is not None and val != 0:
                    return cls._parse_price_value(val)
            rec = tree.get("recommended_price")
            if rec is not None and rec != 0:
                return cls._parse_price_value(rec)
            return "N/A"

        sold_new = _get_val(new_info, "sold_clearing", ["avg", "median", "weighted_avg", "wmedian"])
        sold_used = _get_val(used_info, "sold_clearing", ["avg", "median", "weighted_avg", "wmedian"])
        cur_new = _get_val(new_info, "current_asking", ["avg", "median", "weighted_avg", "wmedian"])
        cur_used = _get_val(used_info, "current_asking", ["avg", "median", "weighted_avg", "wmedian"])

        wtd_new = _get_val(new_info, "sold_clearing", ["wmedian", "weighted_median", "wtd_med", "wavg", "weighted_avg", "median"])
        wtd_used = _get_val(used_info, "sold_clearing", ["wmedian", "weighted_median", "wtd_med", "wavg", "weighted_avg", "median"])

        if all(v == "N/A" for v in [sold_new, sold_used, cur_new, cur_used, wtd_new, wtd_used]):
            return None

        return {
            "past_6mo_new": sold_new,
            "past_6mo_used": sold_used,
            "current_new": cur_new,
            "current_used": cur_used,
            "wtd_median_new": wtd_new,
            "wtd_median_used": wtd_used
        }

    @classmethod
    async def fetch_us_price_guide(
        cls,
        item_id: str,
        color_id: Optional[str] = "0",
        item_type: str = "part",
        guild_id: Optional[str] = None,
        guild_name: Optional[str] = None,
        member_count: Optional[Any] = None
    ) -> Optional[Dict[str, str]]:
        """Fetches US market price guide averages via API4Bricks."""
        if not Config.API4BRICKS_API_KEY:
            return None

        lock = cls._get_lock()
        async with lock:
            try:
                return await cls.fetch_api4bricks_price_guide(
                    item_id, color_id, item_type,
                    guild_id=guild_id, guild_name=guild_name, member_count=member_count
                )
            except Exception as e:
                logger.warning(f"API4Bricks price guide lookup failed for {item_type} {item_id}: {e}")
                return None
