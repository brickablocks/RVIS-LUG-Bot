import logging
import aiohttp
from datetime import datetime
from typing import Optional, Dict, Any

from config import Config

import io
try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    Image = None
    HAS_PIL = False

logger = logging.getLogger("RVIS_BlueskyPublisher")

def compress_image_bytes(img_bytes: bytes, max_bytes: int = 1800000) -> bytes:
    """Compresses image bytes in-memory to fit strictly under Bluesky's 2MB blob limit."""
    if not HAS_PIL or len(img_bytes) <= max_bytes:
        return img_bytes
    try:
        image = Image.open(io.BytesIO(img_bytes))
        if image.mode in ("RGBA", "P"):
            image = image.convert("RGB")
        quality = 85
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=quality, optimize=True)
        compressed = output.getvalue()
        while len(compressed) > max_bytes and quality > 30:
            quality -= 15
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=quality, optimize=True)
            compressed = output.getvalue()
        logger.info(f"Compressed image from {len(img_bytes):,} bytes to {len(compressed):,} bytes for Bluesky 2MB limit.")
        return compressed
    except Exception as e:
        logger.warning(f"Could not compress image for Bluesky: {e}")
        return img_bytes

class BlueskyPublisher:
    """Handles direct automated posting to Bluesky via AT Protocol Graph API."""

    @classmethod
    async def publish(cls, author_name: str, caption: str, link_url: Optional[str] = None, image_url: Optional[Any] = None) -> bool:
        """
        Publishes a post with native photo embeds to Bluesky.
        image_url can be a single URL string or a list of image URLs (up to 4).
        Returns True on success, False on failure or missing credentials.
        """
        handle = Config.BLUESKY_HANDLE
        app_password = Config.BLUESKY_APP_PASSWORD

        if not handle or not app_password or app_password == "your_app_password_here":
            logger.info("ℹ️ Bluesky credentials not configured in .env; skipping Bluesky publish.")
            return False

        # Convert image_url parameter to a list of up to 4 URLs
        image_urls = []
        if isinstance(image_url, list):
            image_urls = [u for u in image_url if isinstance(u, str) and u][:4]
        elif isinstance(image_url, str) and image_url:
            image_urls = [image_url]

        try:
            async with aiohttp.ClientSession() as session:
                # 1. Create Session
                session_url = "https://bsky.social/xrpc/com.atproto.server.createSession"
                session_payload = {
                    "identifier": handle.lstrip("@"),
                    "password": app_password
                }
                async with session.post(session_url, json=session_payload, timeout=15) as resp:
                    if resp.status != 200:
                        err_text = await resp.text()
                        logger.error(f"Bluesky session auth failed (HTTP {resp.status}): {err_text}")
                        return False
                    session_data = await resp.json()
                    access_jwt = session_data.get("accessJwt")
                    did = session_data.get("did")

                headers = {
                    "Authorization": f"Bearer {access_jwt}"
                }

                blob_refs = []
                # 2. Download photo bytes & Upload Blobs (up to 4 images for Bluesky limit)
                for img_u in image_urls:
                    try:
                        async with session.get(img_u, timeout=15) as img_resp:
                            if img_resp.status == 200:
                                raw_bytes = await img_resp.read()
                                img_bytes = compress_image_bytes(raw_bytes)
                                content_type = "image/jpeg"

                                upload_url = "https://bsky.social/xrpc/com.atproto.repo.uploadBlob"
                                upload_headers = {
                                    **headers,
                                    "Content-Type": content_type
                                }

                                async with session.post(upload_url, data=img_bytes, headers=upload_headers, timeout=20) as upload_resp:
                                    if upload_resp.status == 200:
                                        upload_data = await upload_resp.json()
                                        blob_ref = upload_data.get("blob")
                                        if blob_ref:
                                            blob_refs.append(blob_ref)
                                    else:
                                        logger.warning(f"Failed to upload image blob to Bluesky (HTTP {upload_resp.status})")
                    except Exception as e:
                        logger.error(f"Error processing photo for Bluesky: {e}")

                # 3. Format Caption text (Cap at 290 chars for Bluesky limits)
                text_content = f"Post by {author_name}"
                if caption:
                    clean_caption = caption.strip()
                    if len(clean_caption) > 180:
                        clean_caption = clean_caption[:177] + "..."
                    text_content = f"{clean_caption}\n\nVia {author_name}"
                
                if link_url:
                    clean_link = link_url.strip()
                    if (
                        "discord.com/channels/" not in clean_link
                        and "discordapp.com/channels/" not in clean_link
                        and clean_link != Config.DISCORD_VANITY_INVITE_URL
                        and not (Config.DISCORD_VANITY_INVITE_URL and clean_link.rstrip("/") == Config.DISCORD_VANITY_INVITE_URL.rstrip("/"))
                    ):
                        text_content += f"\n{clean_link}"

                # Append hashtags dynamically based on available character room
                available_tags = [t for t in Config.LUG_DEFAULT_HASHTAGS.split() if t.startswith("#")] + ["#AFOL", "#LEGO", "#LegoDeals", "#LegoClearance", "#LegoDealAlert"]
                tag_str = ""
                for tag in available_tags:
                    candidate = f"{tag_str} {tag}".strip()
                    if len(f"{text_content}\n{candidate}") <= 290:
                        tag_str = candidate
                    else:
                        break

                if tag_str:
                    text_content += f"\n{tag_str}"

                # 4. Construct Record
                now_str = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                record: Dict[str, Any] = {
                    "$type": "app.bsky.feed.post",
                    "text": text_content,
                    "createdAt": now_str
                }

                # Attach Native Image Embeds (up to 4 photos)
                if blob_refs:
                    record["embed"] = {
                        "$type": "app.bsky.embed.images",
                        "images": [
                            {
                                "alt": f"Photo {idx + 1} shared by {author_name}",
                                "image": b_ref
                            }
                            for idx, b_ref in enumerate(blob_refs)
                        ]
                    }

                # 5. Create Record
                post_url = "https://bsky.social/xrpc/com.atproto.repo.createRecord"
                post_payload = {
                    "repo": did,
                    "collection": "app.bsky.feed.post",
                    "record": record
                }

                async with session.post(post_url, json=post_payload, headers=headers, timeout=15) as post_resp:
                    if post_resp.status == 200:
                        post_data = await post_resp.json()
                        uri = post_data.get("uri", "")
                        logger.info(f"Successfully published post to Bluesky (@{handle}): {uri}")
                        return True
                    else:
                        err_body = await post_resp.text()
                        logger.error(f"Bluesky createRecord failed (HTTP {post_resp.status}): {err_body}")
                        return False

        except Exception as e:
            logger.error(f"Error publishing to Bluesky: {e}", exc_info=True)
            return False
