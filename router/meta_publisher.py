import logging
import aiohttp
import json
import asyncio
import time
from typing import Optional, Dict, Any, List

from config import Config

logger = logging.getLogger("RVIS_MetaPublisher")

class MetaPublisher:
    """Handles direct automated posting to Facebook Page, Instagram Business, and Meta Threads APIs."""

    _dispatch_lock: Optional[asyncio.Lock] = None
    _last_dispatch_time: float = 0.0

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        if cls._dispatch_lock is None:
            cls._dispatch_lock = asyncio.Lock()
        return cls._dispatch_lock


    @classmethod
    async def _get_page_access_token(cls, session: aiohttp.ClientSession, page_id: str, system_token: str) -> str:
        """Retrieves official Page Access Token for Facebook Page to bypass publish_actions deprecation."""
        try:
            url = f"https://graph.facebook.com/v19.0/{page_id}?fields=access_token&access_token={system_token}"
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    page_token = data.get("access_token")
                    if page_token:
                        return page_token
                else:
                    err_txt = await resp.text()
                    if "Session has expired" in err_txt or "code\":190" in err_txt:
                        logger.error("CRITICAL: META_SYSTEM_USER_TOKEN has EXPIRED! Please generate a new Never-Expiring System User Token in Meta Business Manager and update META_SYSTEM_USER_TOKEN in .env.")
                    else:
                        logger.error(f"Facebook Page Access Token Fetch Error (HTTP {resp.status}): {err_txt}")
        except Exception as e:
            logger.error(f"Exception fetching Page Access Token: {e}")
        return system_token

    @classmethod
    async def publish_facebook(cls, caption: str, image_url: Optional[Any] = None, link_url: Optional[str] = None) -> bool:
        """Publishes post or photo(s) to Facebook Page via Meta Graph API."""
        page_id = Config.META_PAGE_ID
        token = Config.META_SYSTEM_USER_TOKEN

        if not page_id or not token:
            logger.info("ℹ️ Facebook Meta credentials not configured in .env; skipping Facebook publish.")
            return False

        urls = []
        if isinstance(image_url, list):
            urls = [u for u in image_url if isinstance(u, str) and u][:4]
        elif isinstance(image_url, str) and image_url:
            urls = [image_url]

        try:
            async with aiohttp.ClientSession() as session:
                active_token = await cls._get_page_access_token(session, page_id, token)

                if len(urls) > 1:
                    # Multi-photo Facebook Page Post
                    attached_media = []
                    for img_u in urls:
                        photo_url = f"https://graph.facebook.com/v19.0/{page_id}/photos"
                        photo_payload = {
                            "url": img_u,
                            "published": "false",
                            "access_token": active_token
                        }
                        async with session.post(photo_url, data=photo_payload, timeout=20) as resp:
                            if resp.status == 200:
                                p_data = await resp.json()
                                p_id = p_data.get("id")
                                if p_id:
                                    attached_media.append({"media_fbid": p_id})
                            else:
                                err = await resp.text()
                                logger.error(f"Facebook Multi-photo Container Error (HTTP {resp.status}): {err}")

                    if attached_media:
                        feed_url = f"https://graph.facebook.com/v19.0/{page_id}/feed"
                        feed_payload = {
                            "message": caption,
                            "attached_media": json.dumps(attached_media),
                            "access_token": active_token
                        }
                        async with session.post(feed_url, data=feed_payload, timeout=20) as f_resp:
                            if f_resp.status == 200:
                                f_data = await f_resp.json()
                                logger.info(f"Successfully published multi-photo post to Facebook Page: {f_data.get('id') or f_data.get('post_id')}")
                                return True
                            else:
                                err = await f_resp.text()
                                logger.error(f"Facebook Graph API Multi-photo Error (HTTP {f_resp.status}): {err}")
                                return False
                    else:
                        logger.error("Facebook Multi-photo Publish Failed: No photo containers were successfully uploaded.")
                        return False
                elif len(urls) == 1:
                    url = f"https://graph.facebook.com/v19.0/{page_id}/photos"
                    payload = {
                        "url": urls[0],
                        "caption": caption,
                        "access_token": active_token
                    }
                else:
                    url = f"https://graph.facebook.com/v19.0/{page_id}/feed"
                    payload = {
                        "message": caption,
                        "access_token": active_token
                    }
                    clean_link = link_url.strip() if link_url else ""
                    if (
                        clean_link
                        and "discord.com/channels/" not in clean_link
                        and "discordapp.com/channels/" not in clean_link
                        and clean_link != Config.DISCORD_VANITY_INVITE_URL
                        and not (Config.DISCORD_VANITY_INVITE_URL and clean_link.rstrip("/") == Config.DISCORD_VANITY_INVITE_URL.rstrip("/"))
                    ):
                        payload["link"] = clean_link

                async with session.post(url, data=payload, timeout=20) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        logger.info(f"Successfully published post to Facebook Page: {data.get('id') or data.get('post_id')}")
                        return True
                    else:
                        err = await resp.text()
                        logger.error(f"Facebook Graph API Error (HTTP {resp.status}): {err}")
                        return False
        except Exception as e:
            logger.error(f"Error publishing to Facebook Page: {e}")
            return False

    @classmethod
    async def publish_instagram(cls, caption: str, image_url: Any) -> bool:
        """Publishes single photo or multi-photo Carousel (up to 4 photos) to Instagram Business Account."""
        ig_user_id = Config.META_IG_USER_ID
        token = Config.META_SYSTEM_USER_TOKEN

        if not ig_user_id or not token:
            logger.info("ℹ️ Instagram Meta credentials not configured in .env; skipping Instagram publish.")
            return False

        urls = []
        if isinstance(image_url, list):
            urls = [u for u in image_url if isinstance(u, str) and u][:4]
        elif isinstance(image_url, str) and image_url:
            urls = [image_url]

        if not urls:
            logger.warning("Instagram requires at least one valid image URL; skipping Instagram publish.")
            return False

        try:
            async with aiohttp.ClientSession() as session:
                if len(urls) > 1:
                    children_ids = []
                    for img_u in urls:
                        item_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media"
                        item_payload = {
                            "image_url": img_u,
                            "is_carousel_item": "true",
                            "access_token": token
                        }
                        async with session.post(item_url, data=item_payload, timeout=20) as resp:
                            if resp.status == 200:
                                item_data = await resp.json()
                                item_id = item_data.get("id")
                                if item_id:
                                    children_ids.append(item_id)
                            else:
                                err = await resp.text()
                                logger.error(f"Instagram Carousel Item Creation Error (HTTP {resp.status}): {err}")

                    if children_ids:
                        carousel_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media"
                        carousel_payload = {
                            "media_type": "CAROUSEL",
                            "caption": caption,
                            "children": ",".join(children_ids),
                            "access_token": token
                        }
                        async with session.post(carousel_url, data=carousel_payload, timeout=20) as c_resp:
                            if c_resp.status == 200:
                                c_data = await c_resp.json()
                                container_id = c_data.get("id")
                            else:
                                err = await c_resp.text()
                                logger.error(f"Instagram Carousel Container Creation Error (HTTP {c_resp.status}): {err}")
                                return False
                    else:
                        logger.error("Instagram Carousel Publish Failed: No carousel item containers were created.")
                        return False
                else:
                    create_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media"
                    create_payload = {
                        "image_url": urls[0],
                        "caption": caption,
                        "access_token": token
                    }
                    async with session.post(create_url, data=create_payload, timeout=20) as resp:
                        if resp.status != 200:
                            err = await resp.text()
                            logger.error(f"Instagram Container Creation Error (HTTP {resp.status}): {err}")
                            return False
                        data = await resp.json()
                        container_id = data.get("id")

                publish_url = f"https://graph.facebook.com/v19.0/{ig_user_id}/media_publish"
                publish_payload = {
                    "creation_id": container_id,
                    "access_token": token
                }
                async with session.post(publish_url, data=publish_payload, timeout=20) as pub_resp:
                    if pub_resp.status == 200:
                        pub_data = await pub_resp.json()
                        logger.info(f"Successfully published post to Instagram Business: {pub_data.get('id')}")
                        return True
                    else:
                        err = await pub_resp.text()
                        logger.error(f"Instagram Media Publish Error (HTTP {pub_resp.status}): {err}")
                        return False
        except Exception as e:
            logger.error(f"Error publishing to Instagram: {e}")
            return False

    @classmethod
    async def publish_threads(cls, caption: str, image_url: Optional[Any] = None) -> bool:
        """Publishes thread post or multi-photo Carousel (up to 4 photos) to Meta Threads API."""
        threads_token = Config.META_THREADS_ACCESS_TOKEN
        threads_id = Config.META_THREADS_USER_ID or "me"

        if not threads_token:
            logger.info("ℹ️ Meta Threads credentials not configured in .env (requires META_THREADS_ACCESS_TOKEN); skipping Threads publish.")
            return False

        urls = []
        if isinstance(image_url, list):
            urls = [u for u in image_url if isinstance(u, str) and u][:4]
        elif isinstance(image_url, str) and image_url:
            urls = [image_url]

        base_url = "https://graph.threads.net/v1.0"
        try:
            async with aiohttp.ClientSession() as session:
                creation_id = None

                if len(urls) > 1:
                    children_ids = []
                    for img_u in urls:
                        item_url = f"{base_url}/{threads_id}/threads"
                        item_payload = {
                            "media_type": "IMAGE",
                            "image_url": img_u,
                            "is_carousel_item": "true",
                            "access_token": threads_token
                        }
                        async with session.post(item_url, data=item_payload, timeout=20) as resp:
                            if resp.status == 200:
                                item_data = await resp.json()
                                item_id = item_data.get("id")
                                if item_id:
                                    children_ids.append(item_id)
                            else:
                                err = await resp.text()
                                if "Cannot parse access token" in err or "code\":190" in err:
                                    logger.warning("Threads API Notice: META_THREADS_ACCESS_TOKEN is invalid or lacks Threads API authorization in Meta Developer Portal.")
                                    return False
                                logger.error(f"Threads Carousel Item Creation Error (HTTP {resp.status}): {err}")
                                return False

                    if children_ids:
                        create_url = f"{base_url}/{threads_id}/threads"
                        create_payload = {
                            "media_type": "CAROUSEL",
                            "text": caption[:490],
                            "children": ",".join(children_ids),
                            "access_token": threads_token
                        }
                        async with session.post(create_url, data=create_payload, timeout=20) as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                creation_id = data.get("id")
                            else:
                                err = await resp.text()
                                logger.warning(f"Threads Carousel Container Error (HTTP {resp.status}): {err}")
                                return False
                    else:
                        return False
                else:
                    create_url = f"{base_url}/{threads_id}/threads"
                    create_payload: Dict[str, Any] = {
                        "text": caption[:490],
                        "access_token": threads_token
                    }
                    if len(urls) == 1:
                        create_payload["media_type"] = "IMAGE"
                        create_payload["image_url"] = urls[0]
                    else:
                        create_payload["media_type"] = "TEXT"

                    async with session.post(create_url, data=create_payload, timeout=20) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            creation_id = data.get("id")
                        else:
                            err = await resp.text()
                            if "Cannot parse access token" in err or "code\":190" in err:
                                logger.warning("Threads API Notice: META_THREADS_ACCESS_TOKEN is invalid or lacks Threads API authorization in Meta Developer Portal.")
                                return False
                            logger.warning(f"Threads Container Creation Error (HTTP {resp.status}): {err}")
                            return False

                if creation_id:
                    publish_url = f"{base_url}/{threads_id}/threads_publish"
                    publish_payload = {
                        "creation_id": creation_id,
                        "access_token": threads_token
                    }
                    async with session.post(publish_url, data=publish_payload, timeout=20) as pub_resp:
                        if pub_resp.status == 200:
                            pub_data = await pub_resp.json()
                            logger.info(f"Successfully published post to Meta Threads: {pub_data.get('id')}")
                            return True
                        else:
                            err = await pub_resp.text()
                            logger.error(f"Threads Media Publish Error (HTTP {pub_resp.status}): {err}")
                            return False

                return False
        except Exception as e:
            logger.error(f"Error publishing to Meta Threads: {e}")
            return False

    @classmethod
    async def publish_via_make_webhook(cls, payload: Dict[str, Any], target_url: Optional[str] = None) -> bool:
        """
        Dispatches JSON payload to the Make.com webhook scenario for Meta platform publishing.
        Includes x-make-apikey header authentication, 15s rate limiting between calls, and 3x retries.
        """
        webhook_url = target_url or Config.MAKE_WEBHOOK_URL
        auth_token = Config.MAKE_WEBHOOK_AUTH_TOKEN

        if not webhook_url:
            logger.warning("Target webhook URL not configured in .env; skipping Make.com social webhook dispatch.")
            return False


        headers = {
            "Content-Type": "application/json"
        }
        if auth_token:
            headers["x-make-apikey"] = auth_token
            if "auth_token" not in payload:
                payload["auth_token"] = auth_token

        lock = cls._get_lock()
        async with lock:
            now = time.time()
            elapsed = now - cls._last_dispatch_time
            MIN_INTERVAL = 15.0  # Safe rate limit for Make.com free plan

            if elapsed < MIN_INTERVAL:
                wait_time = MIN_INTERVAL - elapsed
                logger.info(f"Rate limiting Make.com webhook: waiting {wait_time:.1f}s before sending next payload.")
                await asyncio.sleep(wait_time)

            cls._last_dispatch_time = time.time()

            max_retries = 3
            backoff = 2

            for attempt in range(1, max_retries + 1):
                try:
                    async with aiohttp.ClientSession() as session:
                        async with session.post(webhook_url, json=payload, headers=headers, timeout=25) as resp:
                            if resp.status in (200, 201, 202, 204):
                                logger.info(f"Successfully dispatched social post payload to Make.com Webhook (HTTP {resp.status})")
                                return True
                            else:
                                err_body = await resp.text()
                                logger.warning(f"Make.com Webhook returned status HTTP {resp.status} on attempt {attempt}/{max_retries}: {err_body}")
                except Exception as e:
                    logger.warning(f"Make.com Webhook request attempt {attempt}/{max_retries} failed: {e}")

                if attempt < max_retries:
                    await asyncio.sleep(backoff)
                    backoff *= 2

            logger.error("Failed to dispatch social post payload to Make.com Webhook after all retry attempts.")
            return False



