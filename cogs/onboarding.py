import discord
import logging
from datetime import datetime, timedelta, timezone
from discord.ext import commands
from typing import Optional

from config import Config
import database

logger = logging.getLogger("RVIS_OnboardingCog")

SPECIAL_INVITE_NAMES = Config.get_special_invite_names()

async def get_or_fetch_role(guild: discord.Guild, role_id: int, role_name_slug: str, fallback_display_name: str, color: Optional[discord.Color] = None) -> Optional[discord.Role]:
    """
    Attempts to retrieve role by exact configured ID first.
    If role_id > 0 and exists in guild, returns it.
    Otherwise falls back to get_or_create_managed_role by name/slug.
    """
    if color is None:
        color = discord.Color.light_gray()
        
    if role_id > 0:
        role = guild.get_role(role_id)
        if role:
            return role
    from utils.role_manager import get_or_create_managed_role
    return await get_or_create_managed_role(guild, role_name_slug, fallback_display_name, color)

class OnboardingCog(commands.Cog):
    """Handles member onboarding, welcome messages, goodbye audit logs, rules verification, reaction roles, and invite tracking."""
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # Cache structure: Dict[guild_id, Dict[code, Dict[str, Any]]]
        self.invite_cache = {}
        # Short-lived buffer for invites deleted right before on_member_join (e.g., 1-use invites)
        self.recently_deleted_invites = {}

    async def update_invite_cache(self, guild: discord.Guild):
        """Fetches active invites for a guild and updates the local invite cache."""
        if not guild or not guild.me or not guild.me.guild_permissions.manage_guild:
            return
        try:
            invites = await guild.invites()
            self.invite_cache[guild.id] = {
                inv.code: {
                    "uses": inv.uses,
                    "max_uses": inv.max_uses,
                    "expires_at": inv.expires_at,
                    "inviter_id": inv.inviter.id if inv.inviter else None,
                    "inviter_name": str(inv.inviter) if inv.inviter else "Server / Direct Link",
                    "channel_name": inv.channel.name if inv.channel else "sign-up"
                }
                for inv in invites
            }
            logger.info(f"Updated invite cache for guild {guild.name} ({len(invites)} active invites)")
        except Exception as e:
            logger.warning(f"Could not fetch invites for guild {guild.name}: {e}")

    @commands.Cog.listener()
    async def on_ready(self):
        """Refreshes invite cache for all allowed guilds on ready."""
        for guild in self.bot.guilds:
            if Config.is_guild_allowed(guild.id) and Config.is_feature_enabled("MEE6_REPLACEMENT", guild.id):
                await self.update_invite_cache(guild)

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        if invite.guild and Config.is_guild_allowed(invite.guild.id):
            await self.update_invite_cache(invite.guild)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite):
        if invite.guild and Config.is_guild_allowed(invite.guild.id):
            guild_id = invite.guild.id
            if guild_id in self.invite_cache and invite.code in self.invite_cache[guild_id]:
                cached_entry = dict(self.invite_cache[guild_id][invite.code])
                cached_entry["deleted_at"] = datetime.now(timezone.utc)
                self.recently_deleted_invites.setdefault(guild_id, {})[invite.code] = cached_entry
                del self.invite_cache[guild_id][invite.code]

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        """Auto-assigns UNVERIFIED role, tracks invite link used, and sends welcome message upon member join."""
        if member.bot:
            return

        if not member.guild or not Config.is_guild_allowed(member.guild.id):
            return

        if not Config.is_feature_enabled("MEE6_REPLACEMENT", member.guild.id):
            return

        # 1. Invite Tracking: Determine which invite link was accepted
        used_invite_info = None
        if member.guild.me and member.guild.me.guild_permissions.manage_guild:
            try:
                now_utc = datetime.now(timezone.utc)
                new_invites = await member.guild.invites()
                cached_invites = self.invite_cache.get(member.guild.id, {})

                for inv in new_invites:
                    cached_data = cached_invites.get(inv.code)
                    old_uses = cached_data["uses"] if cached_data else 0
                    if inv.uses > old_uses:
                        inviter_display = SPECIAL_INVITE_NAMES[inv.code] if inv.code in SPECIAL_INVITE_NAMES else (str(inv.inviter) if inv.inviter else "Server / Direct Link")
                        used_invite_info = {
                            "inviter_id": inv.inviter.id if inv.inviter else None,
                            "inviter_name": inviter_display,
                            "channel_name": inv.channel.name if inv.channel else "sign-up",
                            "invite_code": inv.code,
                            "uses_count": inv.uses
                        }
                        break

                # Prune stale recently_deleted_invites (> 15 seconds old)
                recent_deleted = self.recently_deleted_invites.get(member.guild.id, {})
                cutoff = now_utc - timedelta(seconds=15)
                recent_deleted = {
                    code: data for code, data in recent_deleted.items()
                    if data.get("deleted_at", now_utc) >= cutoff
                }
                self.recently_deleted_invites[member.guild.id] = recent_deleted

                # Fallback: Match single-use or final-use invites that Discord deleted upon join
                if not used_invite_info:
                    new_codes = {inv.code for inv in new_invites}
                    candidates = dict(recent_deleted)
                    for code, data in cached_invites.items():
                        if code not in new_codes and code not in candidates:
                            candidates[code] = data

                    for code, data in candidates.items():
                        max_uses = data.get("max_uses") or 0
                        old_uses = data.get("uses") or 0
                        expires_at = data.get("expires_at")
                        if max_uses > 0 and (old_uses + 1 == max_uses):
                            if expires_at is None or expires_at > now_utc:
                                inviter_display = SPECIAL_INVITE_NAMES[code] if code in SPECIAL_INVITE_NAMES else data.get("inviter_name", "Server / Direct Link")
                                used_invite_info = {
                                    "inviter_id": data.get("inviter_id"),
                                    "inviter_name": inviter_display,
                                    "channel_name": data.get("channel_name", "sign-up"),
                                    "invite_code": code,
                                    "uses_count": old_uses + 1
                                }
                                recent_deleted.pop(code, None)
                                break

                # Refresh cache after lookup
                self.invite_cache[member.guild.id] = {
                    inv.code: {
                        "uses": inv.uses,
                        "max_uses": inv.max_uses,
                        "expires_at": inv.expires_at,
                        "inviter_id": inv.inviter.id if inv.inviter else None,
                        "inviter_name": str(inv.inviter) if inv.inviter else "Server / Direct Link",
                        "channel_name": inv.channel.name if inv.channel else "sign-up"
                    }
                    for inv in new_invites
                }
            except Exception as e:
                logger.warning(f"Failed to inspect invite usage for {member.display_name}: {e}")

        # Save invite tracking metadata to SQLite
        if used_invite_info:
            database.save_member_invite(
                guild_id=member.guild.id,
                user_id=member.id,
                inviter_id=used_invite_info["inviter_id"],
                inviter_name=used_invite_info["inviter_name"],
                channel_name=used_invite_info["channel_name"],
                invite_code=used_invite_info["invite_code"],
                uses_count=used_invite_info["uses_count"]
            )
            logger.info(f"Recorded invite data for {member.display_name}: Inviter={used_invite_info['inviter_name']}, Channel=#{used_invite_info['channel_name']}, Uses={used_invite_info['uses_count']}")
        audit_thread_id = Config.get_audit_thread_id(member.guild.id)
        target_channel = None

        if audit_thread_id > 0:
            target_channel = self.bot.get_channel(audit_thread_id)
            if not target_channel:
                try:
                    target_channel = await self.bot.fetch_channel(audit_thread_id)
                except Exception as e:
                    logger.warning(f"Could not fetch audit thread {audit_thread_id} in {member.guild.name}: {e}")

        if target_channel:
            if used_invite_info:
                audit_description = (
                    f"Recorded invite data for {member.display_name}: "
                    f"Inviter={used_invite_info['inviter_name']}, "
                    f"Channel=#{used_invite_info['channel_name']}, "
                    f"Uses={used_invite_info['uses_count']}"
                )
            else:
                audit_description = (
                    f"New member {member.display_name} joined, "
                    f"but the invite source could not be determined."
                )

            embed = discord.Embed(
                title="New Member Invite Details",
                description=audit_description,
                color=discord.Color.dark_gray(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {member.guild.name} | Audit Log")
            try:
                await target_channel.send(embed=embed)
            except Exception as e:
                logger.error(f"Error logging member invite details: {e}")

        unverified_role_id = Config.get_unverified_role_id(member.guild.id)
        unverified_role = await get_or_fetch_role(member.guild, unverified_role_id, "unverified", "UNVERIFIED", discord.Color.light_gray())
        
        # 2. Assign UNVERIFIED Role
        if unverified_role:
            try:
                await member.add_roles(unverified_role, reason="New member onboarding auto-assignment")
                logger.info(f"Assigned UNVERIFIED role to new member {member.display_name} in {member.guild.name}")
            except Exception as e:
                logger.error(f"Failed to assign UNVERIFIED role to {member.display_name}: {e}")

        # 3. Resolve Sign-Up Channel dynamically for member's guild
        signup_channel_id = Config.get_signup_channel_id(member.guild.id)
        signup_channel = member.guild.get_channel(signup_channel_id) if signup_channel_id > 0 else None
        if not signup_channel:
            signup_channel = discord.utils.get(member.guild.text_channels, name="sign-up") or discord.utils.get(member.guild.text_channels, name="signup")

        if signup_channel:
            signup_link = f"https://discord.com/channels/{member.guild.id}/{signup_channel.id}"
        elif signup_channel_id > 0:
            signup_link = f"https://discord.com/channels/{member.guild.id}/{signup_channel_id}"
        else:
            signup_link = "our sign-up channel"

        # 4. Send Welcome Message via Direct Message
        welcome_text = (
            f"Welcome to the {member.guild.name} discord. Initial Membership Requirements:\n"
            f"- {Config.LUG_NAME} is an Adult Fan of LEGO (AFOL) community (18+).\n"
            + (f"- Please share your contact information here to receive meeting and event invitations: {Config.LUG_CONTACT_URL}\n\n" if Config.LUG_CONTACT_URL else "\n")
            + "Before you are approved for access to the other channels on this server, please review the rules in our sign up channel:\n"
            f"{signup_link}\n\n"
            "Once you acknowledge our rules, tell us a bit about yourself in the general channel. Your name, location, favorite LEGO theme, or anything else you'd like to share."
        )

        try:
            await member.send(content=welcome_text)
            logger.info(f"Sent welcome DM to new member {member.display_name}")
        except Exception as e:
            logger.warning(f"Could not send welcome DM to {member.display_name} (DMs disabled): {e}")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        """Logs member departure in audit log channel/thread."""
        if not member.guild or not Config.is_guild_allowed(member.guild.id):
            return

        if not Config.is_feature_enabled("MEE6_REPLACEMENT", member.guild.id):
            return

        audit_thread_id = Config.get_audit_thread_id(member.guild.id)
        target_channel = None

        if audit_thread_id > 0:
            target_channel = self.bot.get_channel(audit_thread_id)
            if not target_channel:
                try:
                    target_channel = await self.bot.fetch_channel(audit_thread_id)
                except Exception as e:
                    logger.warning(f"Could not fetch audit thread {audit_thread_id} in {member.guild.name}: {e}")

        if not target_channel:
            queue_channel_id = Config.get_queue_channel_id(member.guild.id)
            if queue_channel_id > 0:
                target_channel = self.bot.get_channel(queue_channel_id)

        if target_channel:
            embed = discord.Embed(
                title="Member Left Server",
                description=f"**Member:** {member.mention} ({member.display_name})\n**ID:** {member.id}",
                color=discord.Color.dark_gray(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {member.guild.name} | Audit Log")
            try:
                await target_channel.send(embed=embed)
            except Exception as e:
                logger.error(f"Error logging member exit: {e}")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """Listens for rules acknowledgement reactions, performs role swap, and posts General Channel welcome announcement."""
        if not payload.guild_id or not Config.is_guild_allowed(payload.guild_id):
            return

        if not Config.is_feature_enabled("MEE6_REPLACEMENT", payload.guild_id):
            return

        if str(payload.emoji) != "👍":
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return

        member = guild.get_member(payload.user_id)
        if not member or member.bot:
            return

        # Check sign-up channel ID
        signup_channel_id = Config.get_signup_channel_id(guild.id)
        if signup_channel_id > 0 and payload.channel_id != signup_channel_id:
            return

        # Verify target rules message ID if tracked
        tracked_msg_id = database.get_rules_message_id(guild.id)
        if tracked_msg_id and payload.message_id != tracked_msg_id:
            return

        # Perform Role Swap: Remove UNVERIFIED -> Assign Tier 1 Member Role
        unverified_role_id = Config.get_unverified_role_id(guild.id)
        member_role_id = Config.get_member_role_id(guild.id)

        unverified_role = await get_or_fetch_role(guild, unverified_role_id, "unverified", "UNVERIFIED", discord.Color.light_gray())
        member_role = await get_or_fetch_role(guild, member_role_id, "member", "New Discord Member" if guild.id == Config.PROD_GUILD_ID else "Member", discord.Color.blue())

        was_unverified = bool(unverified_role and unverified_role in member.roles)
        already_verified_db = database.is_member_verified(guild.id, member.id)

        if unverified_role and unverified_role in member.roles:
            try:
                await member.remove_roles(unverified_role, reason="Rules acknowledged via reaction")
                logger.info(f"[{guild.name}] Removed UNVERIFIED role from {member.display_name}")
            except Exception as e:
                logger.error(f"[{guild.name}] Failed to remove UNVERIFIED role from {member.display_name}: {e}")

        if member_role and member_role not in member.roles:
            try:
                await member.add_roles(member_role, reason="Rules acknowledged via reaction")
                logger.info(f"[{guild.name}] Assigned Tier 1 Member role ({member_role.name}) to {member.display_name}")
            except Exception as e:
                logger.error(f"[{guild.name}] Failed to assign Tier 1 Member role to {member.display_name}: {e}")

        database.record_member_verification(guild.id, member.id)
        logger.info(f"Verified member {member.display_name} in {guild.name} (Role swap evaluation complete)")

        # Gate duplicate General Channel welcome announcements for already-verified members
        if not was_unverified:
            logger.info(f"[{guild.name}] {member.display_name} did not have the unverified role. Skipping duplicate General channel announcement.")
            try:
                dm_guidance = (
                    f"Hello {member.display_name}!\n\n"
                    f"You are already verified on {guild.name}.\n\n"
                    f"If you are experiencing limited access to certain server channels, please note that channel visibility and tier access are managed automatically based on server participation level and account tier. Re-reacting to rules does not reset channel permissions.\n\n"
                    f"If you have any questions or need account assistance, please contact a server Admin."
                )
                await member.send(content=dm_guidance)
            except discord.Forbidden:
                pass
            except Exception as e:
                logger.warning(f"Failed to send re-verification DM guidance to {member.display_name}: {e}")
            return

        # Post General Channel Welcome Announcement for truly new unverified members
        general_channel_id = Config.get_general_channel_id(guild.id)
        if general_channel_id > 0:
            general_channel = self.bot.get_channel(general_channel_id)
            if general_channel:
                showcase_id = Config.get_showcase_channel_id(guild.id)
                showcase_channel = self.bot.get_channel(showcase_id) if showcase_id > 0 else None
                showcase_str = showcase_channel.mention if showcase_channel else "#moc-showcase"

                brick_id = Config.get_brickognize_channel_id(guild.id)
                brick_channel = self.bot.get_channel(brick_id) if brick_id > 0 else None
                brick_str = brick_channel.mention if brick_channel else "#brickognize"

                general_str = general_channel.mention

                announcement_text = (
                    f"Welcome to {Config.LUG_NAME} {member.mention}!\n\n"
                    f"Here is a quick overview to help you navigate the {Config.LUG_NAME} Discord:\n\n"
                    f"**Finding Upcoming Meetings & Events:**\n"
                    f"We use Discord's built-in Calendar for all events. Look at the very top of the channel list (above all text channels) and tap Events (calendar icon) to see upcoming meetings, socials, and public displays. On mobile, swipe right to open the channel drawer to find it at the top.\n\n"
                    f"**Channels to Check out:**\n"
                    f"• {showcase_str} : Post photos of your custom LEGO creations (MOCs) and set MODs builds.\n"
                    f"• {brick_str} : Upload photos of unidentified LEGO Minifigures, parts or sets for instant identification with the [brickognize](https://brickognize.com/) api.\n"
                    f"• {general_str} : Say hello, introduce yourself (your name, location, favorite LEGO themes), and chat with local builders.\n\n"
                    f"**Server Commands & Help:**\n"
                    f"Type **`/help`** anywhere to view available commands and lookup tools (like `!set`, `!instructions`, and `!alternates`).\n\n"
                    f"**Progressive Channel Access & Achievements:**\n"
                    f"As you participate in chat, share builds, and get acclimated to the club, additional server channels (such as deal alerts and achievement roles) will unlock automatically for your account.\n\n"
                    f"Glad to have you with us!"
                )

                try:
                    await general_channel.send(content=announcement_text)
                    logger.info(f"Posted General Channel welcome announcement for {member.display_name} in #{general_channel.name}")
                except Exception as e:
                    logger.error(f"Failed to post General Channel welcome announcement: {e}")


    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        if not channel.guild or not Config.is_guild_allowed(channel.guild.id):
            return
        if not Config.is_feature_enabled("PROGRESSIVE_UNLOCKING", channel.guild.id):
            return
        if channel.category:
            try:
                await channel.edit(sync_permissions=True, reason="Auto-syncing newly created channel with category perms")
                logger.info(f"[{channel.guild.name}] Auto-synced permissions for new channel #{channel.name} under category '{channel.category.name}'")
            except Exception as e:
                logger.warning(f"[{channel.guild.name}] Could not auto-sync perms for #{channel.name}: {e}")

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
        if not after.guild or not Config.is_guild_allowed(after.guild.id):
            return
        if not Config.is_feature_enabled("PROGRESSIVE_UNLOCKING", after.guild.id):
            return
        if before.category != after.category and after.category:
            archive_cat_id = Config.get_archive_category_id(after.guild.id)
            if archive_cat_id > 0 and after.category.id == archive_cat_id:
                logger.info(f"[{after.guild.name}] Channel #{after.name} moved to Archive category '{after.category.name}'. Bypassing bot auto-sync to allow native Discord UI archive.")
                return

            try:
                await after.edit(sync_permissions=True, reason="Auto-syncing permissions for channel moved to new category")
                logger.info(f"[{after.guild.name}] Auto-synced permissions for moved channel #{after.name} to category '{after.category.name}'")
            except Exception as e:
                logger.warning(f"[{after.guild.name}] Could not auto-sync perms for moved channel #{after.name}: {e}")

    @commands.command(name="postrules")
    async def post_rules_command(self, ctx: commands.Context):
        """Admin command: Posts official clean zero-emoji rules embed with initial thumbs-up reaction attached."""
        if not Config.is_guild_allowed(ctx.guild.id):
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        has_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator
        if not has_admin:
            await ctx.send("Only Administrators can post rules.")
            return

        signup_channel_id = Config.get_signup_channel_id(ctx.guild.id)
        target_channel = self.bot.get_channel(signup_channel_id) if signup_channel_id > 0 else ctx.channel

        rules_title = f"Welcome to the {Config.LUG_NAME} Discord Lobby / Waiting Room"
        rules_description = (
            "Please read all of the posted message below, and be sure to react to this message by clicking the thumbs up reaction below to acknowledge our rules and gain access to the rest of our discord server.\n\n"
            "**Initial Membership Requirements:**\n"
            "- The Member is at least 18 years old\n"
            + (f"- Please share your contact information using our mailing list form: {Config.LUG_CONTACT_URL}\n\n" if Config.LUG_CONTACT_URL else "\n")
            + "**Server Rules:**\n"
            "1. Treat everyone with respect.\n"
            "2. No self-promotion or spam. This includes DMing fellow members.\n"
            "3. No NSFW or obscene content.\n"
            "4. If you see something against the rules or something that makes you feel unsafe, let an admin know. We want this server to be a welcoming space!\n\n"
            + (f"**Official Resources:**\n• [Official By-Laws]({Config.LUG_BYLAWS_URL})\n" if Config.LUG_BYLAWS_URL else "")
            + (f"• [New Member Welcome Packet]({Config.LUG_WELCOME_PACKET_URL})\n\n" if Config.LUG_WELCOME_PACKET_URL else "\n")
            + "React to this message by clicking the thumbs up reaction below to acknowledge our rules, obtain account approval, and access the rest of our server."
        )

        embed = discord.Embed(
            title=rules_title,
            description=rules_description,
            color=discord.Color.red(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {ctx.guild.name} | {Config.LUG_NAME} Rules & Onboarding")

        try:
            msg = await target_channel.send(embed=embed)
            await msg.add_reaction("👍")
            database.save_rules_message_id(ctx.guild.id, msg.id)
            await ctx.send(f"Successfully posted official rules embed to {target_channel.mention} (Message ID: {msg.id})")
            logger.info(f"Posted official rules embed in #{target_channel.name} (Message ID: {msg.id})")
        except Exception as e:
            logger.error(f"Failed to post rules embed: {e}")
            await ctx.send(f"Error posting rules embed: `{e}`")

    @commands.command(name="testjoin")
    async def test_join_command(self, ctx: commands.Context, target_member: Optional[discord.Member] = None):
        """Admin testing command: Simulates a member join event for onboarding testing."""
        if not Config.is_guild_allowed(ctx.guild.id):
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        has_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator
        if not has_admin:
            await ctx.send("Only Administrators can run test join simulations.")
            return

        target = target_member or ctx.author
        await ctx.send(f"Simulating member join onboarding flow for **{target.display_name}**...")
        await self.on_member_join(target)
        await ctx.send(f"Join simulation completed for {target.mention}! Check user roles for UNVERIFIED and Direct Messages for welcome text.")

    @commands.command(name="welcomemembers")
    async def welcome_members_command(self, ctx: commands.Context, members: commands.Greedy[discord.Member]):
        """Admin command: Posts structured welcome guide for one or multiple newly joined members in General channel."""
        if not Config.is_guild_allowed(ctx.guild.id):
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        has_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator
        if not has_admin:
            await ctx.send("Only Administrators can post welcome announcements.")
            return

        if not members:
            await ctx.send("Please mention one or more members to welcome (e.g. `!welcomemembers @User1 @User2`).")
            return

        mentions_str = " ".join(m.mention for m in members)
        general_channel_id = Config.get_general_channel_id(ctx.guild.id)
        target_channel = self.bot.get_channel(general_channel_id) if general_channel_id > 0 else ctx.channel

        showcase_id = Config.get_showcase_channel_id(ctx.guild.id)
        showcase_channel = self.bot.get_channel(showcase_id) if showcase_id > 0 else None
        showcase_str = showcase_channel.mention if showcase_channel else "#moc-showcase"

        brick_id = Config.get_brickognize_channel_id(ctx.guild.id)
        brick_channel = self.bot.get_channel(brick_id) if brick_id > 0 else None
        brick_str = brick_channel.mention if brick_channel else "#brickognize"

        general_str = target_channel.mention

        announcement_text = (
            f"Welcome to {Config.LUG_NAME} {mentions_str}!\n\n"
            f"Here is a quick overview to help you navigate the {Config.LUG_NAME} Discord:\n\n"
            f"**Finding Upcoming Meetings & Events:**\n"
            f"We use Discord's built-in Calendar for all events. Look at the very top of the channel list (above all text channels) and tap Events (calendar icon) to see upcoming meetings, socials, and public displays. On mobile, swipe right to open the channel drawer to find it at the top.\n\n"
            f"**Channels to Check out:**\n"
            f"• {showcase_str} : Post photos of your custom LEGO creations (MOCs) and set MODs.\n"
            f"• {brick_str} : Upload photos of unidentified LEGO Minifigures, parts or sets for instant identification with the [brickognize](https://brickognize.com/) api.\n"
            f"• {general_str} : Say hello, introduce yourself (your name, location, favorite LEGO themes), and chat with local builders.\n\n"
            f"**Server Commands & Help:**\n"
            f"Type **`/help`** anywhere to view available commands and lookup tools (like `!set`, `!instructions`, and `!alternates`).\n\n"
            f"**Progressive Channel Access & Achievements:**\n"
            f"As you participate in chat, share builds, and get acclimated to the club, additional server channels (such as deal alerts and achievement roles) will unlock automatically for your account.\n\n"
            f"Glad to have you with us!"
        )

        try:
            await target_channel.send(content=announcement_text)
            await ctx.send(f"Successfully posted welcome announcement for {len(members)} member(s) in {target_channel.mention}.")
        except Exception as e:
            await ctx.send(f"Error sending welcome announcement: `{e}`")

    @commands.hybrid_command(
        name="provision_categories",
        description="Provisions 4-tier category permission overwrites across server categories on demand."
    )
    async def provision_categories_command(self, ctx: commands.Context):
        """Manually triggers category permission provisioning across the server."""
        if not ctx.guild or not Config.is_guild_allowed(ctx.guild.id):
            if ctx.interaction:
                await ctx.interaction.response.send_message("Bot is restricted in this environment.", ephemeral=True)
            else:
                await ctx.send("Bot is restricted in this environment.")
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        is_owner = (ctx.author.id == Config.OWNER_DISCORD_ID or ctx.author.id == ctx.guild.owner_id)
        is_admin = is_owner or any(r.id == admin_role_id for r in getattr(ctx.author, "roles", [])) or getattr(ctx.author.guild_permissions, "administrator", False)

        if not is_admin:
            if ctx.interaction:
                await ctx.interaction.response.send_message("You must be a server administrator to run this command.", ephemeral=True)
            else:
                await ctx.send("You must be a server administrator to run this command.")
            return

        if ctx.interaction:
            await ctx.interaction.response.defer(ephemeral=True)

        try:
            await provision_category_permissions(ctx.guild)
            msg = f"Successfully provisioned category permission overwrites for **{ctx.guild.name}**."
            logger.info(f"[{ctx.guild.name}] Admin {ctx.author.display_name} executed /provision_categories.")
            if ctx.interaction:
                await ctx.interaction.followup.send(msg, ephemeral=True)
            else:
                await ctx.send(msg)
        except Exception as e:
            logger.error(f"Failed to provision category permissions in guild {ctx.guild.name}: {e}")
            err_msg = f"Error provisioning category permissions: `{e}`"
            if ctx.interaction:
                await ctx.interaction.followup.send(err_msg, ephemeral=True)
            else:
                await ctx.send(err_msg)



async def provision_category_permissions(guild: discord.Guild):
    """
    Applies 4-tier category permission overwrites across the server when PROGRESSIVE_UNLOCKING is enabled.
    """
    if not guild or not Config.is_guild_allowed(guild.id) or not Config.is_feature_enabled("PROGRESSIVE_UNLOCKING", guild.id):
        return

    unverified_role_id = Config.get_unverified_role_id(guild.id)
    member_role_id = Config.get_member_role_id(guild.id)
    associate_role_id = Config.get_associate_role_id(guild.id)
    tier3_role_id = Config.get_tier3_role_id(guild.id)
    elevated_role_id = Config.get_elevated_role_id(guild.id)

    unverified_role = await get_or_fetch_role(guild, unverified_role_id, "unverified", "UNVERIFIED", discord.Color.light_gray())
    tier1_role = await get_or_fetch_role(guild, member_role_id, "member", "New Discord Member" if guild.id == Config.PROD_GUILD_ID else "Member", discord.Color.blue())
    tier2_role = await get_or_fetch_role(guild, associate_role_id, "associate", "Discord Associate" if guild.id == Config.PROD_GUILD_ID else "Associate LUG Member", discord.Color.purple())
    tier3_role = await get_or_fetch_role(guild, tier3_role_id, "lugbulk", "Discord Member" if guild.id == Config.PROD_GUILD_ID else "LUGBulk Member", discord.Color.green())
    tier4_role = await get_or_fetch_role(guild, elevated_role_id, "elevated", "Recognized LUG Member", discord.Color.gold())

    admin_role_id = Config.get_admin_role_id(guild.id)
    contrib_role_id = Config.get_website_contributor_role_id(guild.id)
    admin_role = await get_or_fetch_role(guild, admin_role_id, "admin", "Admin", discord.Color.red())
    contrib_role = await get_or_fetch_role(guild, contrib_role_id, "contributor", "Website Contributor", discord.Color.teal())

    admin_category_id = Config.get_admin_category_id(guild.id)
    website_category_id = Config.get_website_category_id(guild.id)
    archive_category_id = Config.get_archive_category_id(guild.id)
    voice_category_id = Config.get_voice_category_id(guild.id)

    tier_perm = discord.PermissionOverwrite(
        view_channel=True,
        read_message_history=True,
        send_messages=True,
        add_reactions=True,
        attach_files=True,
        embed_links=True,
        connect=True,
        speak=True,
        stream=True,
        use_voice_activation=True
    )

    # Map category names to required visibility tiers
    for category in guild.categories:
        cat_name_lower = category.name.lower()

        # 1. Admin Category Handling
        is_admin_cat = (category.id == admin_category_id or any(k in cat_name_lower for k in ["admin", "staff", "steering", "executive"]))
        if is_admin_cat:
            cat_overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False)
            }
            if admin_role:
                cat_overwrites[admin_role] = tier_perm
            try:
                await category.edit(overwrites=cat_overwrites, reason="Provisioning Admin Category permissions")
                logger.info(f"[{guild.name}] Provisioned Admin category '{category.name}'")
                for ch in category.channels:
                    if not ch.permissions_synced:
                        await ch.edit(sync_permissions=True, reason="Auto-syncing Admin child channel permissions")
            except Exception as e:
                logger.warning(f"[{guild.name}] Could not edit Admin category '{category.name}': {e}")
            continue

        # 2. Website Category Handling
        is_website_cat = (category.id == website_category_id or "website" in cat_name_lower)
        if is_website_cat:
            cat_overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False)
            }
            if contrib_role:
                cat_overwrites[contrib_role] = tier_perm
            if admin_role:
                cat_overwrites[admin_role] = tier_perm
            try:
                await category.edit(overwrites=cat_overwrites, reason="Provisioning Website Category permissions")
                logger.info(f"[{guild.name}] Provisioned Website category '{category.name}' for Website Contributor & Admin roles")
                for ch in category.channels:
                    if not ch.permissions_synced:
                        await ch.edit(sync_permissions=True, reason="Auto-syncing Website child channel permissions")
            except Exception as e:
                logger.warning(f"[{guild.name}] Could not edit Website category '{category.name}': {e}")
            continue

        # 3. Archive Category Handling
        is_archive_cat = (category.id == archive_category_id or "archive" in cat_name_lower)
        if is_archive_cat:
            cat_overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False)
            }
            if admin_role:
                cat_overwrites[admin_role] = tier_perm
            try:
                await category.edit(overwrites=cat_overwrites, reason="Provisioning Archive Category permissions")
                logger.info(f"[{guild.name}] Provisioned Archive category '{category.name}' for Admin role")
                for ch in category.channels:
                    if not ch.permissions_synced:
                        await ch.edit(sync_permissions=True, reason="Auto-syncing Archive child channel permissions")
            except Exception as e:
                logger.warning(f"[{guild.name}] Could not edit Archive category '{category.name}': {e}")
            continue

        # Category Tier Evaluation
        # Tier 1 Categories: 'all access', 'information', 'lug stuff'
        # Tier 2 Categories: 'information & lan updates', 'lug bulk channels', 'rva brick day'
        # Tier 3 Categories: 'other event planning', 'voice channels', 'voice', 'marketplace', 'collabs', 'rva brick day planning', 'other events'
        # Tier 4 Categories: 'member channels', 'possible events', 'collaboration', 'special teams'

        is_tier1 = any(k in cat_name_lower for k in ["all access", "lug stuff"]) and "lan updates" not in cat_name_lower
        is_tier2 = any(k in cat_name_lower for k in ["lan updates", "lug bulk channels", "brick day"]) and "planning" not in cat_name_lower
        is_tier3 = (voice_category_id > 0 and category.id == voice_category_id) or any(k in cat_name_lower for k in ["other event planning", "voice channels", "voice", "marketplace", "collabs", "other events"])
        is_tier4 = any(k in cat_name_lower for k in ["member channels", "possible events", "collaboration", "special teams"])

        overwrites = {}
        overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)

        tier_perm = discord.PermissionOverwrite(
            view_channel=True,
            read_message_history=True,
            send_messages=True,
            add_reactions=True,
            attach_files=True,
            embed_links=True,
            use_application_commands=True,
            connect=True,
            speak=True,
            stream=True,
            use_voice_activation=True
        )

        # Only add explicit ALLOW for qualifying tiers.
        # Leave non-qualifying roles omitted (None) so DENY flags never block higher roles.
        if is_tier1:
            if tier1_role: overwrites[tier1_role] = tier_perm
            if tier2_role: overwrites[tier2_role] = tier_perm
            if tier3_role: overwrites[tier3_role] = tier_perm
            if tier4_role: overwrites[tier4_role] = tier_perm
        elif is_tier2:
            if tier2_role: overwrites[tier2_role] = tier_perm
            if tier3_role: overwrites[tier3_role] = tier_perm
            if tier4_role: overwrites[tier4_role] = tier_perm
        elif is_tier3:
            if tier3_role: overwrites[tier3_role] = tier_perm
            if tier4_role: overwrites[tier4_role] = tier_perm
        elif is_tier4:
            if tier4_role: overwrites[tier4_role] = tier_perm
        else:
            # Unclassified categories do NOT get auto-granted to tier4_role!
            continue


        try:
            await category.edit(overwrites=overwrites, reason="Provisioning progressive channel unlocking overwrites")
            logger.info(f"[{guild.name}] Updated 4-tier category perms for '{category.name}'")
        except Exception as e:
            logger.warning(f"[{guild.name}] Could not update perms for category '{category.name}': {e}")

        # Auto-sync existing child channels so they inherit category perms cleanly
        for ch in category.channels:
            if not ch.permissions_synced:
                try:
                    await ch.edit(sync_permissions=True, reason="Auto-syncing child channel permissions with parent category")
                    logger.info(f"[{guild.name}] Auto-synced permissions for #{ch.name} under category '{category.name}'")
                except Exception as e:
                    logger.warning(f"[{guild.name}] Could not auto-sync permissions for #{ch.name}: {e}")


