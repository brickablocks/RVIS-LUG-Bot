import discord
import logging
import asyncio
from datetime import datetime, timezone, time
from discord.ext import commands, tasks
from typing import Optional, List, Dict, Any

from config import Config
import database
from utils.role_manager import get_or_create_managed_role
from utils.announcer import dispatch_achievement_embed

logger = logging.getLogger("RVIS_AnniversaryCog")

# Milestone definitions (ordered from highest to lowest for retroactive tier evaluation)
ANNIVERSARY_MILESTONES = [
    {
        "id": "anniversary_10yr",
        "name": "10 Year Veteran",
        "description": f"Celebrating 10+ years of active membership in {Config.LUG_NAME}.",
        "years": 10,
        "role_name": "10 Year Veteran",
        "role_color": discord.Color.gold()
    },
    {
        "id": "anniversary_5yr",
        "name": "5 Year Member",
        "description": f"Celebrating 5+ years of active membership in {Config.LUG_NAME}.",
        "years": 5,
        "role_name": "5 Year Member",
        "role_color": discord.Color.purple()
    },
    {
        "id": "anniversary_1yr",
        "name": "1 Year Club",
        "description": f"Celebrating 1+ year of active membership in {Config.LUG_NAME}.",
        "years": 1,
        "role_name": "1 Year Club",
        "role_color": discord.Color.green()
    }
]

class AnniversaryCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.daily_anniversary_sweep.start()

    def cog_unload(self):
        self.daily_anniversary_sweep.cancel()

    # Scheduled task running every day at 10:00 AM
    @tasks.loop(time=time(hour=10, minute=0))
    async def daily_anniversary_sweep(self):
        """Runs daily at 10:00 AM to evaluate user anniversary milestones across allowed guilds."""
        logger.info("Executing daily 10:00 AM user anniversary evaluation sweep...")
        for guild in self.bot.guilds:
            if Config.is_guild_allowed(guild.id):
                try:
                    await self.evaluate_guild_anniversaries(guild)
                except Exception as e:
                    logger.error(f"Error executing daily anniversary sweep for {guild.name}: {e}", exc_info=True)

    @daily_anniversary_sweep.before_loop
    async def before_daily_anniversary_sweep(self):
        await self.bot.wait_until_ready()

    async def get_member_start_date(self, guild_id: int, member: discord.Member) -> Optional[datetime]:
        """Determines earliest member start date between SQLite first_seen and Discord joined_at."""
        stats = database.get_user_stats(guild_id, member.id)
        db_date = None
        if stats and stats.get("first_seen"):
            try:
                raw_fs = str(stats["first_seen"])[:19]
                db_date = datetime.strptime(raw_fs, "%Y-%m-%d %H:%M:%S")
            except Exception:
                pass

        joined_date = member.joined_at.replace(tzinfo=None) if member.joined_at else None

        if db_date and joined_date:
            return min(db_date, joined_date)
        return db_date or joined_date

    async def celebrate_anniversary(self, guild: discord.Guild, member: discord.Member, milestone: Dict[str, Any], years: int, start_date: datetime):
        """Dispatches celebration embed card to the achievement channel or default text channel."""
        date_str = start_date.strftime("%B %d, %Y")
        fields = [
            {"name": "Achievement Awarded", "value": f"**{milestone['name']}**", "inline": True},
            {"name": "Tenure", "value": f"**{years} Years**", "inline": True},
            {"name": "Member Since", "value": f"`{date_str}`", "inline": True}
        ]
        await dispatch_achievement_embed(
            guild=guild,
            bot=self.bot,
            member=member,
            title=f"Happy {years} Year Anniversary, {member.display_name}!",
            description=f"Please join us in celebrating {member.mention} for being a valued member of **{guild.name}** for **{years} year{'s' if years > 1 else ''}**!",
            color=milestone["role_color"],
            fields=fields,
            content=f"Happy LUG Anniversary {member.mention}!"
        )

    async def evaluate_guild_anniversaries(self, guild: discord.Guild) -> int:
        """Audits guild members for today's Month and Day anniversary milestones."""
        awarded_count = 0
        now = datetime.now()

        # Fetch database members
        with database.get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT user_id FROM user_stats WHERE guild_id = ?", (guild.id,))
            db_user_ids = {row["user_id"] for row in cursor.fetchall()}

        for user_id in db_user_ids:
            member = guild.get_member(user_id)
            if not member or member.bot:
                continue

            start_date = await self.get_member_start_date(guild.id, member)
            if not start_date:
                continue

            # Strict Month and Day match check: Only evaluate if current Month and Day matches member's start date
            if not (now.month == start_date.month and now.day == start_date.day):
                continue

            days_member = (now - start_date).days
            years_member = days_member // 365

            if years_member < 1:
                continue

            # Evaluate highest qualifying milestone tier
            for milestone in ANNIVERSARY_MILESTONES:
                if years_member >= milestone["years"]:
                    ach_id = milestone["id"]
                    role_name = milestone["role_name"]

                    # Check duplicate award guard in SQLite database
                    if database.is_role_awarded(guild.id, member.id, ach_id):
                        break  # Highest eligible tier already awarded

                    # Auto-create role in Discord if missing
                    role = await get_or_create_managed_role(guild, ach_id, role_name, milestone["role_color"])
                    if not role:
                        break

                    # Add role to member if not already assigned
                    if role not in member.roles:
                        try:
                            await member.add_roles(role, reason=f"Unlocked Anniversary Achievement: {milestone['name']}")
                            logger.info(f"[{guild.name}] Assigned role '{role_name}' to {member.display_name}")
                        except Exception as e:
                            logger.error(f"[{guild.name}] Failed to add role '{role_name}' to {member.display_name}: {e}")
                            break

                    # Record award in SQLite database
                    database.mark_role_awarded(guild.id, member.id, ach_id)
                    awarded_count += 1

                    # Send celebration embed card ONLY for members holding the elevated role (or Administrator)
                    elevated_role_id = Config.get_elevated_role_id(guild.id)
                    user_role_ids = [r.id for r in member.roles]
                    is_elevated = (elevated_role_id > 0 and elevated_role_id in user_role_ids) or member.guild_permissions.administrator

                    if is_elevated:
                        await self.celebrate_anniversary(guild, member, milestone, years_member, start_date)
                    else:
                        logger.info(f"[{guild.name}] Suppressed anniversary card announcement for non-elevated member {member.display_name}")

                    break  # Award only the highest qualifying milestone

        return awarded_count

    @commands.command(name="checkanniversaries")
    async def check_anniversaries_command(self, ctx: commands.Context):
        """Server owner command: Manually triggers an immediate anniversary evaluation sweep for today's join date anniversaries."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not Config.is_owner(ctx.author, ctx.guild):
            await ctx.send("You do not have permission to run this command. Server Owner access required.")
            return


        status_msg = await ctx.send(f"Starting anniversary evaluation sweep for today's anniversaries in **{ctx.guild.name}**...")

        awarded_count = await self.evaluate_guild_anniversaries(ctx.guild)

        await status_msg.edit(content=f"Anniversary sweep complete for **{ctx.guild.name}**! Awarded **{awarded_count}** new anniversary achievement roles for today's anniversaries.")

async def setup(bot: commands.Bot):
    await bot.add_cog(AnniversaryCog(bot))
