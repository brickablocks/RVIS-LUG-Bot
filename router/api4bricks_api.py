import json
import asyncio
import logging
import urllib.error
import urllib.request
from typing import Dict, Any, Optional, Tuple

from config import Config

logger = logging.getLogger("RVIS_API4BricksRouter")

MAX_RETRIES = 2
MAX_RETRY_AFTER_SECONDS = 10
FREE_TIER_PACING_SECONDS = 1.05


class API4BricksFatalError(Exception):
    """Raised for non-retryable failures (401/402/403 or monthly quota exhaustion)."""


class API4BricksRouter:
    """Market price guide lookups via the published API4Bricks API
    (POST /api/pricing/recommend, see https://api.api4bricks.com/docs)."""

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

    @staticmethod
    def _type_code(item_id: str, item_type: str) -> str:
        it_lower = str(item_type).lower()
        if it_lower in ["minifig", "minifigure", "figure", "fig", "m"]:
            return "M"
        if it_lower in ["set", "sets", "building set", "s"] or (
            "-" in item_id and not item_id.startswith(("sw", "sh", "col"))
        ):
            return "S"
        if it_lower in ["gear", "apparel", "keychain", "g"]:
            return "G"
        if it_lower in ["book", "books", "b"]:
            return "B"
        return "P"

    @classmethod
    def _post_once(cls, payload: Dict[str, Any]) -> Tuple[int, Optional[Dict[str, Any]], Optional[str]]:
        """Returns (status_code, json_body_or_None, retry_after_header)."""
        url = f"{Config.API4BRICKS_BASE_URL.rstrip('/')}/api/pricing/recommend"
        headers = {
            "x-api-key": Config.API4BRICKS_API_KEY,
            "Content-Type": "application/json",
            "User-Agent": "RVIS-LUG-Bot/1.0",
        }
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return response.status, json.loads(response.read().decode("utf-8")), None
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            logger.warning(f"API4Bricks HTTP {e.code}: {body[:300]}")
            return e.code, None, e.headers.get("Retry-After") if e.headers else None
        except Exception as e:
            logger.warning(f"API4Bricks request error: {e}")
            return 0, None, None

    @classmethod
    async def _post_with_retry(cls, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_running_loop()
        for attempt in range(MAX_RETRIES + 1):
            status, body, retry_after = await loop.run_in_executor(None, cls._post_once, payload)
            if status == 200 and isinstance(body, dict):
                return body
            if status in (401, 402, 403):
                raise API4BricksFatalError(f"API4Bricks rejected the request (HTTP {status}).")
            wait: Optional[float] = None
            if status == 503 or status == 0:
                wait = 1.0 + attempt
            elif status == 429:
                try:
                    ra = float(retry_after) if retry_after is not None else None
                except ValueError:
                    ra = None
                # Short Retry-After is a burst limit; anything longer (or missing) is treated as quota exhaustion.
                if ra is None or ra > MAX_RETRY_AFTER_SECONDS:
                    raise API4BricksFatalError("API4Bricks monthly quota exhausted or rate limited.")
                wait = ra
            else:
                return None
            if attempt < MAX_RETRIES:
                await asyncio.sleep(wait)
        return None

    @classmethod
    def _build_payload(cls, market_slice: str, item_no: str, color_id: int, type_code: str) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "market_slice": market_slice,
            "target_strategy": "BALANCED",
            "preferred_currency": Config.API4BRICKS_CURRENCY,
            "markup_new_pct": 0.0,
            "markup_used_pct": 0.0,
            "cohort_top10_bump_pct": 0.0,
            "items": [
                {"catalog_part_id": item_no, "item_type": type_code, "color_id": color_id,
                 "condition": cond, "quantity": 1}
                for cond in ("N", "U")
            ],
        }
        if market_slice == "CURRENT" and Config.API4BRICKS_COUNTRY:
            payload["seller_country"] = Config.API4BRICKS_COUNTRY
        return payload

    @staticmethod
    def _telemetry_by_condition(body: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {"N": {}, "U": {}}
        if not body:
            return out
        for r in body.get("results") or []:
            if r.get("status") == "NOT_FOUND":
                continue
            cond = r.get("condition")
            if cond in out:
                out[cond] = r.get("telemetry") or {}
        return out

    @classmethod
    def _first(cls, tel: Dict[str, Any], keys: list) -> str:
        for k in keys:
            v = tel.get(k)
            if v is not None and v != 0:
                return cls._parse_price_value(v)
        return "N/A"

    @classmethod
    async def fetch_price_guide(
        cls, item_id: str, color_id: Optional[str] = "0", item_type: str = "part"
    ) -> Optional[Dict[str, Any]]:
        """Returns price data (with `sold_median_label` and optional `partial_warning`)
        or None if nothing usable was found. Raises nothing for transient errors."""
        if not Config.API4BRICKS_API_KEY:
            return None

        async with cls._get_lock():
            try:
                return await cls._fetch(item_id, color_id, item_type)
            except API4BricksFatalError as e:
                logger.warning(f"API4Bricks lookup aborted for {item_type} {item_id}: {e}")
                return None
            except Exception as e:
                logger.warning(f"API4Bricks price guide lookup failed for {item_type} {item_id}: {e}")
                return None

    @classmethod
    async def _fetch(cls, item_id: str, color_id: Optional[str], item_type: str) -> Optional[Dict[str, Any]]:
        type_code = cls._type_code(str(item_id), item_type)
        try:
            c_id = int(color_id) if color_id and str(color_id) not in ["0", "None", ""] else 0
        except (ValueError, TypeError):
            c_id = 0

        sold_body = await cls._post_with_retry(cls._build_payload("SOLD", str(item_id), c_id, type_code))

        is_free = Config.API4BRICKS_API_KEY.startswith("a4b_free_") or (
            sold_body is not None and sold_body.get("user_tier") == "FREE"
        )
        if is_free:
            await asyncio.sleep(FREE_TIER_PACING_SECONDS)

        cur_body = await cls._post_with_retry(cls._build_payload("CURRENT", str(item_id), c_id, type_code))

        if sold_body is None and cur_body is None:
            return None

        sold = cls._telemetry_by_condition(sold_body)
        cur = cls._telemetry_by_condition(cur_body)

        has_weighted = any(sold[c].get("sold_weighted_median") is not None for c in ("N", "U"))
        label = "Wtd Med" if has_weighted else "Median"
        col3_key = "sold_weighted_median" if has_weighted else "sold_clearing_median"

        sold_keys = ["sold_avg", "sold_clearing_median", "sold_wavg"]
        cur_keys = ["cur_avg", "cur_asking_median", "cur_wavg"]
        data: Dict[str, Any] = {
            "past_6mo_new": cls._first(sold["N"], sold_keys),
            "past_6mo_used": cls._first(sold["U"], sold_keys),
            "current_new": cls._first(cur["N"], cur_keys),
            "current_used": cls._first(cur["U"], cur_keys),
            # No sold_wavg fallback for Column 3: show N/A when the median is missing.
            "wtd_median_new": cls._first(sold["N"], [col3_key]),
            "wtd_median_used": cls._first(sold["U"], [col3_key]),
            "sold_median_label": label,
        }

        if all(v == "N/A" for k, v in data.items() if k != "sold_median_label"):
            return None

        if sold_body is None or cur_body is None:
            missing = "sold" if sold_body is None else "current"
            data["partial_warning"] = f"Partial data: {missing} market data was unavailable."
        return data