async def ensure_onboarding_provisioned(guild: discord.Guild):
    """
    Proactively checks and auto-provisions onboarding infrastructure on server startup:
    1. UNVERIFIED and Discord Member roles.
    2. Sign-up text channel (creates 'sign-up' with visibility permission overwrites if missing).
    3. Posts official rules embed with '👍' reaction if rules message is not tracked in SQLite.
    """
    if not guild or not Config.is_guild_allowed(guild.id):
        return

    if not Config.is_feature_enabled("MEE6_REPLACEMENT", guild.id):
        return

    # 1. Ensure UNVERIFIED and Discord Member roles exist (lookup by configured ID first)
    unverified_role_id = Config.get_unverified_role_id(guild.id)
    member_role_id = Config.get_member_role_id(guild.id)

    unverified_role = await get_or_fetch_role(guild, unverified_role_id, "unverified", "UNVERIFIED", discord.Color.light_gray())
    member_role = await get_or_fetch_role(guild, member_role_id, "member", "New Discord Member" if guild.id == Config.PROD_GUILD_ID else "Member", discord.Color.blue())

    # Build permission overwrites for sign-up channel
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=True,
            read_message_history=True,
            send_messages=False,
            add_reactions=False
        )
    }
    if unverified_role:
        overwrites[unverified_role] = discord.PermissionOverwrite(
            view_channel=True,
            read_message_history=True,
            send_messages=False,
            add_reactions=True
        )

    # 2. Check or create sign-up channel
    signup_channel_id = Config.get_signup_channel_id(guild.id)
    signup_channel = guild.get_channel(signup_channel_id) if signup_channel_id > 0 else None

    if not signup_channel:
        signup_channel = discord.utils.get(guild.text_channels, name="sign-up") or discord.utils.get(guild.text_channels, name="signup")

    if not signup_channel:
        try:
            signup_channel = await guild.create_text_channel(
                name="sign-up",
                topic=f"{Config.LUG_NAME} Lobby & Rules Acknowledgment Channel",
                overwrites=overwrites,
                reason="Auto-provisioning onboarding sign-up channel"
            )
            logger.info(f"Auto-created sign-up channel '#sign-up' (ID: {signup_channel.id}) in guild {guild.name}")
        except Exception as e:
            logger.error(f"Failed to auto-create sign-up channel in guild {guild.name}: {e}")
            return

    # 3. Check or post rules message embed (rely on SQLite tracking)
    tracked_msg_id = database.get_rules_message_id(guild.id)

    if not tracked_msg_id:
        rules_title = f"Welcome to the {Config.LUG_NAME} Discord Lobby / Waiting Room"
        rules_description = (
            "Please read all of the posted message below, and be sure to react to this message by clicking the thumbs up reaction below to acknowledge our rules and gain access to the rest of our discord server.\n\n"
            "**Initial Membership Requirements:**\n"
            "- The Member is at least 18 years old\n"
            + (f"- Please share your contact information using our mailing list form: {Config.LUG_CONTACT_URL}\n\n" if Config.LUG_CONTACT_URL else "\n")
            + "**Server Rules:**\n"
            "1. Treat everyone with respect.\n"
            "2. No self-promotion or spam. This includes DMing fellow members.\n"
            "3. No NSFW or obscene content.\n"
            "4. If you see something against the rules or something that makes you feel unsafe, let an admin know. We want this server to be a welcoming space!\n\n"
            + (f"**Official Resources:**\n• [Official By-Laws]({Config.LUG_BYLAWS_URL})\n" if Config.LUG_BYLAWS_URL else "")
            + (f"• [New Member Welcome Packet]({Config.LUG_WELCOME_PACKET_URL})\n\n" if Config.LUG_WELCOME_PACKET_URL else "\n")
            + "React to this message by clicking the thumbs up reaction below to acknowledge our rules, obtain account approval, and access the rest of our server."
        )

        embed = discord.Embed(
            title=rules_title,
            description=rules_description,
            color=discord.Color.red(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {guild.name} | {Config.LUG_NAME} Rules & Onboarding")

        try:
            msg = await signup_channel.send(embed=embed)
            await msg.add_reaction("👍")
            database.save_rules_message_id(guild.id, msg.id)
            logger.info(f"Auto-posted official rules embed in #{signup_channel.name} (Message ID: {msg.id})")
        except Exception as e:
            logger.error(f"Failed to auto-post rules embed in #{signup_channel.name}: {e}")

async def setup(bot: commands.Bot):
    await bot.add_cog(OnboardingCog(bot))

