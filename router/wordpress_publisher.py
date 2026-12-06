import io
import logging
import aiohttp
import base64
import re
from datetime import datetime
from typing import List, Dict, Any, Optional

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

from config import Config

logger = logging.getLogger("RVIS_WordPressPublisher")

def compress_image_bytes(img_bytes: bytes, max_width: int = 1200, quality: int = 80, enforce_instagram_aspect: bool = True) -> tuple[bytes, str]:
    """Resizes large images to max width 1200px, normalizes aspect ratio to Instagram bounds (0.80 <= aspect <= 1.91), and encodes to 80% JPEG."""
    if not HAS_PIL or not img_bytes:
        return img_bytes, "image/jpeg"
    try:
        image = Image.open(io.BytesIO(img_bytes))
        if image.mode in ("RGBA", "P"):
            image = image.convert("RGB")

        orig_w, orig_h = image.size

        if enforce_instagram_aspect and orig_h > 0 and orig_w > 0:
            aspect = orig_w / float(orig_h)
            # Instagram supported range: 0.80 (4:5 portrait) to 1.91 (1.91:1 landscape)
            if aspect < 0.80 or aspect > 1.91:
                target_aspect = 0.80 if aspect < 0.80 else 1.91
                if aspect < 0.80:
                    # Too tall (vertical): calculate new canvas width to achieve 0.80 ratio
                    target_w = int(orig_h * target_aspect)
                    target_h = orig_h
                else:
                    # Too wide (panoramic): calculate new canvas height to achieve 1.91 ratio
                    target_w = orig_w
                    target_h = int(orig_w / target_aspect)

                # Create neutral white background canvas and center-fit image
                canvas = Image.new("RGB", (target_w, target_h), (255, 255, 255))
                offset_x = (target_w - orig_w) // 2
                offset_y = (target_h - orig_h) // 2
                canvas.paste(image, (offset_x, offset_y))
                image = canvas
                orig_w, orig_h = image.size

        if orig_w > max_width:
            ratio = max_width / float(orig_w)
            new_h = int(orig_h * ratio)
            image = image.resize((max_width, new_h), Image.Resampling.LANCZOS)

        out_buf = io.BytesIO()
        image.save(out_buf, format="JPEG", quality=quality, optimize=True)
        compressed = out_buf.getvalue()
        logger.info(f"Compressed image payload from {len(img_bytes):,} bytes to {len(compressed):,} bytes (dimensions: {image.width}x{image.height}).")
        return compressed, "image/jpeg"
    except Exception as e:
        logger.warning(f"Image compression failed ({e}). Returning original image bytes.")
        return img_bytes, "image/jpeg"

CATEGORY_TITLES = {
    "MOC": "Member MOCs & Custom Builds",
    "News": "LUG & LEGO Community News",
    "Build Challenge": "Build Challenges & Contests",
    "Deal Alert": "Deal Alerts & Sales",
    "Event": "Upcoming Events & Displays",
    "Other": "Community Updates"
}

