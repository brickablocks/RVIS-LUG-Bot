import json
import logging
import aiohttp
from typing import Optional, Dict, Any, List
from config import Config

logger = logging.getLogger("RVIS_BricksetClient")

class BricksetClient:
    BASE_URL = "https://brickset.com/api/v3.asmx"

    @classmethod
    def get_api_key(cls) -> str:
        return Config.BRICKSET_API_KEY

    @classmethod
    async def get_set_details(cls, set_number: str) -> Optional[Dict[str, Any]]:
        """
        Queries Brickset getSets endpoint for set details (MSRP, piece count, high-res image, launch/exit dates).
        """
        api_key = cls.get_api_key()
        if not api_key:
            return None

        # Clean set number (e.g. '75192' -> '75192-1')
        formatted_set_number = set_number if "-" in set_number else f"{set_number}-1"

        url = f"{cls.BASE_URL}/getSets"
        params = {
            "apiKey": api_key,
            "userHash": "",
            "params": json.dumps({"setNumber": formatted_set_number})
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if data.get("status") == "success" and data.get("matches", 0) > 0:
                            return data["sets"][0]
                    else:
                        logger.warning(f"Brickset getSets returned status code {resp.status}")
        except Exception as e:
            logger.error(f"Error querying Brickset getSets for set {set_number}: {e}")

        return None

    @classmethod
    async def get_minifig_details(cls, minifig_id: str) -> Optional[Dict[str, Any]]:
        """
        Queries Brickset getMinifigCollection endpoint for minifigure metadata.
        """
        api_key = cls.get_api_key()
        if not api_key:
            return None

        url = f"{cls.BASE_URL}/getMinifigCollection"
        params = {
            "apiKey": api_key,
            "userHash": "",
            "params": json.dumps({"query": minifig_id})
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if data.get("status") == "success" and data.get("matches", 0) > 0:
                            for fig in data.get("minifigs", []):
                                if fig.get("minifigNumber", "").lower() == minifig_id.lower():
                                    return fig
                            return data["minifigs"][0]
                    else:
                        logger.warning(f"Brickset getMinifigCollection status code {resp.status}")
        except Exception as e:
            logger.error(f"Error querying Brickset getMinifigCollection for {minifig_id}: {e}")

        return None

    @classmethod
    async def resolve_minifig_catalog_id(cls, minifig_name: str, theme: Optional[str] = None) -> Optional[str]:
        """
        Resolves a standard catalog minifigure ID (e.g. 'ani025') from a minifigure name by querying
        Brickset's getMinifigCollection endpoint.
        """
        api_key = cls.get_api_key()
        if not api_key or not minifig_name:
            return None

        clean_name = minifig_name.split(',')[0].split(' - ')[0].strip()
        search_queries = [minifig_name, clean_name]
        url = f"{cls.BASE_URL}/getMinifigCollection"

        try:
            async with aiohttp.ClientSession() as session:
                for query in search_queries:
                    if not query:
                        continue
                    params = {
                        "apiKey": api_key,
                        "userHash": "",
                        "params": json.dumps({"query": query})
                    }
                    async with session.get(url, params=params, timeout=10) as resp:
                        if resp.status == 200:
                            data = await resp.json(content_type=None)
                            if data.get("status") == "success" and data.get("matches", 0) > 0:
                                figs = data.get("minifigs", [])
                                if not figs:
                                    continue

                                # 1. Exact match on full name
                                exact_full = next((f for f in figs if f.get("name", "").lower() == minifig_name.lower()), None)
                                if exact_full and exact_full.get("minifigNumber"):
                                    return exact_full.get("minifigNumber")

                                # 2. Exact match on clean name
                                exact_clean = next((f for f in figs if f.get("name", "").lower() == clean_name.lower()), None)
                                if exact_clean and exact_clean.get("minifigNumber"):
                                    return exact_clean.get("minifigNumber")

                                # 3. Match theme/category if provided
                                if theme:
                                    theme_match = next((f for f in figs if theme.lower() in f.get("category", "").lower()), None)
                                    if theme_match and theme_match.get("minifigNumber"):
                                        return theme_match.get("minifigNumber")

                                # 4. Fallback to first result's minifigNumber
                                if figs[0].get("minifigNumber"):
                                    return figs[0].get("minifigNumber")
        except Exception as e:
            logger.error(f"Error resolving catalog minifig ID for '{minifig_name}': {e}")

        return None

    @classmethod
    async def get_instructions(cls, set_number: str) -> List[Dict[str, Any]]:
        """
        Queries Brickset getInstructions2 endpoint for PDF building instruction URLs.
        """
        api_key = cls.get_api_key()
        if not api_key:
            return []

        formatted_set_number = set_number if "-" in set_number else f"{set_number}-1"

        url = f"{cls.BASE_URL}/getInstructions2"
        params = {
            "apiKey": api_key,
            "setNumber": formatted_set_number
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if data.get("status") == "success":
                            return data.get("instructions", [])
        except Exception as e:
            logger.error(f"Error querying Brickset getInstructions2 for set {set_number}: {e}")

        return []

    @classmethod
    async def get_additional_images(cls, set_id: int) -> List[Dict[str, Any]]:
        """
        Queries Brickset getAdditionalImages endpoint for high-resolution alternate product photos.
        """
        api_key = cls.get_api_key()
        if not api_key or not set_id:
            return []

        url = f"{cls.BASE_URL}/getAdditionalImages"
        params = {
            "apiKey": api_key,
            "setID": str(set_id)
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        if data.get("status") == "success":
                            return data.get("additionalImages", [])
        except Exception as e:
            logger.error(f"Error querying Brickset getAdditionalImages for setID {set_id}: {e}")

        return []
