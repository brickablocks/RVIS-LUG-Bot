import aiohttp
import logging
from typing import Dict, Any, Optional
from config import Config

logger = logging.getLogger("RVIS_WebhookDispatcher")

class WebhookDispatcher:
    _session: Optional[aiohttp.ClientSession] = None

    @classmethod
    async def get_session(cls) -> aiohttp.ClientSession:
        """Returns a singleton aiohttp ClientSession."""
        if cls._session is None or cls._session.closed:
            cls._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5))
        return cls._session

    @classmethod
    async def close_session(cls):
        """Closes the aiohttp ClientSession cleanly on shutdown."""
        if cls._session and not cls._session.closed:
            await cls._session.close()
            logger.info("Closed aiohttp WebhookDispatcher session.")

    @classmethod
    async def dispatch(cls, event_type: str, raw_payload: Dict[str, Any], webhook_url: Optional[str] = None):
        """
        Intercepts events, builds structured JSON payload using match/case,
        and posts to target webhook endpoint asynchronously without blocking.
        """
        if not Config.is_feature_enabled("MAKE_WEBHOOK", raw_payload.get("guild_id")):
            return
        if not Config.is_feature_enabled("MAKE_WEBHOOK", raw_payload.get("guild_id")):
            return
        target_url = webhook_url or Config.MAKE_WEBHOOK_URL
        if not target_url:
            return  # No webhook URL configured

        # Python 3.10+ match/case event payload router
        match event_type:
            case "message_create":
                raw_images = raw_payload.get("image_urls") or []
                if not raw_images and raw_payload.get("image_url"):
                    raw_images = [raw_payload.get("image_url")]

                img_urls = [u for u in raw_images if isinstance(u, str) and u][:4]
                single_img = img_urls[0] if img_urls else ""
                raw_content = raw_payload.get("content", "").strip()
                author_str = raw_payload.get("author", "")
                # Build attribution line
                attribution = (
                    f"\n\n- Posted by {author_str}\n\n"
                    f"{Config.LUG_DEFAULT_HASHTAGS}"
                )

                formatted_content = f"{raw_content}{attribution}" if raw_content else attribution.strip()

                payload = {
                    "event": "message_create",
                    "message_id": str(raw_payload.get("message_id")),
                    "post_id": str(raw_payload.get("message_id")),
                    "author": author_str,
                    "content": formatted_content,
                    "image_url": single_img,
                    "guild_id": str(raw_payload.get("guild_id")),
                    "guild_name": raw_payload.get("guild_name"),
                    "photos": [{"type": "url", "url": u, "image_url": u} for u in img_urls],
                    "raw_fields": {
                        "title": f"MOC by {author_str}",
                        "caption": formatted_content,
                        "approved_summary": formatted_content,
                        "hashtags": Config.LUG_DEFAULT_HASHTAGS or "#legomoc #afol"
                    },
                    "formatted_text": {
                        "facebook": formatted_content,
                        "instagram": formatted_content,
                        "threads": formatted_content
                    },
                    "media": {
                        "photo_count": len(img_urls),
                        "single_photo_url": single_img,
                        "image_urls": img_urls,
                        "facebook_photos": [{"type": "url", "url": u} for u in img_urls],
                        "instagram_photos": [{"media_type": "IMAGE", "image_url": u, "imageUrl": u, "url": u} for u in img_urls],
                        "link_url": ""
                    },
                    "target_platforms": {
                        "facebook": True,
                        "instagram": True,
                        "threads": True
                    }
                }
            case "reaction_add":
                payload = {
                    "event": "reaction_add",
                    "message_id": str(raw_payload.get("message_id")),
                    "user_id": str(raw_payload.get("user_id")),
                    "emoji": str(raw_payload.get("emoji")),
                    "guild_id": str(raw_payload.get("guild_id"))
                }
            case "achievement_unlocked":
                payload = {
                    "event": "achievement_unlocked",
                    "user_id": str(raw_payload.get("user_id")),
                    "username": raw_payload.get("username"),
                    "achievement_id": raw_payload.get("achievement_id"),
                    "achievement_name": raw_payload.get("achievement_name"),
                    "role_awarded": raw_payload.get("role_awarded"),
                    "guild_id": str(raw_payload.get("guild_id"))
                }
            case "voice_state":
                payload = {
                    "event": "voice_state",
                    "user_id": str(raw_payload.get("user_id")),
                    "channel_id": str(raw_payload.get("channel_id")),
                    "duration_seconds": raw_payload.get("duration_seconds", 0),
                    "guild_id": str(raw_payload.get("guild_id"))
                }
            case _:
                payload = {
                    "event": event_type,
                    "data": raw_payload
                }

        # Fire-and-forget asynchronous POST request with strict exception safety
        try:
            auth_token = Config.MAKE_WEBHOOK_AUTH_TOKEN
            headers = {"Content-Type": "application/json"}
            if auth_token:
                headers["x-make-apikey"] = auth_token
                if isinstance(payload, dict) and "auth_token" not in payload:
                    payload["auth_token"] = auth_token

            session = await cls.get_session()
            async with session.post(target_url, json=payload, headers=headers) as resp:
                if resp.status in (200, 201, 202, 204):
                    logger.debug(f"Webhook dispatched successfully for event '{event_type}' (Status: {resp.status})")
                else:
                    logger.warning(f"Webhook endpoint returned non-200 status code: {resp.status}")
        except Exception as e:
            logger.error(f"Non-blocking webhook dispatch failed for event '{event_type}': {e}")