class WordPressPublisher:
    """Handles uploading media to WordPress Media Library and creating categorized blog digests via WordPress REST API."""
    _media_cache: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def _get_auth_header(cls) -> Dict[str, str]:
        username = Config.WP_USERNAME
        password = Config.WP_APP_PASSWORD
        credentials = f"{username}:{password}"
        token = base64.b64encode(credentials.encode("utf-8")).decode("utf-8")
        return {"Authorization": f"Basic {token}"}

    @classmethod
    async def upload_media_from_url(cls, session: aiohttp.ClientSession, image_url: str) -> Optional[Dict[str, Any]]:
        """Downloads an image from URL and uploads it to WordPress Media Library. Returns attachment dict or None."""
        if not image_url or not Config.WP_APP_PASSWORD:
            return None

        # Check in-memory cache to prevent duplicate uploads
        if image_url in cls._media_cache:
            logger.info(f"Reusing cached WordPress Media upload for URL: {image_url}")
            return cls._media_cache[image_url]

        wp_media_url = f"{Config.WP_SITE_URL.rstrip('/')}/wp-json/wp/v2/media"
        headers = cls._get_auth_header()

        try:
            # 1. Download image bytes
            async with session.get(image_url, timeout=20) as img_resp:
                if img_resp.status != 200:
                    logger.warning(f"Could not download image for WP media library upload: HTTP {img_resp.status}")
                    return None
                raw_bytes = await img_resp.read()
                filename = image_url.split("/")[-1].split("?")[0] or "lug_image.jpg"
                if not filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    filename += ".jpg"

                # Compress image weight to prevent bloated payloads
                img_bytes, content_type = compress_image_bytes(raw_bytes)

            # 2. Upload binary file to WordPress REST API
            upload_headers = {
                **headers,
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Content-Type": content_type
            }

            async with session.post(wp_media_url, data=img_bytes, headers=upload_headers, timeout=30) as upload_resp:
                if upload_resp.status in (200, 201):
                    media_data = await upload_resp.json()
                    media_id = media_data.get("id")
                    local_url = media_data.get("source_url")
                    logger.info(f"Successfully uploaded photo to WordPress Media Library (ID: {media_id}): {local_url}")
                    result = {"id": media_id, "url": local_url}
                    cls._media_cache[image_url] = result
                    return result
                else:
                    err = await upload_resp.text()
                    logger.error(f"WordPress Media Upload failed (HTTP {upload_resp.status}): {err}")
                    return None
        except Exception as e:
            logger.error(f"Error uploading media to WordPress: {e}")
            return None

    @classmethod
    async def _get_or_create_tag_ids(cls, session: aiohttp.ClientSession, tag_names: List[str]) -> List[int]:
        """
        Resolves a list of tag names (e.g. ['legomoc', 'afol']) to WordPress tag IDs.
        Queries /wp-json/wp/v2/tags and creates missing tags if necessary.
        """
        if not tag_names or not Config.WP_APP_PASSWORD:
            return []

        site_url = Config.WP_SITE_URL.rstrip('/')
        tags_url = f"{site_url}/wp-json/wp/v2/tags"
        headers = cls._get_auth_header()
        tag_ids = []

        # Deduplicate & sanitize tag names (lowercase, strip # and spaces)
        clean_tags = list(dict.fromkeys(
            t.lstrip("#").strip().lower() for t in tag_names if t and t.lstrip("#").strip()
        ))

        for name in clean_tags:
            try:
                # 1. Search existing tag
                async with session.get(tags_url, params={"search": name}, headers=headers, timeout=15) as resp:
                    if resp.status == 200:
                        existing = await resp.json()
                        matched = False
                        if isinstance(existing, list):
                            for tag_obj in existing:
                                if tag_obj.get("name", "").lower() == name or tag_obj.get("slug", "").lower() == name:
                                    tag_ids.append(tag_obj["id"])
                                    matched = True
                                    break
                        if matched:
                            continue

                # 2. If tag not found, create new tag
                create_payload = {"name": name}
                async with session.post(tags_url, json=create_payload, headers=headers, timeout=15) as create_resp:
                    if create_resp.status in (200, 201):
                        new_tag = await create_resp.json()
                        tag_ids.append(new_tag["id"])
                        logger.info(f"Created new WordPress tag '{name}' (ID: {new_tag['id']})")
                    else:
                        err = await create_resp.text()
                        logger.warning(f"Failed to create WordPress tag '{name}': {err}")
            except Exception as e:
                logger.error(f"Error resolving WordPress tag '{name}': {e}")

        return tag_ids

    @classmethod
    async def publish_digest(cls, guild_name: str, items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Compiles multiple queued items into a categorized WordPress blog post.
        Uploads photos to Media Library and returns dict with post_id and live permalink.
        """
        site_url = Config.WP_SITE_URL.rstrip('/')
        if not Config.WP_APP_PASSWORD:
            logger.error("WordPress credentials not configured in .env!")
            return None

        if not items:
            return None

        today_str = datetime.now().strftime("%B %d, %Y")
        post_title = f"{guild_name} Community Digest - {today_str}"

        try:
            async with aiohttp.ClientSession() as session:
                # 1. Group items by category
                grouped: Dict[str, List[Dict[str, Any]]] = {}
                for item in items:
                    cat = item.get("category", "Other")
                    if cat not in grouped:
                        grouped[cat] = []
                    grouped[cat].append(item)

                # 2. Upload image attachments to WP Media Library & replace URLs
                featured_media_id = None
                for item in items:
                    raw_img = item.get("image_url")
                    if raw_img:
                        uploaded = await cls.upload_media_from_url(session, raw_img)
                        if uploaded:
                            item["wp_image_url"] = uploaded["url"]
                            if not featured_media_id:
                                featured_media_id = uploaded["id"]

                # 3. Resolve Hashtags to WordPress Tag IDs
                raw_tags = []
                for item in items:
                    ht_str = item.get("hashtags", "")
                    if ht_str:
                        raw_tags.extend(ht_str.split())
                tag_ids = await cls._get_or_create_tag_ids(session, raw_tags)

                # 4. Construct clean HTML Post Body
                html_sections = []
                html_sections.append(f"<p>Welcome to the latest community digest for <strong>{guild_name}</strong>! Here are the recent highlights, MOCs, and updates shared by our members.</p>")

                # Ordered category rendering
                category_order = ["News", "MOC", "Build Challenge", "Deal Alert", "Event", "Other"]
                for cat in category_order:
                    if cat not in grouped:
                        continue
                    cat_items = grouped[cat]
                    heading_title = CATEGORY_TITLES.get(cat, cat)

                    html_sections.append(f'<h2 style="color: #d9381e; border-bottom: 2px solid #ddd; padding-bottom: 5px;">{heading_title}</h2>')

                    for itm in cat_items:
                        author = itm.get("author_name", "LUG Member")
                        caption = itm.get("caption", "").strip()
                        link = itm.get("link_url", "").strip()
                        img = itm.get("wp_image_url")

                        html_sections.append('<div class="lug-digest-card" style="margin-bottom: 25px; padding: 15px; border: 1px solid #eee; border-radius: 8px; background: #fafafa;">')
                        
                        if img:
                            html_sections.append(f'<p><img src="{img}" alt="Photo by {author}" style="max-width: 100%; height: auto; border-radius: 5px;" /></p>')
                        
                        if caption:
                            html_sections.append(f'<p style="font-size: 1.1em; line-height: 1.5;">{caption}</p>')
                        
                        html_sections.append(f'<p style="font-size: 0.9em; color: #666;"><em>Shared by {author}</em></p>')

                        clean_link = link.strip() if link else ""
                        if not clean_link or "discord.com/channels/" in clean_link or "discordapp.com/channels/" in clean_link:
                            clean_link = Config.DISCORD_VANITY_INVITE_URL

                        if clean_link:
                            btn_label = "Join us on Discord for more" if (Config.DISCORD_VANITY_INVITE_URL and clean_link == Config.DISCORD_VANITY_INVITE_URL) else "View Link / Details"
                            html_sections.append(f'<p><a href="{clean_link}" target="_blank" rel="noopener" style="display: inline-block; padding: 6px 12px; background: #0073aa; color: #fff; text-decoration: none; border-radius: 4px;">{btn_label}</a></p>')

                        html_sections.append('</div>')

                site_link = Config.LUG_WEBSITE_URL or Config.WP_SITE_URL
                if site_link:
                    site_label = site_link.replace("https://", "").replace("http://", "").rstrip("/")
                    html_sections.append(f'<hr /><p style="text-align: center;">Interested in joining our LEGO User Group? Check out our site at <a href="{site_link}">{site_label}</a> or join our Discord community!</p>')
                else:
                    html_sections.append(f'<hr /><p style="text-align: center;">Interested in joining {Config.LUG_NAME}? Join our Discord community!</p>')

                final_html = "\n".join(html_sections)

                # 5. Post Article to WordPress REST API
                wp_posts_url = f"{site_url}/wp-json/wp/v2/posts"
                headers = cls._get_auth_header()
                payload = {
                    "title": post_title,
                    "content": final_html,
                    "status": "publish",
                    "categories": [Config.WP_NEWS_CATEGORY_ID]
                }

                if featured_media_id:
                    payload["featured_media"] = featured_media_id

                if tag_ids:
                    payload["tags"] = tag_ids

                async with session.post(wp_posts_url, json=payload, headers=headers, timeout=30) as post_resp:
                    if post_resp.status in (200, 201):
                        resp_data = await post_resp.json()
                        wp_id = resp_data.get("id")
                        wp_link = resp_data.get("link", f"{site_url}/?p={wp_id}")
                        logger.info(f"Successfully published WordPress Digest post #{wp_id}: {wp_link}")
                        return {"wp_post_id": wp_id, "link": wp_link}
                    else:
                        err_txt = await post_resp.text()
                        logger.error(f"WordPress Post Creation failed (HTTP {post_resp.status}): {err_txt}")
                        return None

        except Exception as e:
            logger.error(f"Error publishing WordPress digest: {e}", exc_info=True)
            return None

    @classmethod
    async def publish_newsletter_post(cls, title: str, html_content: str) -> Optional[Dict[str, Any]]:
        """
        Publishes a monthly newsletter as a new blog post on the configured WordPress site under the News category.
        Returns dict with wp_post_id and link if successful.
        """
        if not Config.WP_APP_PASSWORD:
            logger.error("Cannot publish newsletter to WordPress: WP_APP_PASSWORD is missing.")
            return None

        site_url = Config.WP_SITE_URL.rstrip('/')
        wp_posts_url = f"{site_url}/wp-json/wp/v2/posts"
        headers = cls._get_auth_header()

        payload: Dict[str, Any] = {
            "title": title,
            "content": html_content,
            "status": "publish",
            "categories": [Config.WP_NEWS_CATEGORY_ID]
        }

        # Extract images from post content to assign a default Featured Image
        img_urls = re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', html_content, flags=re.IGNORECASE)
        selected_img = None
        for img in img_urls:
            if not selected_img:
                selected_img = img
            if img != Config.LUG_BANNER_URL and img != Config.LUG_LOGO_CIRCULAR_URL:
                selected_img = img
                break

        try:
            async with aiohttp.ClientSession() as session:
                if selected_img:
                    uploaded = await cls.upload_media_from_url(session, selected_img)
                    if uploaded and "id" in uploaded:
                        payload["featured_media"] = uploaded["id"]
                        logger.info(f"Assigned default featured media ID #{uploaded['id']} to newsletter post.")

                async with session.post(wp_posts_url, json=payload, headers=headers, timeout=30) as resp:
                    if resp.status in (200, 201):
                        resp_data = await resp.json()
                        wp_id = resp_data.get("id")
                        wp_link = resp_data.get("link", f"{site_url}/?p={wp_id}")
                        logger.info(f"Successfully published WordPress Newsletter post #{wp_id}: {wp_link}")
                        return {"success": True, "wp_post_id": wp_id, "link": wp_link}
                    else:
                        err_txt = await resp.text()
                        logger.error(f"WordPress Newsletter Post Creation failed (HTTP {resp.status}): {err_txt}")
                        return {"success": False, "status": resp.status, "error": err_txt}
        except Exception as e:
            logger.error(f"Error publishing newsletter to WordPress: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

