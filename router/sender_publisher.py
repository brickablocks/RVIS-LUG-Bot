import logging
import aiohttp
from typing import List, Dict, Any, Optional
from config import Config

logger = logging.getLogger("RVIS_SenderPublisher")

class SenderPublisher:
    """Handles communications with Sender.net API v2 for fetching subscriber groups and creating draft campaigns."""
    
    BASE_URL = "https://api.sender.net/v2"

    @classmethod
    def _get_headers(cls) -> Dict[str, str]:
        token = Config.SENDER_API_KEY.strip()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        }

    @classmethod
    async def get_groups(cls) -> List[Dict[str, Any]]:
        """
        Fetches subscriber groups from Sender.net API v2.
        Returns a list of dicts with 'id' and 'title'.
        """
        if not Config.SENDER_API_KEY:
            logger.warning("SENDER_API_KEY is missing. Cannot fetch Sender.net subscriber groups.")
            return []

        url = f"{cls.BASE_URL}/groups"
        headers = cls._get_headers()

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=headers, timeout=15) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        groups = data.get("data", [])
                        logger.info(f"Successfully retrieved {len(groups)} subscriber groups from Sender.net.")
                        return [{"id": g.get("id"), "title": g.get("title", g.get("name", "Unnamed Group"))} for g in groups]
                    else:
                        err_text = await resp.text()
                        logger.error(f"Failed to fetch Sender.net groups (HTTP {resp.status}): {err_text}")
                        return []
        except Exception as e:
            logger.error(f"Error connecting to Sender.net API (/groups): {e}")
            return []

    @classmethod
    async def create_campaign(
        cls,
        title: str,
        subject: str,
        html_content: str,
        group_ids: Optional[List[str]] = None,
        preview_text: Optional[str] = None,
        from_name: Optional[str] = None,
        from_email: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Creates a draft campaign in Sender.net via POST /v2/campaigns.
        """
        if not Config.SENDER_API_KEY:
            logger.error("Cannot create Sender.net campaign: SENDER_API_KEY is not set.")
            return None

        url = f"{cls.BASE_URL}/campaigns"
        headers = cls._get_headers()

        sender_email = from_email or Config.SENDER_FROM_EMAIL
        sender_name = from_name or Config.SENDER_FROM_NAME or Config.LUG_NAME

        payload: Dict[str, Any] = {
            "title": title,
            "subject": subject,
            "from_name": sender_name,
            "from_email": sender_email,
            "from": sender_email,
            "reply_to": sender_email,
            "content_type": "html",
            "html": html_content,
            "content": html_content
        }

        if group_ids:
            payload["groups"] = group_ids

        if preview_text:
            payload["preheader"] = preview_text

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, headers=headers, timeout=30) as resp:
                    if resp.status in (200, 201):
                        result = await resp.json()
                        campaign_data = result.get("data", result)
                        campaign_id = campaign_data.get("id", "created")
                        logger.info(f"Successfully created Sender.net draft campaign (ID: {campaign_id}).")
                        return {"success": True, "id": campaign_id, "data": campaign_data}
                    else:
                        err_text = await resp.text()
                        logger.error(f"Sender.net campaign creation failed (HTTP {resp.status}): {err_text}")
                        return {"success": False, "status": resp.status, "error": err_text}
        except Exception as e:
            logger.error(f"Exception creating Sender.net campaign: {e}")
            return {"success": False, "error": str(e)}
