import discord
import logging
import csv
import os
import io
import asyncio
from datetime import datetime, timezone, timedelta, time
from discord.ext import commands, tasks
from typing import Optional, List, Dict, Any

from config import Config
import database
from engine.achievements import evaluate_user_achievements
from utils.announcer import dispatch_achievement_embed
from router.webhook_dispatcher import WebhookDispatcher
from router.wordpress_publisher import WordPressPublisher
from ui.social_tos_views import SocialMediaTOSPromptView, DISCLOSURE_TEXT
logger = logging.getLogger("RVIS_TrackerCog")

class StatsDismissView(discord.ui.View):
    """Interactive view containing a Dismiss button to remove the stats card."""
    def __init__(self, author_id: int):
        super().__init__(timeout=120)
        self.author_id = author_id

    @discord.ui.button(label="Dismiss", style=discord.ButtonStyle.secondary)
    async def dismiss(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Only the user who requested stats can dismiss this message.", ephemeral=True)
            return
        await interaction.message.delete()

class PurgeInitialConfirmView(discord.ui.View):
    """Initial confirmation view for kicking all inactive members."""
    def __init__(self, owner_id: int):
        super().__init__(timeout=120)
        self.owner_id = owner_id
        self.value: Optional[bool] = None

    @discord.ui.button(label="Yes, Proceed to Individual Review", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Only the server owner can confirm this purge.", ephemeral=True)
            return
        self.value = True
        self.stop()
        await interaction.response.defer()

    @discord.ui.button(label="No, Cancel Purge", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Only the server owner can cancel this purge.", ephemeral=True)
            return
        self.value = False
        self.stop()
        await interaction.response.defer()


class IndividualMemberKickView(discord.ui.View):
    """Step-by-step confirmation view for kicking an individual member."""
    def __init__(self, owner_id: int):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.value: Optional[bool] = None

    @discord.ui.button(label="Yes, Kick Member", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Only the server owner can confirm kicks.", ephemeral=True)
            return
        self.value = True
        self.stop()
        await interaction.response.defer()

    @discord.ui.button(label="No, Skip Member", style=discord.ButtonStyle.secondary)
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Only the server owner can skip members.", ephemeral=True)
            return
        self.value = False
        self.stop()
        await interaction.response.defer()

class TrackerCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.voice_join_times: Dict[int, datetime] = {}  # Tracks user_id -> join_datetime
        self.is_backfilling: bool = False  # Flag to pause live achievement cards during backfill
        self.daily_inactivity_sweep.start()

    def cog_unload(self):
        self.daily_inactivity_sweep.cancel()

    # Scheduled task running every day at 04:00 AM UTC
    @tasks.loop(time=time(hour=4, minute=0))
    async def daily_inactivity_sweep(self):
        """Runs daily at 04:00 AM UTC to check for members inactive for over {Config.INACTIVITY_DAYS_THRESHOLD} days across allowed guilds."""
        logger.info("Executing daily 04:00 AM inactivity evaluation sweep...")
        for guild in self.bot.guilds:
            if Config.is_guild_allowed(guild.id) and Config.is_feature_enabled("INACTIVITY_PURGE", guild.id):
                try:
                    await self.evaluate_guild_inactivity(guild)
                except Exception as e:
                    logger.error(f"Error executing daily inactivity sweep for {guild.name}: {e}", exc_info=True)

    @daily_inactivity_sweep.before_loop
    async def before_daily_inactivity_sweep(self):
        await self.bot.wait_until_ready()

    async def announce_achievement(self, guild: discord.Guild, member: discord.Member, achievement, fallback_channel: Optional[discord.TextChannel] = None):
        """Announces an unlocked achievement to the designated achievement channel or fallback channel."""
        fields = [
            {"name": "Role Awarded", "value": f"`@{achievement.role_name}`", "inline": True},
            {"name": "Description", "value": achievement.get_description(), "inline": True}
        ]
        await dispatch_achievement_embed(
            guild=guild,
            bot=self.bot,
            member=member,
            title="Achievement Unlocked!",
            description=f"Congratulations {member.mention}! You've earned the **{achievement.name}** achievement!",
            color=achievement.role_color,
            fields=fields,
            fallback_channel=fallback_channel
        )

    async def remove_inactive_role_if_present(self, guild: discord.Guild, member: discord.Member, reason: str = "User demonstrated activity"):
        """Removes the inactive/purge role from a member if currently assigned."""
        inactive_role_id = Config.get_inactive_role_id(guild.id)
        role = guild.get_role(inactive_role_id) if inactive_role_id > 0 else None
        if not role:
            role = discord.utils.get(guild.roles, name="Members to Purge")

        if role and role in member.roles:
            try:
                await member.remove_roles(role, reason=reason)
                logger.info(f"[{guild.name}] Removed inactive role '{role.name}' from {member.display_name} ({reason})")
            except Exception as e:
                logger.error(f"[{guild.name}] Failed to remove inactive role '{role.name}' from {member.display_name}: {e}")

    # --- LIVE EVENT LISTENERS ---

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Listens for new text messages."""
        if message.author.bot or not message.guild:
            return

        logger.debug(f"Incoming Message from {message.author} in #{message.channel.name} ({message.guild.name}): '{message.content}'")

        # 1. Environment Scoping Guard for live stat recording
        if not Config.is_guild_allowed(message.guild.id):
            return

        # 2. Database Atomic Metric Record (Attachments counted ONLY in Showcase Channel)
        showcase_channel_id = Config.get_showcase_channel_id(message.guild.id)
        attachment_count = len(message.attachments) if message.channel.id == showcase_channel_id else 0
        await asyncio.to_thread(database.record_message, message.guild.id, message.author.id, attachment_count)

        # 3. Strip inactive/purge role if assigned
        if isinstance(message.author, discord.Member):
            await self.remove_inactive_role_if_present(message.guild, message.author, reason="Posted a message")

        # 3. Fetch updated stats and evaluate achievements & progressive unlocking (if backfill is not active)
        if not self.is_backfilling:
            stats = await asyncio.to_thread(database.get_user_stats, message.guild.id, message.author.id)
            if stats:
                unlocked = await evaluate_user_achievements(message.guild, message.author, stats)
                for ach in unlocked:
                    await self.announce_achievement(message.guild, message.author, ach, message.channel)
                await self.evaluate_progressive_unlocking(message.guild, message.author, stats)

        # 4. Social Media Disclosure Prompt for Showcase & Deal-Alerts Channels
        deal_channel_id = Config.get_deal_alerts_channel_id(message.guild.id)
        if message.channel.id in [showcase_channel_id, deal_channel_id]:
            has_media = bool(message.attachments) or any(ext in message.content.lower() for ext in ['.png', '.jpg', '.jpeg', '.webp', '.gif', 'http://', 'https://'])
            if has_media:
                status = await asyncio.to_thread(database.get_social_media_tos_status, message.guild.id, message.author.id)
                if status != "AGREED":
                    try:
                        await message.delete()
                    except Exception as e:
                        logger.warning(f"Could not delete unconsented message in #{message.channel.name}: {e}")
                    view = SocialMediaTOSPromptView(target_user_id=message.author.id)
                    prompt_content = f"{message.author.mention}:\n\n{DISCLOSURE_TEXT}"
                    await message.channel.send(content=prompt_content, view=view)

    async def evaluate_progressive_unlocking(self, guild: discord.Guild, member: discord.Member, stats: dict):
        if not Config.is_feature_enabled("PROGRESSIVE_UNLOCKING", guild.id):
            return

        # Guard: Exempt Admins, Recognized LUG Members (Tier 4), and UNVERIFIED users
        admin_role_id = Config.get_admin_role_id(guild.id)
        elevated_role_id = Config.get_elevated_role_id(guild.id)
        unverified_role_id = Config.get_unverified_role_id(guild.id)
        user_role_ids = [r.id for r in member.roles]

        if (admin_role_id in user_role_ids) or member.guild_permissions.administrator or (elevated_role_id in user_role_ids) or (unverified_role_id in user_role_ids):
            return

        msg_count = stats.get("message_count", 0)

        # Set thresholds based on guild mode
        if guild.id == Config.TEST_GUILD_ID:
            tier2_limit = 3
            tier3_limit = 6
        else:
            tier2_limit = 26
            tier3_limit = 51

        member_role_id = Config.get_member_role_id(guild.id)
        associate_role_id = Config.get_associate_role_id(guild.id)
        tier3_role_id = Config.get_tier3_role_id(guild.id)

        from cogs.onboarding import get_or_fetch_role
        tier1_role = await get_or_fetch_role(guild, member_role_id, "member", "New Discord Member" if guild.id == Config.PROD_GUILD_ID else "Member", discord.Color.blue())
        tier2_role = await get_or_fetch_role(guild, associate_role_id, "associate", "Discord Associate" if guild.id == Config.PROD_GUILD_ID else "Associate LUG Member", discord.Color.purple())
        tier3_role = await get_or_fetch_role(guild, tier3_role_id, "full_member", "Discord Member" if guild.id == Config.PROD_GUILD_ID else "LUGBULK Member", discord.Color.gold())

        # Promotion Check Tier 2 (26 to 50 messages in Prod / 3 in Test)
        if msg_count >= tier2_limit and tier2_role and tier2_role not in member.roles:
            try:
                await member.add_roles(tier2_role, reason=f"Progressive Unlocking: Reached {tier2_limit} messages (Tier 2 Associate)")
                logger.info(f"[{guild.name}] Promoted {member.display_name} to '{tier2_role.name}' ({msg_count} messages)")
                await self.notify_tier_promotion(guild, member, 2)
            except Exception as e:
                logger.error(f"[{guild.name}] Failed to promote {member.display_name} to '{tier2_role.name}': {e}")

        # Promotion Check Tier 3 (51+ messages in Prod / 6 in Test)
        if msg_count >= tier3_limit and tier3_role and tier3_role not in member.roles:
            try:
                await member.add_roles(tier3_role, reason=f"Progressive Unlocking: Reached {tier3_limit} messages (Tier 3 Full Member)")
                logger.info(f"[{guild.name}] Promoted {member.display_name} to '{tier3_role.name}' ({msg_count} messages)")
                await self.notify_tier_promotion(guild, member, 3)
            except Exception as e:
                logger.error(f"[{guild.name}] Failed to promote {member.display_name} to '{tier3_role.name}': {e}")

    async def notify_tier_promotion(self, guild: discord.Guild, member: discord.Member, tier: int):
        """
        Sends promotion notification via DM and featured channel callout.
        Adapts messaging for Production vs Testing guild and handles disabled DMs gracefully.
        """
        is_prod = (guild.id == Config.PROD_GUILD_ID)

        if tier == 2:
            featured_channel_id = Config.get_tier2_featured_channel_id(guild.id)
            if is_prod:
                dm_text = (
                    f"**Congratulations, {member.display_name}! You have reached Tier 2 (Discord Associate) status!**\n\n"
                    "Thank you for being an active part of our community. Through your participation in the server, you have unlocked the **Information & LAN Updates** section:\n\n"
                    f"**Stuff You Should Know** (<#{featured_channel_id}>)\n"
                    "Key community guidelines, helpful tips, and important server information.\n\n"
                    "**LEGO Ambassador Network Publications**\n"
                    "Official news, press releases, and articles straight from the LEGO Ambassador Network (LAN).\n\n"
                    "**Monthly Build Challenge**\n"
                    "Participate in our monthly building themes, prompts, and member builds.\n\n"
                    f"Check out <#{featured_channel_id}> to view your new channels!"
                )
                standard_channel_text = (
                    f"Welcome {member.mention} to <#{featured_channel_id}>!\n\n"
                    "Through active participation in the community, they have reached **Tier 2 (Discord Associate)** status. "
                    "Welcome to the Information & LAN Updates channels. Feel free to join the conversation!"
                )
                fallback_channel_text = (
                    f"Welcome {member.mention} to <#{featured_channel_id}>!\n\n"
                    "*(Your direct messages are currently disabled, so here is a summary of your updated access!)*\n\n"
                    "Through active participation in the server, you have reached **Tier 2 (Discord Associate)** status. "
                    "You now have access to the **Information & LAN Updates** section:\n"
                    f"- **Stuff You Should Know** (<#{featured_channel_id}>) - essential club guidelines and announcements.\n"
                    "- **LEGO Ambassador Network Publications** - official news and publications from LAN.\n"
                    "- **Monthly Build Challenge** - our monthly building themes and showcase builds.\n\n"
                    "Welcome to this section of the server!"
                )
            else:
                dm_text = (
                    f"**Congratulations, {member.display_name}! You have reached Tier 2 (Associate LUG Member) status!**\n\n"
                    "Thank you for being an active part of our server. Through your participation, you have unlocked new test channels:\n\n"
                    f"**Monthly Build Challenge** (<#{featured_channel_id}>)\n"
                    "Participate in our monthly building themes and challenges.\n\n"
                    "**LUG Bulk & LUG Brick Day Channels**\n"
                    "Access bulk purchasing channels and public event coordination spaces.\n\n"
                    f"Check out <#{featured_channel_id}> to view your new channels!"
                )
                standard_channel_text = (
                    f"Welcome {member.mention} to <#{featured_channel_id}>!\n\n"
                    "Through active participation, they have reached **Tier 2 (Associate LUG Member)** status. Feel free to join the conversation!"
                )
                fallback_channel_text = (
                    f"Welcome {member.mention} to <#{featured_channel_id}>!\n\n"
                    "*(Your direct messages are currently disabled, so here is a summary of your updated access!)*\n\n"
                    "Through active participation, you have reached **Tier 2 (Associate LUG Member)** status. You now have access to:\n"
                    f"- **Monthly Build Challenge** (<#{featured_channel_id}>) - monthly building themes and entries.\n"
                    "- **LUG Bulk & LUG Brick Day Channels** - bulk brick planning and event channels.\n\n"
                    "Welcome to this section of the server!"
                )
        elif tier == 3:
            featured_channel_id = Config.get_tier3_featured_channel_id(guild.id)
            if is_prod:
                dm_text = (
                    f"**Milestone Unlocked: Welcome to Tier 3 (Discord Member) status!**\n\n"
                    f"Congratulations, {member.display_name}! Through your active participation in {Config.LUG_NAME}, you have reached **Tier 3 (Discord Member)** status.\n\n"
                    "### Unlocked Access:\n"
                    "**Marketplace**\n"
                    f"- <#{featured_channel_id}> - share and track LEGO discounts, store clearance finds, and online deals.\n"
                    "- **Buy/Sell/Trade** - buy, sell, and trade sets, minifigures, and parts with other members.\n\n"
                    "**Voice Channels**\n"
                    "- **Voice Hangouts** - join voice hangouts, stream your build desk, and chat during virtual build sessions.\n\n"
                    "**Collabs & Event Planning**\n"
                    "- **Collaborations** - brainstorm and collaborate on group displays.\n"
                    "- **Event Planning** - participate in planning channels for LUG Brick Day displays and upcoming public exhibits.\n\n"
                    "---\n\n"
                    "### Important Note on Future Progression:\n"
                    "**Tier 3 is the highest level that can be reached through Discord activity alone.**\n\n"
                    "The next step is becoming a **Recognized LUG Member (Tier 4)**, which is achieved through in-person participation:\n"
                    "- Attending our in-person meetings and public events.\n"
                    "- Paying annual club dues.\n\n"
                    "Achieving Tier 4 unlocks the entire Discord server (including private Member Channels and steering discussions) along with full access to official LEGO Fan Collaboration benefits, such as ordering through the annual LUGBulk program.\n\n"
                    f"Head over to <#{featured_channel_id}> to explore your new access!"
                )
                standard_channel_text = (
                    f"Shoutout to {member.mention}!\n\n"
                    "Through their active participation, they have reached **Tier 3 (Discord Member)** status—the highest tier achievable through Discord activity alone!\n\n"
                    f"Welcome to <#{featured_channel_id}>. You now have access to our community marketplace, voice channels, collabs, and event planning spaces!"
                )
                fallback_channel_text = (
                    f"Shoutout to {member.mention}!\n\n"
                    "*(Your direct messages are currently disabled, so here is a summary of your updated access!)*\n\n"
                    "Through active participation, you have reached **Tier 3 (Discord Member)** status!\n\n"
                    "### Unlocked Access:\n"
                    f"- **Marketplace** - find discounts in <#{featured_channel_id}> and trade sets/parts in our Buy/Sell/Trade channel.\n"
                    "- **Voice Channels** - jump in for voice chats and build desk streams in our Voice Channels.\n"
                    "- **Collabs & Event Planning** - collaborate on group displays and jump into LUG Brick Day planning channels.\n\n"
                    "### Note on Progression:\n"
                    "**Tier 3 is the highest tier achievable through Discord activity alone.** The next step—**Tier 4 (Recognized LUG Member)**—is achieved by attending in-person meetings/events and paying annual dues. That unlocks the entire server (including private Member Channels) and official LEGO Fan Collaboration benefits like the annual LUGBulk parts program.\n\n"
                    f"Welcome to <#{featured_channel_id}>!"
                )
            else:
                dm_text = (
                    f"**Milestone Unlocked: Welcome to Tier 3 (LUGBulk Member) status!**\n\n"
                    f"Congratulations, {member.display_name}! Through your active participation, you have reached **Tier 3 (LUGBulk Member)** status.\n\n"
                    "### Unlocked Access:\n"
                    "**Marketplace**\n"
                    f"- <#{featured_channel_id}> - buy, sell, and trade LEGO sets and parts.\n"
                    "- Looking to Buy - request sets and parts from members.\n\n"
                    "**Voice & Collaboration**\n"
                    "- Voice Channels - jump into voice rooms and build streams.\n"
                    "- Event Planning & Collaboration - collaborate on community displays and events.\n\n"
                    "---\n\n"
                    "### Important Note on Future Progression:\n"
                    "**Tier 3 is the highest level that can be reached through Discord activity alone.**\n\n"
                    "The next step is becoming a **Recognized LUG Member (Tier 4)**, which is achieved through in-person participation:\n"
                    "- Attending our in-person meetings and public events.\n"
                    "- Paying annual club dues.\n\n"
                    "Achieving Tier 4 unlocks the entire Discord server along with full access to official LEGO Fan Collaboration benefits, such as ordering through the annual LUGBulk program.\n\n"
                    f"Head over to <#{featured_channel_id}> to explore your new access!"
                )
                standard_channel_text = (
                    f"Shoutout to {member.mention}!\n\n"
                    "Through their active participation, they have reached **Tier 3 (LUGBulk Member)** status—the highest tier achievable through Discord activity alone!\n\n"
                    f"Welcome to <#{featured_channel_id}>. You now have access to our community marketplace, voice channels, collabs, and event planning spaces!"
                )
                fallback_channel_text = (
                    f"Shoutout to {member.mention}!\n\n"
                    "*(Your direct messages are currently disabled, so here is a summary of your updated access!)*\n\n"
                    "Through active participation, you have reached **Tier 3 (LUGBulk Member)** status!\n\n"
                    "### Unlocked Access:\n"
                    f"- **Marketplace** - trade sets and parts in <#{featured_channel_id}>.\n"
                    "- **Voice & Collaboration** - voice hangouts, event planning, and collaborative displays.\n\n"
                    "### Note on Progression:\n"
                    "**Tier 3 is the highest tier achievable through Discord activity alone.** The next step—**Tier 4 (Recognized LUG Member)**—is achieved by attending in-person meetings/events and paying annual dues. That unlocks the entire server and official LEGO Fan Collaboration benefits like LUGBulk ordering.\n\n"
                    f"Welcome to <#{featured_channel_id}>!"
                )
        else:
            return

        # 1. Attempt sending Direct Message
        dm_sent = False
        try:
            await member.send(dm_text)
            dm_sent = True
            logger.info(f"[{guild.name}] Successfully sent Tier {tier} promotion DM to {member.display_name}")
        except (discord.Forbidden, discord.HTTPException) as e:
            logger.info(f"[{guild.name}] Could not send Tier {tier} promotion DM to {member.display_name} (DMs disabled/blocked): {e}")

        # 2. Post in the featured channel
        if featured_channel_id > 0:
            target_channel = guild.get_channel(featured_channel_id)
            if not target_channel and hasattr(self, 'bot') and self.bot:
                try:
                    target_channel = await self.bot.fetch_channel(featured_channel_id)
                except Exception as e:
                    logger.warning(f"[{guild.name}] Failed to fetch featured channel {featured_channel_id} for Tier {tier}: {e}")

            if target_channel:
                callout_text = standard_channel_text if dm_sent else fallback_channel_text
                try:
                    await target_channel.send(callout_text)
                    logger.info(f"[{guild.name}] Posted Tier {tier} promotion callout for {member.display_name} in #{target_channel.name} (fallback={not dm_sent})")
                except Exception as e:
                    logger.error(f"[{guild.name}] Failed to post Tier {tier} promotion callout in #{target_channel.name}: {e}")


    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError):
        """Logs command execution errors to console."""
        logger.debug(f"Command Error on '!{ctx.command}': {error}")
        logger.error(f"[{ctx.guild.name if ctx.guild else 'DM'}] Command '!{ctx.command}' failed: {error}")
        await ctx.send(f"Command error: `{error}`")

    @commands.Cog.listener()


    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """Listens for reaction add events."""
        if not payload.guild_id:
            return

        # 1. Environment Scoping Guard
        if not Config.is_guild_allowed(payload.guild_id):
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return

        showcase_channel_id = Config.get_showcase_channel_id(payload.guild_id)
        admin_role_id = Config.get_admin_role_id(payload.guild_id)
        queue_channel_id = Config.get_queue_channel_id(payload.guild_id)

        # Record reaction added by reactor
        await asyncio.to_thread(database.record_reaction_added, payload.guild_id, payload.user_id)

        # Strip inactive/purge role from reactor if assigned
        reactor = guild.get_member(payload.user_id)
        if reactor:
            await self.remove_inactive_role_if_present(guild, reactor, reason="Added a reaction")

        # 1. Record reactions received & evaluate Community Favorite ONLY for Showcase Channel posts
        if payload.channel_id == showcase_channel_id:
            try:
                channel = self.bot.get_channel(payload.channel_id)
                if channel:
                    message = await channel.fetch_message(payload.message_id)
                    if message and not message.author.bot:
                        await asyncio.to_thread(database.record_reaction_received, payload.guild_id, message.author.id)
                        
                        # Evaluate author achievements (if backfill is not active)
                        if not self.is_backfilling:
                            author_stats = await asyncio.to_thread(database.get_user_stats, payload.guild_id, message.author.id)
                            if author_stats:
                                unlocked = await evaluate_user_achievements(guild, message.author, author_stats)
                                for ach in unlocked:
                                    await self.announce_achievement(guild, message.author, ach, channel)
            except Exception as e:
                logger.error(f"Error processing raw reaction message lookup in showcase channel: {e}")

        # 2. Specific Social Cross-Posting Logic (Custom emoji by Admin in Showcase Channel)
        emoji_id = getattr(payload.emoji, "id", None)
        if emoji_id == Config.MOC_APPROVAL_EMOJI_ID and payload.channel_id == showcase_channel_id:
            member = guild.get_member(payload.user_id)
            if member:
                has_admin = (admin_role_id in [r.id for r in member.roles]) or member.guild_permissions.administrator
                if has_admin and 'message' in locals() and message:
                    # Prevent self-approval: Administrators cannot approve their own posts
                    if payload.user_id == message.author.id:
                        try:
                            await message.remove_reaction(payload.emoji, member)
                            await channel.send(
                                f"{member.mention}, administrators cannot approve their own posts for social media cross-posting!",
                                delete_after=10
                            )
                        except Exception as e:
                            logger.warning(f"Could not remove self-approval reaction or send notice in #{channel.name}: {e}")
                        return
                    # Prevent duplicate approvals: Check if post has already been approved
                    if await asyncio.to_thread(database.is_post_approved, message.id):
                        logger.info(f"Post ID {message.id} in #{channel.name} was already approved; ignoring duplicate reaction from {member.display_name}.")
                        return

                    raw_image_urls = []
                    if message.attachments:
                        raw_image_urls = [
                            att.url for att in message.attachments
                            if (att.content_type and att.content_type.startswith("image/")) or any(att.url.lower().split("?")[0].endswith(ext) for ext in ('.png', '.jpg', '.jpeg', '.webp', '.gif'))
                        ]
                    elif message.embeds and message.embeds[0].image and message.embeds[0].image.url:
                        raw_image_urls = [message.embeds[0].image.url]

                    if raw_image_urls:
                        # Upload images to WordPress Media Library to replace temporary Discord CDN URLs with permanent URLs
                        session = await WebhookDispatcher.get_session()
                        perm_image_urls = []
                        for raw_url in raw_image_urls:
                            try:
                                wp_media = await WordPressPublisher.upload_media_from_url(session, raw_url)
                                if wp_media and wp_media.get("url"):
                                    perm_image_urls.append(wp_media["url"])
                                else:
                                    perm_image_urls.append(raw_url)
                            except Exception as e:
                                logger.warning(f"Could not upload image '{raw_url}' to WordPress Media Library: {e}")
                                perm_image_urls.append(raw_url)

                        image_urls = perm_image_urls
                        image_url = image_urls[0] if image_urls else None

                        # Record approval in SQLite to prevent duplicate dispatches
                        await asyncio.to_thread(database.mark_post_approved, message.id, guild.id, payload.user_id)

                        # Dispatch webhook POST payload with permanent image URLs
                        await WebhookDispatcher.dispatch("message_create", {
                            "message_id": message.id,
                            "author": message.author.name,
                            "content": message.content or "",
                            "image_url": image_url,
                            "image_urls": image_urls,
                            "guild_id": guild.id,
                            "guild_name": guild.name
                        })

                        # Forward to Social Queue channel using permanent image URL
                        queue_channel = self.bot.get_channel(queue_channel_id)
                        if queue_channel:
                            embed = discord.Embed(
                                title=f"Approved MOC by {message.author.name}",
                                description=message.content if message.content else "*No caption provided*",
                                color=discord.Color.gold()
                            )
                            embed.set_image(url=image_url)
                            embed.set_footer(text=f"Server: {guild.name} | Message ID: {message.id}")
                            await queue_channel.send(embed=embed)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        """Tracks voice channel join/leave durations."""
        if member.bot or not member.guild or not Config.is_guild_allowed(member.guild.id):
            return

        # Strip inactive/purge role on voice activity if assigned
        await self.remove_inactive_role_if_present(member.guild, member, reason="Voice channel activity")

        # Joined voice channel
        if before.channel is None and after.channel is not None:
            self.voice_join_times[member.id] = datetime.now()

        # Left voice channel
        elif before.channel is not None and after.channel is None:
            join_time = self.voice_join_times.pop(member.id, None)
            if join_time:
                duration_seconds = int((datetime.now() - join_time).total_seconds())
                await asyncio.to_thread(database.add_voice_seconds, member.guild.id, member.id, duration_seconds)
                logger.info(f"[{member.guild.name}] {member.display_name} logged {duration_seconds} seconds in voice.")
                
                stats = await asyncio.to_thread(database.get_user_stats, member.guild.id, member.id)
                if stats:
                    unlocked = await evaluate_user_achievements(member.guild, member, stats)
                    for ach in unlocked:
                        await self.announce_achievement(member.guild, member, ach)

    # --- BOT COMMANDS ---

    @commands.command(name="engagement")
    async def export_engagement(self, ctx: commands.Context):
        """Admin command: Exports engagement statistics to CSV."""
        logger.debug(f"!engagement command invoked by {ctx.author} (Guild ID: {ctx.guild.id})")

        if not Config.is_guild_allowed(ctx.guild.id):
            logger.debug(f"!engagement blocked: Guild ID {ctx.guild.id} not allowed in testing mode.")
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        has_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator
        if not has_admin:
            logger.debug(f"!engagement blocked: {ctx.author} lacks Admin Role ID {admin_role_id} and Admin perms.")
            await ctx.send("You do not have permission to run this command.")
            return


        status_msg = await ctx.send(f"Generating engagement audit for all members of **{ctx.guild.name}**...")

        # Known anniversary achievement IDs & role names to audit
        anniversary_achievement_ids = {"anniversary_1yr", "anniversary_5yr", "anniversary_10yr"}
        anniversary_role_names = {"1 year club!", "5 Year Gang!", "10 Year Professor Emeritus!"}

        # Fetch recorded DB stats and awarded roles
        with database.get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM user_stats WHERE guild_id = ?", (ctx.guild.id,))
            db_rows = {row["user_id"]: dict(row) for row in cursor.fetchall()}

            cursor.execute("SELECT user_id, achievement_id FROM awarded_roles WHERE guild_id = ?", (ctx.guild.id,))
            awarded_rows = cursor.fetchall()

        awarded_by_user: Dict[int, List[str]] = {}
        for row in awarded_rows:
            u_id = row["user_id"]
            ach_id = row["achievement_id"]
            if ach_id in anniversary_achievement_ids:
                if u_id not in awarded_by_user:
                    awarded_by_user[u_id] = []
                if ach_id not in awarded_by_user[u_id]:
                    awarded_by_user[u_id].append(ach_id)

        # Build CSV in memory
        csv_buffer = io.StringIO()
        writer = csv.writer(csv_buffer)
        writer.writerow([
            "Guild ID", "Guild Name", "User ID", "Username", "Display Name", "Is Bot",
            "Messages Sent", "Reactions Added", "Reactions Received",
            "Attachments Sent", "Voice Seconds", "First Seen", "Last Seen",
            "Discord Joined At", "Awarded Anniversary Roles (DB)", "Current Anniversary Roles (Discord)"
        ])

        processed_user_ids = set()

        # 1. Iterate over all current server members
        for member in ctx.guild.members:
            processed_user_ids.add(member.id)
            stats = db_rows.get(member.id, {})
            db_awarded = ", ".join(awarded_by_user.get(member.id, []))
            current_discord_roles = ", ".join([r.name for r in member.roles if r.name in anniversary_role_names])
            joined_at_str = member.joined_at.strftime('%Y-%m-%d %H:%M:%S') if member.joined_at else "N/A"

            writer.writerow([
                ctx.guild.id,
                ctx.guild.name,
                member.id,
                member.name,
                member.display_name,
                "Yes" if member.bot else "No",
                stats.get("message_count", 0),
                stats.get("reactions_added", 0),
                stats.get("reactions_received", 0),
                stats.get("attachments_sent", 0),
                stats.get("voice_seconds", 0),
                stats.get("first_seen", "N/A"),
                stats.get("last_seen", "N/A"),
                joined_at_str,
                db_awarded if db_awarded else "None",
                current_discord_roles if current_discord_roles else "None"
            ])

        # 2. Include any former members who have historical database stats
        for user_id, stats in db_rows.items():
            if user_id not in processed_user_ids:
                db_awarded = ", ".join(awarded_by_user.get(user_id, []))
                writer.writerow([
                    ctx.guild.id,
                    ctx.guild.name,
                    user_id,
                    f"User_{user_id}",
                    "Former Member",
                    "Unknown",
                    stats.get("message_count", 0),
                    stats.get("reactions_added", 0),
                    stats.get("reactions_received", 0),
                    stats.get("attachments_sent", 0),
                    stats.get("voice_seconds", 0),
                    stats.get("first_seen", "N/A"),
                    stats.get("last_seen", "N/A"),
                    "N/A",
                    db_awarded if db_awarded else "None",
                    "N/A"
                ])

        filename = f"engagement_{ctx.guild.id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        csv_bytes = io.BytesIO(csv_buffer.getvalue().encode('utf-8-sig'))

        await status_msg.edit(content=f"Engagement audit complete for **{ctx.guild.name}** ({len(processed_user_ids)} members audited)!")
        await ctx.send(file=discord.File(fp=csv_bytes, filename=filename))

    @commands.command(name="databaserepair", aliases=["dbrepair", "backfill"])
    async def databaserepair_command(self, ctx: commands.Context, limit_arg: Optional[str] = "all"):
        """Owner-only command: Performs a full historical backfill scan across text channels and threads to rebuild SQLite stats and timestamps."""
        if Config.is_testing():
            print(f"[TEST LOG] !databaserepair command invoked by {ctx.author} (Guild ID: {ctx.guild.id}, Limit: {limit_arg})", flush=True)

        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        # Strict restriction: Server Owner check
        if not Config.is_owner(ctx.author, ctx.guild):
            await ctx.send("You do not have permission to run this command.")
            return

        # Parse limit argument ("all", "full", number, or blank)
        limit: Optional[int] = None
        if limit_arg and limit_arg.lower() not in ["all", "full"]:
            try:
                limit = int(limit_arg)
            except ValueError:
                await ctx.send("Invalid limit parameter. Usage: `!databaserepair` (scans all) or `!databaserepair 500`.")
                return

        limit_desc = f"up to `{limit:,}` messages per channel/thread" if limit else "**ALL** historical messages"
        status_msg = await ctx.send(f"Starting database repair & backfill of {limit_desc} across text channels, forums, and threads in **{ctx.guild.name}**...")
        
        self.is_backfilling = True
        try:
            count = 0
            bot_count = 0
            last_edit_count = 0

            # Gather scannable text & forum channels
            scannable_channels = list(ctx.guild.text_channels)
            if hasattr(ctx.guild, "forum_channels"):
                scannable_channels.extend(ctx.guild.forum_channels)

            # 1. Scan Main Text Channels
            for channel in ctx.guild.text_channels:
                try:
                    async for message in channel.history(limit=limit, oldest_first=False):
                        if message.author.bot:
                            bot_count += 1
                            continue
                        # Attachments counted ONLY for Showcase Channel posts
                        showcase_channel_id = Config.get_showcase_channel_id(ctx.guild.id)
                        attachment_count = len(message.attachments) if channel.id == showcase_channel_id else 0
                        database.record_message(ctx.guild.id, message.author.id, attachment_count)
                        
                        # Record reactions received for showcase channel posts
                        if channel.id == showcase_channel_id and message.reactions:
                            total_rx = sum(r.count for r in message.reactions)
                            if total_rx > 0:
                                database.record_reaction_received(ctx.guild.id, message.author.id, count=total_rx)

                        count += 1

                        if count - last_edit_count >= 1000:
                            last_edit_count = count
                            try:
                                await status_msg.edit(content=f"Repairing history in **{ctx.guild.name}**... Processed **{count:,}** human msgs ({bot_count:,} bot msgs skipped)...")
                            except Exception:
                                pass
                except Exception as e:
                    logger.error(f"Error scanning #{channel.name}: {e}")

            # 2. Scan Active & Archived Threads in Text + Forum Channels
            scanned_thread_ids = set()
            for channel in scannable_channels:
                threads_to_scan = []
                
                try:
                    threads_to_scan.extend(channel.threads)
                except Exception:
                    pass

                try:
                    async for thread in channel.archived_threads(private=False):
                        threads_to_scan.append(thread)
                except Exception:
                    pass

                try:
                    async for thread in channel.archived_threads(private=True):
                        threads_to_scan.append(thread)
                except Exception:
                    pass

                for thread in threads_to_scan:
                    if thread.id in scanned_thread_ids:
                        continue
                    scanned_thread_ids.add(thread.id)
                    try:
                        async for message in thread.history(limit=limit, oldest_first=False):
                            if message.author.bot:
                                bot_count += 1
                                continue
                            showcase_channel_id = Config.get_showcase_channel_id(ctx.guild.id)
                            is_showcase_thread = getattr(thread, "parent_id", None) == showcase_channel_id
                            attachment_count = len(message.attachments) if is_showcase_thread else 0
                            database.record_message(ctx.guild.id, message.author.id, attachment_count)
                            count += 1

                            if count - last_edit_count >= 1000:
                                last_edit_count = count
                                try:
                                    await status_msg.edit(content=f"Repairing threads in **{ctx.guild.name}**... Processed **{count:,}** human msgs ({bot_count:,} bot msgs skipped)...")
                                except Exception:
                                    pass
                    except Exception as e:
                        logger.error(f"Error scanning thread '{thread.name}' in #{channel.name}: {e}")

            # 3. Retroactively evaluate achievements
            await status_msg.edit(content=f"Message scan complete! Evaluating retroactive achievements & assigning earned roles for **{ctx.guild.name}**...")
            
            with database.get_db() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT user_id FROM user_stats WHERE guild_id = ?", (ctx.guild.id,))
                db_users = cursor.fetchall()

            awarded_count = 0
            user_awards_summary = []
            for row in db_users:
                u_id = row["user_id"]
                u_stats = database.get_user_stats(ctx.guild.id, u_id)
                member = ctx.guild.get_member(u_id)
                if u_stats and member:
                    unlocked = await evaluate_user_achievements(ctx.guild, member, u_stats)
                    if unlocked:
                        awarded_count += len(unlocked)
                        unlocked_names = ", ".join([f"`{ach.role_name}`" for ach in unlocked])
                        user_awards_summary.append(f"• **{member.display_name}**: {unlocked_names}")

            await status_msg.edit(content=f"Database repair complete! Processed **{count:,}** human messages across channels & {len(scanned_thread_ids)} threads (**{bot_count:,}** bot msgs skipped). Assigned **{awarded_count}** achievement roles!")

            if user_awards_summary:
                ach_channel_id = Config.get_achievement_channel_id(ctx.guild.id)
                ach_channel = self.bot.get_channel(ach_channel_id) if ach_channel_id > 0 else ctx.channel
                if ach_channel:
                    summary_text = "\n".join(user_awards_summary[:20])
                    if len(user_awards_summary) > 20:
                        summary_text += f"\n*...and {len(user_awards_summary) - 20} more members*"
                    
                    embed = discord.Embed(
                        title="Historical Achievement Audit Complete",
                        description=f"The database repair scan has finished! **{awarded_count}** achievement roles were awarded to qualifying members:\n\n{summary_text}",
                        color=discord.Color.gold(),
                        timestamp=datetime.now()
                    )
                    embed.set_footer(text=f"Server: {ctx.guild.name}")
                    try:
                        await ach_channel.send(embed=embed)
                    except Exception as e:
                        logger.error(f"Failed to send backfill achievement summary embed: {e}")
        finally:
            self.is_backfilling = False

    @commands.hybrid_command(name="stats", description="Displays engagement statistics for a member (or yourself).")
    async def user_stats(self, ctx: commands.Context, target: Optional[discord.Member] = None):
        """Displays engagement statistics for a specific member (or yourself if no member is specified)."""
        logger.debug(f"!stats command invoked by {ctx.author} for target {target or ctx.author} (Guild ID: {ctx.guild.id})")

        if not Config.is_guild_allowed(ctx.guild.id):
            if ctx.interaction:
                await ctx.interaction.response.send_message("Bot is in Testing Mode and restricted to the test server.", ephemeral=True)
            else:
                await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        is_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator

        # Non-administrators can only view their own stats
        if not is_admin:
            target_member = ctx.author
        else:
            target_member = target or ctx.author

        stats = database.get_user_stats(ctx.guild.id, target_member.id)
        if not stats:
            msg = f"No recorded engagement statistics found for **{target_member.display_name}** yet."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=(target_member == ctx.author))
            else:
                await ctx.send(msg)
            return

        # Format voice time (seconds to hours & minutes)
        total_seconds = stats.get("voice_seconds", 0)
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        voice_str = f"{hours}h {minutes}m" if hours > 0 else f"{minutes}m"

        # Build clean Embed stats card
        embed = discord.Embed(
            title=f"Engagement Stats: {target_member.display_name}",
            color=discord.Color.blue(),
            timestamp=datetime.now()
        )
        if target_member.display_avatar:
            embed.set_thumbnail(url=target_member.display_avatar.url)

        embed.add_field(name="Messages Sent", value=f"**{stats.get('message_count', 0):,}**", inline=True)
        embed.add_field(name="MOCs / Attachments", value=f"**{stats.get('attachments_sent', 0):,}**", inline=True)
        embed.add_field(name="Reactions Added", value=f"**{stats.get('reactions_added', 0):,}**", inline=True)
        embed.add_field(name="Reactions Received", value=f"**{stats.get('reactions_received', 0):,}**", inline=True)
        embed.add_field(name="Brickognize Lookups", value=f"**{stats.get('brickognize_uses', 0):,}**", inline=True)
        embed.add_field(name="Voice Time", value=f"**{voice_str}**", inline=True)
        embed.add_field(name="First Active", value=f"`{str(stats.get('first_seen', 'N/A'))[:19]}`", inline=True)

        embed.set_footer(text=f"User ID: {target_member.id} | Server: {ctx.guild.name}")

        if ctx.interaction:
            await ctx.interaction.response.send_message(embed=embed, ephemeral=(target_member == ctx.author))
        else:
            if target_member == ctx.author:
                view = StatsDismissView(ctx.author.id)
                await ctx.send(embed=embed, view=view)
            else:
                await ctx.send(embed=embed)

    async def evaluate_guild_inactivity(self, guild: discord.Guild) -> int:
        """Audits guild members for inactivity over {Config.INACTIVITY_DAYS_THRESHOLD} days and assigns configured inactive role."""
        inactive_role_id = Config.get_inactive_role_id(guild.id)
        role = guild.get_role(inactive_role_id) if inactive_role_id > 0 else None
        if not role:
            role = discord.utils.get(guild.roles, name="Members to Purge")

        if not role:
            logger.error(f"[{guild.name}] Failed to resolve inactive role (ID {inactive_role_id} or name 'Members to Purge')")
            return 0

        assigned_count = 0
        now = datetime.now()

        for member in guild.members:
            if member.bot:
                continue

            # Determine last seen timestamp from SQLite database or Discord joined_at
            stats = database.get_user_stats(guild.id, member.id)
            db_last_seen = None
            if stats and stats.get("last_seen"):
                try:
                    raw_ls = str(stats["last_seen"])[:19]
                    db_last_seen = datetime.strptime(raw_ls, "%Y-%m-%d %H:%M:%S")
                except Exception:
                    pass

            joined_date = member.joined_at.replace(tzinfo=None) if member.joined_at else None

            if db_last_seen and joined_date:
                last_seen_dt = max(db_last_seen, joined_date)
            else:
                last_seen_dt = db_last_seen or joined_date

            if not last_seen_dt:
                continue

            days_inactive = (now - last_seen_dt).days
            if days_inactive > Config.INACTIVITY_DAYS_THRESHOLD:
                if role not in member.roles:
                    try:
                        await member.add_roles(role, reason="User has not been active or seen on the server in over {Config.INACTIVITY_DAYS_THRESHOLD} days")
                        assigned_count += 1
                        logger.info(f"[{guild.name}] Assigned role '{role.name}' to {member.display_name} (inactive for {days_inactive} days)")

                        lounge_channel_id = Config.get_inactive_lounge_channel_id(guild.id)
                        if lounge_channel_id > 0:
                            lounge_channel = guild.get_channel(lounge_channel_id)
                            if not lounge_channel:
                                try:
                                    lounge_channel = await guild.fetch_channel(lounge_channel_id)
                                except Exception:
                                    lounge_channel = None
                            if lounge_channel:
                                notice_text = f"{member.mention} - Your account has not been active on this server for quite some time, and is scheduled for removal. Please react to this message with an emoji, or respond with a message if you would like to remain in the {Config.LUG_NAME} server."
                                await lounge_channel.send(content=notice_text)
                    except Exception as e:
                        logger.error(f"[{guild.name}] Failed to assign role '{role.name}' to {member.display_name}: {e}")
            else:
                if role in member.roles:
                    try:
                        await member.remove_roles(role, reason=f"User active within last {Config.INACTIVITY_DAYS_THRESHOLD} days ({days_inactive} days ago)")
                        logger.info(f"[{guild.name}] Removed inactive role '{role.name}' from {member.display_name} (active {days_inactive} days ago)")
                    except Exception as e:
                        logger.error(f"[{guild.name}] Failed to remove inactive role '{role.name}' from {member.display_name}: {e}")

        return assigned_count

    @commands.command(name="checkinactivity", aliases=["checkinactive", "inactivitysweep"])
    async def check_inactivity_command(self, ctx: commands.Context):
        """Server owner command: Manually triggers an immediate inactivity evaluation sweep for members not seen in over {Config.INACTIVITY_DAYS_THRESHOLD} days."""
        logger.debug(f"!checkinactivity command invoked by {ctx.author} (Guild ID: {ctx.guild.id})")

        if not Config.is_guild_allowed(ctx.guild.id):
            logger.debug(f"!checkinactivity blocked: Guild ID {ctx.guild.id} not allowed in testing mode.")
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not Config.is_owner(ctx.author, ctx.guild):
            logger.debug(f"!checkinactivity blocked: {ctx.author} is not Server Owner.")
            await ctx.send("You do not have permission to run this command. Server Owner access required.")
            return


        status_msg = await ctx.send(f"Starting inactivity evaluation sweep for members not seen in over {Config.INACTIVITY_DAYS_THRESHOLD} days in **{ctx.guild.name}**...")

        assigned_count = await self.evaluate_guild_inactivity(ctx.guild)

        await status_msg.edit(content=f"Inactivity sweep complete for **{ctx.guild.name}**! Assigned inactive role to **{assigned_count}** members not seen in over {Config.INACTIVITY_DAYS_THRESHOLD} days.")

    @commands.command(name="kickinactiveusers")
    async def kick_inactive_users_command(self, ctx: commands.Context):
        """Owner-only command: Interactively reviews and kicks users assigned the inactive member role."""
        logger.debug(f"!kickinactiveusers command invoked by {ctx.author} (Guild ID: {ctx.guild.id})")

        if not Config.is_guild_allowed(ctx.guild.id):
            logger.debug(f"!kickinactiveusers blocked: Guild ID {ctx.guild.id} not allowed in testing mode.")
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not Config.is_owner(ctx.author, ctx.guild):
            logger.debug(f"!kickinactiveusers blocked: {ctx.author} (ID: {ctx.author.id}) is not the authorized server owner.")
            await ctx.send("You do not have permission to run this command.")
            return

        inactive_role_id = Config.get_inactive_role_id(ctx.guild.id)
        role = ctx.guild.get_role(inactive_role_id) if inactive_role_id > 0 else None
        if not role:
            role = discord.utils.get(ctx.guild.roles, name="Members to Purge")

        if not role:
            await ctx.send(f"Could not find inactive role (ID `{inactive_role_id}` or name `Members to Purge`).")
            return

        # Gather target members with inactive role assigned
        target_members = [m for m in ctx.guild.members if not m.bot and role in m.roles]

        if not target_members:
            await ctx.send(f"No members currently have the **{role.name}** role to kick.")
            return

        # 1. Output complete list of users to be kicked
        user_list_lines = [f"{idx}. **{m.display_name}** (`@{m.name}`) - ID: `{m.id}`" for idx, m in enumerate(target_members, start=1)]
        list_text = "\n".join(user_list_lines)
        if len(list_text) > 3800:
            list_text = "\n".join(user_list_lines[:25]) + f"\n\n*...and {len(target_members) - 25} more member(s)*"

        embed = discord.Embed(
            title=f"Inactive Members Purge List ({len(target_members)} Total)",
            description=f"The following members have the **{role.name}** role assigned:\n\n{list_text}",
            color=discord.Color.red(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {ctx.guild.name} | Interactive Inactivity Purge")

        # Initial prompt warning with Yes/No View
        prompt_view = PurgeInitialConfirmView(ctx.author.id)
        prompt_msg = await ctx.send(
            content=f"**WARNING:** You are about to initiate an interactive purge of **{len(target_members)}** inactive member(s). Would you like to proceed?",
            embed=embed,
            view=prompt_view
        )

        await prompt_view.wait()

        if prompt_view.value is not True:
            await prompt_msg.edit(content="Inactivity purge cancelled. No users were kicked.", embed=None, view=None)
            return

        await prompt_msg.edit(content=f"Starting step-by-step kick review for **{len(target_members)}** member(s)...", embed=None, view=None)

        kicked_count = 0
        skipped_count = 0
        failed_count = 0

        # 2. Step-by-step confirmation loop
        for idx, member in enumerate(target_members, start=1):
            step_embed = discord.Embed(
                title=f"Kick Confirmation ({idx}/{len(target_members)})",
                description=(
                    f"**Member:** {member.mention} ({member.display_name})\n"
                    f"**Username:** `@{member.name}`\n"
                    f"**User ID:** `{member.id}`\n\n"
                    f"Are you sure you want to kick **{member.display_name}**?"
                ),
                color=discord.Color.orange(),
                timestamp=datetime.now()
            )
            step_embed.set_footer(text=f"Server: {ctx.guild.name} | Step {idx} of {len(target_members)}")

            step_view = IndividualMemberKickView(ctx.author.id)
            step_msg = await ctx.send(embed=step_embed, view=step_view)

            await step_view.wait()

            if step_view.value is True:
                try:
                    await member.kick(reason=f"Inactivity purge confirmed by server owner: assigned {role.name} role")
                    kicked_count += 1
                    logger.info(f"[{ctx.guild.name}] Kicked inactive member {member.display_name} (ID: {member.id})")
                    await step_msg.edit(content=f"Kicked **{member.display_name}**.", embed=None, view=None)
                except Exception as e:
                    failed_count += 1
                    logger.error(f"[{ctx.guild.name}] Failed to kick member {member.display_name} (ID: {member.id}): {e}")
                    await step_msg.edit(content=f"Failed to kick **{member.display_name}**: `{e}`", embed=None, view=None)
            elif step_view.value is False:
                skipped_count += 1
                logger.info(f"[{ctx.guild.name}] Skipped kicking member {member.display_name} (ID: {member.id})")
                await step_msg.edit(content=f"Skipped **{member.display_name}**.", embed=None, view=None)
            else:
                # Timed out waiting for owner button click
                logger.warning(f"[{ctx.guild.name}] Kick prompt for {member.display_name} timed out.")
                await step_msg.edit(content=f"Prompt timed out for **{member.display_name}**. Purge process paused.", embed=None, view=None)
                break

            await asyncio.sleep(1.0)

        # 3. Final Summary Report
        summary_embed = discord.Embed(
            title="Inactivity Kick Purge Summary",
            description=(
                f"**Purge Process Finished for {ctx.guild.name}**\n\n"
                f"• **Kicked:** {kicked_count}\n"
                f"• **Skipped:** {skipped_count}\n"
                f"• **Failed:** {failed_count}\n"
                f"• **Total Processed:** {kicked_count + skipped_count + failed_count}/{len(target_members)}"
            ),
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        summary_embed.set_footer(text=f"Server: {ctx.guild.name}")
        await ctx.send(embed=summary_embed)

async def setup(bot: commands.Bot):
    await bot.add_cog(TrackerCog(bot))

