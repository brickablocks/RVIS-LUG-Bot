import discord
import logging
from datetime import datetime
from typing import Optional, List, Dict

from config import Config

logger = logging.getLogger(__name__)

async def dispatch_achievement_embed(guild: discord.Guild, bot, member: discord.Member, title: str, description: str, color: discord.Color, fields: List[Dict[str, str]], fallback_channel: Optional[discord.TextChannel] = None, content: str = "") -> None:
    """
    Standardizes the embed generation and posting for milestone announcements.
    """
    ach_channel_id = Config.get_achievement_channel_id(guild.id)
    target_channel = None

    if ach_channel_id > 0:
        target_channel = bot.get_channel(ach_channel_id)
        if not target_channel:
            try:
                target_channel = await bot.fetch_channel(ach_channel_id)
            except Exception as e:
                logger.error(f"Could not fetch achievement channel {ach_channel_id}: {e}")

    if not target_channel:
        target_channel = fallback_channel or guild.system_channel or (guild.text_channels[0] if guild.text_channels else None)

    if not target_channel:
        return

    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now()
    )

    for field in fields:
        embed.add_field(name=field['name'], value=field['value'], inline=field.get('inline', True))

    if member.display_avatar:
        embed.set_thumbnail(url=member.display_avatar.url)
    
    embed.set_footer(text=f"{Config.LUG_NAME} Community Celebrations | {guild.name}")

    try:
        await target_channel.send(content=content, embed=embed)
        logger.info(f"[{guild.name}] Posted achievement celebration card for {member.display_name} in #{target_channel.name}")
    except Exception as e:
        logger.error(f"[{guild.name}] Failed to send achievement embed in #{target_channel.name}: {e}")
