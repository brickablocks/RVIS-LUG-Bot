import discord
import logging
from typing import Optional

import database

logger = logging.getLogger(__name__)

async def get_or_create_managed_role(guild: discord.Guild, role_key: str, default_name: str, color: Optional[discord.Color] = None) -> Optional[discord.Role]:
    """
    Retrieves or auto-creates a bot-managed role in a guild.
    Checks DB cache first, then existing guild roles, and creates the role if missing.
    """
    if not guild:
        return None

    # 1. Check DB for cached role_id
    cached_id = database.get_managed_role_id(guild.id, role_key)
    if cached_id:
        role = guild.get_role(cached_id)
        if role:
            return role

    # 2. Search existing guild roles by name
    existing_role = discord.utils.get(guild.roles, name=default_name)
    if existing_role:
        database.register_managed_role(guild.id, role_key, existing_role.id, existing_role.name)
        return existing_role

    # 3. Create missing role if bot has permissions
    try:
        new_role = await guild.create_role(
            name=default_name,
            color=color or discord.Color.gold(),
            mentionable=True,
            reason=f"Bot-managed role auto-creation: {role_key}"
        )
        database.register_managed_role(guild.id, role_key, new_role.id, new_role.name)
        logger.info(f"Auto-created bot-managed role '{default_name}' (ID: {new_role.id}) in guild {guild.name}")
        return new_role
    except Exception as e:
        logger.error(f"Failed to auto-create role '{default_name}' in guild {guild.name}: {e}")
        return None
