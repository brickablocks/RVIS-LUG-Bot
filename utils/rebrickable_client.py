import logging
import aiohttp
from typing import Optional, List, Dict, Any
from config import Config

logger = logging.getLogger("RVIS_RebrickableClient")

class RebrickableClient:
    BASE_URL = "https://rebrickable.com/api/v3/lego"

    @classmethod
    def get_api_key(cls) -> str:
        return Config.REBRICKABLE_API_KEY

    @classmethod
    def _get_headers(cls) -> Dict[str, str]:
        return {
            "Authorization": f"key {Config.REBRICKABLE_API_KEY}",
            "Accept": "application/json"
        }

    @classmethod
    def format_set_num(cls, set_num: str) -> str:
        """Appends '-1' to set numbers if no hyphen is present (e.g. '41075' -> '41075-1')."""
        clean_num = set_num.strip()
        if "-" not in clean_num:
            return f"{clean_num}-1"
        return clean_num

    @classmethod
    async def get_set_details(cls, set_num: str) -> Optional[Dict[str, Any]]:
        """Queries /api/v3/lego/sets/{set_num}/ for set metadata."""
        if not cls.get_api_key():
            return None
        formatted_num = cls.format_set_num(set_num)
        url = f"{cls.BASE_URL}/sets/{formatted_num}/"
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, headers=cls._get_headers(), timeout=10) as resp:
                    if resp.status == 200:
                        return await resp.json()
                    logger.warning(f"Rebrickable API returned HTTP {resp.status} for set '{formatted_num}'")
            except Exception as e:
                logger.error(f"Error querying Rebrickable set details for '{formatted_num}': {e}")
        return None

    @classmethod
    async def get_set_minifigs(cls, set_num: str) -> Optional[List[Dict[str, Any]]]:
        """Queries /api/v3/lego/sets/{set_num}/minifigs/ for minifigures in set."""
        if not cls.get_api_key():
            return None
        formatted_num = cls.format_set_num(set_num)
        url = f"{cls.BASE_URL}/sets/{formatted_num}/minifigs/"
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, headers=cls._get_headers(), timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return data.get("results", [])
                    logger.warning(f"Rebrickable API returned HTTP {resp.status} for set minifigs '{formatted_num}'")
            except Exception as e:
                logger.error(f"Error querying Rebrickable minifigs for set '{formatted_num}': {e}")
        return None

    @classmethod
    async def get_set_alternates(cls, set_num: str) -> Optional[List[Dict[str, Any]]]:
        """Queries /api/v3/lego/sets/{set_num}/alternates/ for alternate MOC builds."""
        if not cls.get_api_key():
            return None
        formatted_num = cls.format_set_num(set_num)
        url = f"{cls.BASE_URL}/sets/{formatted_num}/alternates/"
        async with aiohttp.ClientSession() as session:
            try:
                async with session.get(url, headers=cls._get_headers(), timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return data.get("results", [])
                    logger.warning(f"Rebrickable API returned HTTP {resp.status} for set alternates '{formatted_num}'")
            except Exception as e:
                logger.error(f"Error querying Rebrickable alternates for set '{formatted_num}': {e}")
        return None

    @classmethod
    async def get_sets_for_minifig(
        cls, 
        minifig_id: str, 
        minifig_name: str = None, 
        category: str = None
    ) -> List[Dict[str, Any]]:
        """
        Queries Rebrickable API v3 for sets containing the given minifigure ID (e.g. 'sw0001a' or 'fig-000001').
        
        Resolution Pipeline:
        1. Checks SQLite persistent cross-reference cache (minifig_id_crossref).
        2. Tries direct lookup on Rebrickable API (/minifigs/{id}/sets/).
        3. If direct ID returns 404, searches Rebrickable by minifigure name.
           Disambiguates multiple candidates using Category/Theme matching against set details (via BricksetClient).
        4. Caches confirmed mappings to SQLite for instant O(1) future lookups.
        5. Sorts the returned sets by release year descending (most recent first).
        """
        api_key = cls.get_api_key()
        if not api_key:
            return []

        import database
        from utils.brickset_client import BricksetClient

        async def _fetch_sets_for_id(session: aiohttp.ClientSession, fig_id: str) -> List[Dict[str, Any]]:
            url = f"{cls.BASE_URL}/minifigs/{fig_id}/sets/"
            params = {"key": api_key}
            try:
                async with session.get(url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        results = data.get("results", [])
                        formatted = []
                        for item in results:
                            set_num = item.get("set_num", "")
                            name = item.get("name", "")
                            set_img_url = item.get("set_img_url", "")
                            year = 0
                            last_modified = item.get("last_modified_dt", "")
                            if last_modified and len(last_modified) >= 4 and last_modified[:4].isdigit():
                                year = int(last_modified[:4])
                            formatted.append({
                                "set_num": set_num,
                                "name": name,
                                "set_img_url": set_img_url,
                                "year": year,
                                "num_parts": item.get("num_parts", 0)
                            })
                        return formatted
            except Exception as e:
                logger.error(f"Error fetching sets for fig {fig_id}: {e}")
            return []

        try:
            async with aiohttp.ClientSession() as session:
                # 1. Tier 1: Check SQLite Persistent Cache
                cached_fig_id = database.get_cached_minifig_crossref(minifig_id)
                if cached_fig_id:
                    logger.info(f"Cross-reference cache hit: Catalog '{minifig_id}' -> Rebrickable '{cached_fig_id}'")
                    cached_sets = await _fetch_sets_for_id(session, cached_fig_id)
                    if cached_sets:
                        cached_sets.sort(key=lambda x: x["year"], reverse=True)
                        return cached_sets

                # 2. Tier 2: Direct lookup by minifig_id
                sets = await _fetch_sets_for_id(session, minifig_id)
                if sets:
                    sets.sort(key=lambda x: x["year"], reverse=True)
                    return sets

                # 3. Tier 3: Search Rebrickable by name with Category & Theme Disambiguation
                raw_query = minifig_name or minifig_id
                if raw_query:
                    clean_query = raw_query.split("-")[0].split(",")[0].strip()
                    search_queries = [clean_query]
                    if raw_query != clean_query:
                        search_queries.insert(0, raw_query)

                    for query in search_queries:
                        search_url = f"{cls.BASE_URL}/minifigs/"
                        search_params = {"key": api_key, "search": query}
                        async with session.get(search_url, params=search_params, timeout=10) as resp:
                            if resp.status != 200:
                                continue
                            search_data = await resp.json()
                            results = search_data.get("results", [])
                            if not results:
                                continue

                            # If only 1 result, take it
                            if len(results) == 1:
                                resolved_item = results[0]
                                resolved_fig_id = resolved_item.get("set_num")
                                sets = await _fetch_sets_for_id(session, resolved_fig_id)
                                if sets:
                                    database.save_cached_minifig_crossref(minifig_id, resolved_fig_id, resolved_item.get("name"), category)
                                    sets.sort(key=lambda x: x["year"], reverse=True)
                                    return sets

                            # If an exact full-name match exists
                            exact_match = next((r for r in results if r.get("name", "").strip().lower() == raw_query.strip().lower()), None)
                            if exact_match:
                                resolved_fig_id = exact_match.get("set_num")
                                sets = await _fetch_sets_for_id(session, resolved_fig_id)
                                if sets:
                                    database.save_cached_minifig_crossref(minifig_id, resolved_fig_id, exact_match.get("name"), category)
                                    sets.sort(key=lambda x: x["year"], reverse=True)
                                    return sets

                            # Disambiguate top candidates using Category & Set Theme
                            best_candidate = None
                            best_score = -1
                            best_sets = []
                            cat_lower = (category or "").lower()

                            for cand in results[:6]:
                                cand_fig_num = cand.get("set_num")
                                cand_name = cand.get("name", "")
                                cand_sets = await _fetch_sets_for_id(session, cand_fig_num)
                                if not cand_sets:
                                    continue

                                top_cand_set = cand_sets[0]
                                set_num = top_cand_set.get("set_num")

                                # Check theme via Brickset
                                theme = ""
                                subtheme = ""
                                try:
                                    bs_details = await BricksetClient.get_set_details(set_num)
                                    if bs_details:
                                        theme = bs_details.get("theme", "")
                                        subtheme = bs_details.get("subtheme", "")
                                except Exception as e:
                                    logger.debug(f"Brickset theme check failed for {set_num}: {e}")

                                score = 0
                                theme_lower = theme.lower()
                                subtheme_lower = subtheme.lower()
                                cand_name_lower = cand_name.lower()

                                # Theme and subtheme matching
                                if theme_lower and theme_lower in cat_lower:
                                    score += 50
                                if subtheme_lower and subtheme_lower in cat_lower:
                                    score += 30
                                if cat_lower and any(w in cat_lower for w in theme_lower.split() if len(w) > 3):
                                    score += 20

                                # Minifig naming keywords matching
                                if "big fig" in cand_name_lower and ("big fig" in cat_lower or "big fig" in raw_query.lower()):
                                    score += 40
                                if cand_name_lower == clean_query.lower():
                                    score += 25

                                if score > best_score:
                                    best_score = score
                                    best_candidate = (cand_fig_num, cand)
                                    best_sets = cand_sets

                            # If a candidate scored high enough (>= 40)
                            if best_candidate and best_score >= 40 and best_sets:
                                resolved_fig_id, resolved_item = best_candidate
                                logger.info(
                                    f"Thematically resolved catalog minifig ID '{minifig_id}' to Rebrickable ID "
                                    f"'{resolved_fig_id}' ('{resolved_item.get('name')}') with score {best_score}"
                                )
                                database.save_cached_minifig_crossref(minifig_id, resolved_fig_id, resolved_item.get("name"), category)
                                best_sets.sort(key=lambda x: x["year"], reverse=True)
                                return best_sets

        except Exception as e:
            logger.error(f"Error querying Rebrickable for minifig {minifig_id}: {e}")

        return []

    @classmethod
    async def get_minifigs_in_set(cls, set_number: str) -> List[Dict[str, Any]]:
        """
        Queries Rebrickable API v3 for minifigures included in a set (e.g. '75192-1' or '76972-1').
        Returns a list of minifigures with names, quantities, and image URLs.
        """
        api_key = cls.get_api_key()
        if not api_key:
            return []

        formatted_set_num = set_number if "-" in set_number else f"{set_number}-1"
        url = f"{cls.BASE_URL}/sets/{formatted_set_num}/minifigs/"
        params = {"key": api_key}

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        results = data.get("results", [])
                        minifigs = []
                        for item in results:
                            minifigs.append({
                                "fig_num": item.get("set_num", ""),
                                "name": item.get("set_name", "Unknown Minifigure"),
                                "quantity": item.get("quantity", 1),
                                "img_url": item.get("set_img_url", "")
                            })
                        return minifigs
                    else:
                        logger.warning(f"Rebrickable get_minifigs_in_set status code {resp.status} for {formatted_set_num}")
        except Exception as e:
            logger.error(f"Error querying Rebrickable minifigs for set {set_number}: {e}")

        return []
