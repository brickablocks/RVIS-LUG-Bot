import grapheme
from typing import List, Optional

PLATFORM_LIMITS = {
    "bluesky": 300,
    "threads": 500,
    "instagram": 2200,
    "facebook": 63206,
    "wordpress": 100000
}

PLATFORM_MAX_IMAGES = {
    "bluesky": 4,
    "threads": 10,
    "instagram": 10,
    "facebook": 10,
    "wordpress": 100
}

def count_graphemes(text: str) -> int:
    """Calculates user-perceived visual character count (UTS #29) for Bluesky."""
    if not text:
        return 0
    return grapheme.length(text)

def truncate_graphemes(text: str, max_graphemes: int = 300) -> str:
    """Safely truncates text to max_graphemes without splitting multi-byte Unicode clusters."""
    if not text or count_graphemes(text) <= max_graphemes:
        return text
    
    clusters = list(grapheme.graphemes(text))
    return "".join(clusters[:max_graphemes])

def get_platform_images(image_urls: List[str], platform: str) -> List[str]:
    """Trims image URL array to the maximum count supported by the specified target platform."""
    if not image_urls:
        return []
    max_imgs = PLATFORM_MAX_IMAGES.get(platform.lower(), 10)
    return image_urls[:max_imgs]

def format_social_post(
    title: str = "",
    caption: str = "",
    hashtags: str = "",
    platform: str = "facebook",
    approved_summary: Optional[str] = None,
    prefer_summary: bool = False
) -> str:
    """
    Concatenates text fields in strict priority order (1. Title, 2. Caption/Summary, 3. Hashtags)
    and truncates text according to the target platform's character limit.
    """
    platform_key = platform.lower()
    max_limit = PLATFORM_LIMITS.get(platform_key, 2000)

    # 1. Determine body text source
    body_text = caption.strip()
    if prefer_summary and approved_summary and approved_summary.strip():
        body_text = approved_summary.strip()

    # 2. Build full combined string
    parts = []
    if title and title.strip():
        parts.append(title.strip())

    if body_text:
        parts.append(body_text)

    if hashtags and hashtags.strip():
        parts.append(hashtags.strip())

    full_text = "\n\n".join(parts)

    # 3. Truncate for target platform
    if platform_key == "bluesky":
        return truncate_graphemes(full_text, max_limit)
    else:
        if len(full_text) <= max_limit:
            return full_text
        return full_text[:max_limit].rstrip()

def format_wordpress_content(
    title: str = "",
    caption: str = "",
    hashtags: str = "",
    wp_image_urls: Optional[List[str]] = None,
    author_name: str = "LUG Member",
    link_url: str = ""
) -> str:
    """
    Formats complete HTML body content for WordPress digest items.
    Interleaves attached images between text paragraphs (Approach A)
    and omits hashtags from the body HTML (hashtags are converted to native WP tags).
    """
    html_parts = []
    images = wp_image_urls or []
    img_idx = 0
    num_imgs = len(images)

    if title and title.strip():
        html_parts.append(f'<h3>{title.strip()}</h3>')

    # 1. Primary Hero Image (first photo placed at top)
    if num_imgs > 0:
        html_parts.append(
            f'<p><img src="{images[0]}" alt="Photo by {author_name}" style="max-width: 100%; height: auto; border-radius: 5px;" /></p>'
        )
        img_idx = 1

    # 2. Split caption by line breaks and interleave paragraphs with remaining images
    paragraphs = [p.strip() for p in caption.split("\n") if p.strip()] if caption else []

    if paragraphs:
        for p in paragraphs:
            html_parts.append(f'<p style="font-size: 1.1em; line-height: 1.5;">{p}</p>')
            if img_idx < num_imgs:
                html_parts.append(
                    f'<p><img src="{images[img_idx]}" alt="Photo by {author_name}" style="max-width: 100%; height: auto; border-radius: 5px;" /></p>'
                )
                img_idx += 1

    # 3. Append any remaining images if paragraph count was less than total image count
    while img_idx < num_imgs:
        html_parts.append(
            f'<p><img src="{images[img_idx]}" alt="Photo by {author_name}" style="max-width: 100%; height: auto; border-radius: 5px;" /></p>'
        )
        img_idx += 1

    # Note: Hashtags are omitted from body HTML as they are attached as native WordPress tags via REST API

    html_parts.append(f'<p style="font-size: 0.9em; color: #777;"><em>Shared by {author_name}</em></p>')

    clean_link = link_url.strip() if link_url else ""
    if not clean_link or "discord.com/channels/" in clean_link or "discordapp.com/channels/" in clean_link:
        from config import Config
        clean_link = Config.DISCORD_VANITY_INVITE_URL

    if clean_link:
        from config import Config
        btn_label = "Join us on Discord for more" if (Config.DISCORD_VANITY_INVITE_URL and clean_link == Config.DISCORD_VANITY_INVITE_URL) else "View Link / Details"
        html_parts.append(
            f'<p><a href="{clean_link}" target="_blank" rel="noopener" style="display: inline-block; padding: 6px 12px; background: #0073aa; color: #fff; text-decoration: none; border-radius: 4px;">{btn_label}</a></p>'
        )

    return "\n".join(html_parts)
