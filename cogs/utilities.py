import discord
import logging
from datetime import datetime
from discord.ext import commands
from typing import Optional, Dict

from config import Config
import database
from utils.role_manager import get_or_create_managed_role


logger = logging.getLogger("RVIS_UtilitiesCog")

class HelpDismissView(discord.ui.View):
    """Interactive view containing a Dismiss button to remove the help message."""
    def __init__(self, author_id: int):
        super().__init__(timeout=120)
        self.author_id = author_id

    @discord.ui.button(label="Dismiss", style=discord.ButtonStyle.secondary)
    async def dismiss(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Only the user who requested help can dismiss this message.", ephemeral=True)
            return
        await interaction.message.delete()

class UtilitiesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_command(name="help", description="Displays available bot commands based on your permission level.")
    async def help_command(self, ctx: commands.Context):
        """Displays available bot commands based on the caller's permission level."""
        if not Config.is_guild_allowed(ctx.guild.id):
            if ctx.interaction:
                await ctx.interaction.response.send_message("Bot is in Testing Mode and restricted to the test server.", ephemeral=True)
            else:
                await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        # Permission checks
        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        contrib_role_id = Config.get_website_contributor_role_id(ctx.guild.id)
        user_role_ids = [r.id for r in ctx.author.roles]

        is_owner = Config.is_owner(ctx.author, ctx.guild)
        is_admin = (admin_role_id in user_role_ids) or ctx.author.guild_permissions.administrator
        is_contrib = (contrib_role_id > 0 and contrib_role_id in user_role_ids)

        embed = discord.Embed(
            title=f"{Config.LUG_NAME} Bot Help & Commands",
            description="Here are the available commands you have access to:",
            color=discord.Color.blue(),
            timestamp=datetime.now()
        )

        # 1. General Commands for all members
        if is_admin:
            general_commands = (
                "• **`/createevent`**:\n"
                "  - Opens modal form to draft a new LUG event for admin review.\n\n"
                "• **`/stats`** `[@member]`:\n"
                "  - Displays engagement metrics (inspect yourself or any member).\n\n"
                "• **`/help`**:\n"
                "  - Displays this command assistance menu."
            )
        else:
            general_commands = (
                "• **`/createevent`**:\n"
                "  - Opens modal form to draft a new LUG event for admin review.\n\n"
                "• **`/stats`**:\n"
                "  - Displays your personal engagement metrics.\n\n"
                "• **`/help`**:\n"
                "  - Displays this command assistance menu."
            )
        embed.add_field(name="Member Commands", value=general_commands, inline=False)

        # 2. LEGO Catalog Lookup Commands
        lego_commands = (
            "• **`!set <set_num>`**:\n"
            "  - Displays details, piece count, release year, and image for a LEGO set (e.g. `!set 41075-1`).\n\n"
            "• **`!instructions <set_num>`**:\n"
            "  - Displays official building instructions and high-res alternate photos for a set (e.g. `!instructions 75192`).\n\n"
            "• **`!alternates <set_num>`**:\n"
            "  - Displays alternate MOC builds that can be designed using parts from a set (e.g. `!alternates 41075-1`).\n\n"
            "• **`!setfigs <set_num>`**:\n"
            "  - Displays all minifigures included in a specific LEGO set (e.g. `!setfigs 41075-1`)."
        )
        embed.add_field(name="LEGO Catalog Lookup Commands", value=lego_commands, inline=False)

        # 3. Social & Content Commands (Shown if Admin or Website Contributor role holder)
        if is_admin or is_contrib:
            social_commands = (
                "• **`!newpost [caption]`**:\n"
                "  - Drafts a new custom social post with category select dropdown, platform toggles, and peer review (in #queue)."
            )
            if is_admin:
                social_commands += (
                    "\n\n• **`!website`**:\n"
                    "  - Compiles and publishes all pending website digest items into a blog post on the configured WordPress site."
                )
                if Config.is_feature_enabled("NEWSLETTER_AUTOMATION", ctx.guild.id):
                    social_commands += (
                        "\n\n• **`/newsletter`**:\n"
                        "  - Drafts monthly newsletter, summarizes preview text, and dispatches to Sender.net and/or WordPress (run in #queue)."
                    )

            embed.add_field(name="Social & Content Commands", value=social_commands, inline=False)

        # 4. Admin-Only Utilities (Shown if Administrator)
        if is_admin:
            admin_commands = (
                "• **`!syncevents`**:\n"
                "  - Admin command: Synchronizes Google Calendar events into Discord Scheduled Events.\n\n"
                "• **`!engagement`**:\n"
                "  - Exports a complete server engagement metrics CSV report file.\n\n"
                "• **`!checkinactivereactions`**:\n"
                "  - Admin command: Scans 7-day reaction history and removes the Inactive Members role for active reactors."
            )
            embed.add_field(name="Administrator Utilities", value=admin_commands, inline=False)

        # 5. Server Owner-Only Utilities (Shown ONLY if Server Owner)
        if is_owner:
            owner_commands = (
                "• **`!exportchannels`**:\n"
                "  - Server owner command: Exports full channel & category directory files.\n\n"
                "• **`!getuserdates`**:\n"
                "  - Server owner repair utility: Scans channel history to update true First Seen & Last Seen timestamps.\n\n"
                "• **`!databaserepair`**:\n"
                "  - Server owner command: Performs full historical backfill scan.\n\n"
                "• **`!checkanniversaries`**:\n"
                "  - Server owner command: Manually triggers an immediate anniversary evaluation sweep.\n\n"
                "• **`!inactivitysweep`**:\n"
                "  - Server owner command: Manually triggers an immediate inactivity sweep.\n\n"
                "• **`!kickinactiveusers`**:\n"
                "  - Server owner command: Kicks all members assigned the inactive member role (with rate-limiting delay).\n\n"
                "• **`/batchroleassign`** `<role_id>` `<user_ids>`:\n"
                "  - Server owner utility: Strips all current roles and assigns the target role for a batch list of User IDs."
            )
            if Config.is_testing() or (ctx.guild and ctx.guild.id == Config.TEST_GUILD_ID):
                owner_commands += (
                    "\n\n• **`/resetstats`** `[@member]`:\n"
                    "  - Server owner testing utility: Purges achievement & engagement records for a test server member."
                )
            embed.add_field(name="Server Owner Utilities", value=owner_commands, inline=False)


        deal_curator_role_id = Config.get_deal_curator_role_id(ctx.guild.id)
        is_cdo = is_admin or (deal_curator_role_id > 0 and deal_curator_role_id in user_role_ids)

        deal_channel_id = Config.get_deal_alerts_channel_id(ctx.guild.id)
        deal_channel = ctx.guild.get_channel(deal_channel_id) if (ctx.guild and deal_channel_id > 0) else None

        has_deal_view_perm = False
        if deal_channel and isinstance(ctx.author, discord.Member):
            perms = deal_channel.permissions_for(ctx.author)
            has_deal_view_perm = perms.view_channel or perms.read_messages

        has_deal_access = is_admin or is_cdo or has_deal_view_perm


        # 6. Special Channel Automation Highlights (Tailored to role permissions)
        special_features = (
            "• **`#brickognize`**:\n"
            "  - Upload any LEGO part/set photo to automatically search and identify it via image recognition.\n\n"
            "• **`#showcase`**:\n"
            "  - Post MOC photos to earn points towards *Master Builder* & *Community Favorite* achievement roles."
        )
        if is_cdo:
            special_features += (
                "\n\n• **`#deal-alerts`**:\n"
                "  - React with inbox or outbox tray to any deal post to stage it in #queue as a draft for social media review for social media publishing."
            )
        elif has_deal_access:
            special_features += (
                "\n\n• **`#deal-alerts`**:\n"
                "  - Share LEGO sales and clearance deals with the community."
            )

        embed.add_field(name="Automated Channel Features", value=special_features, inline=False)


        avatar_url = ctx.author.display_avatar.url if ctx.author.display_avatar else None
        embed.set_footer(text=f"Server: {ctx.guild.name} | Mode: {Config.ENVIRONMENT.upper()}", icon_url=avatar_url)

        if ctx.interaction:
            await ctx.interaction.response.send_message(embed=embed, ephemeral=True)
        else:
            view = HelpDismissView(ctx.author.id)
            await ctx.send(embed=embed, view=view)

    @commands.command(name="getuserdates")
    async def get_user_dates(self, ctx: commands.Context):
        """Server owner repair utility: Scans channel history to update true First Seen & Last Seen timestamps for all database users."""
        logger.debug(f"!getuserdates command invoked by {ctx.author} (Guild ID: {ctx.guild.id})")

        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        is_owner = Config.is_owner(ctx.author, ctx.guild)
        if not is_owner:
            await ctx.send("You do not have permission to run this command. Server Owner access required.")
            return


        status_msg = await ctx.send(f"Starting timestamp repair for members in **{ctx.guild.name}**... (Scanning text channels and threads)")

        # Fetch all user IDs currently in database for this guild
        with database.get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT user_id FROM user_stats WHERE guild_id = ?", (ctx.guild.id,))
            target_user_ids = {row["user_id"] for row in cursor.fetchall()}

        if not target_user_ids:
            await status_msg.edit(content="No recorded members found in database to repair.")
            return

        user_min_dates: Dict[int, datetime] = {}
        user_max_dates: Dict[int, datetime] = {}

        scannable_channels = list(ctx.guild.text_channels)
        if hasattr(ctx.guild, "forum_channels"):
            scannable_channels.extend(ctx.guild.forum_channels)

        processed_msgs = 0
        last_edit_count = 0

        # 1. Scan Main Text Channels
        for channel in ctx.guild.text_channels:
            try:
                async for message in channel.history(limit=None, oldest_first=False):
                    if message.author.bot or message.author.id not in target_user_ids:
                        continue

                    msg_dt = message.created_at
                    u_id = message.author.id

                    if u_id not in user_min_dates or msg_dt < user_min_dates[u_id]:
                        user_min_dates[u_id] = msg_dt
                    if u_id not in user_max_dates or msg_dt > user_max_dates[u_id]:
                        user_max_dates[u_id] = msg_dt

                    processed_msgs += 1
                    if processed_msgs - last_edit_count >= 2000:
                        last_edit_count = processed_msgs
                        try:
                            await status_msg.edit(content=f"Scanning timestamps in **{ctx.guild.name}**... Audited **{processed_msgs:,}** messages so far...")
                        except Exception:
                            pass
            except Exception as e:
                logger.error(f"Error scanning #{channel.name} during date repair: {e}")

        # 2. Scan Active & Archived Threads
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
                    async for message in thread.history(limit=None, oldest_first=False):
                        if message.author.bot or message.author.id not in target_user_ids:
                            continue

                        msg_dt = message.created_at
                        u_id = message.author.id

                        if u_id not in user_min_dates or msg_dt < user_min_dates[u_id]:
                            user_min_dates[u_id] = msg_dt
                        if u_id not in user_max_dates or msg_dt > user_max_dates[u_id]:
                            user_max_dates[u_id] = msg_dt

                        processed_msgs += 1
                        if processed_msgs - last_edit_count >= 2000:
                            last_edit_count = processed_msgs
                            try:
                                await status_msg.edit(content=f"Scanning thread timestamps in **{ctx.guild.name}**... Audited **{processed_msgs:,}** messages so far...")
                            except Exception:
                                pass
                except Exception as e:
                    logger.error(f"Error scanning thread '{thread.name}' in #{channel.name}: {e}")

        # 3. Update SQLite database with repaired dates
        updated_members = 0
        with database.get_db() as conn:
            cursor = conn.cursor()
            for u_id in target_user_ids:
                if u_id in user_min_dates and u_id in user_max_dates:
                    min_str = user_min_dates[u_id].strftime("%Y-%m-%d %H:%M:%S")
                    max_str = user_max_dates[u_id].strftime("%Y-%m-%d %H:%M:%S")
                    cursor.execute("""
                        UPDATE user_stats
                        SET first_seen = ?, last_seen = ?
                        WHERE guild_id = ? AND user_id = ?
                    """, (min_str, max_str, ctx.guild.id, u_id))
                    updated_members += 1

        await status_msg.edit(content=f"Timestamp repair complete! Successfully updated First Seen & Last Seen dates for **{updated_members:,}** members in **{ctx.guild.name}**.")

    @commands.command(name="exportchannels", aliases=["servermap", "channeldirectory"])
    async def export_channels_command(self, ctx: commands.Context):
        """Server owner command: Exports full channel & category directory files to Markdown and JSON formats."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        is_owner = Config.is_owner(ctx.author, ctx.guild)
        if not is_owner:
            await ctx.send("You do not have permission to run this command. Server Owner access required.")
            return

        status_msg = await ctx.send(f"Building channel and category directory for **{ctx.guild.name}**...")

        import io
        import json

        guild = ctx.guild
        md_lines = [
            f"# {guild.name} - Channel Directory Map",
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Guild ID: `{guild.id}`",
            "",
            "---",
            ""
        ]

        json_data = {
            "guild_name": guild.name,
            "guild_id": guild.id,
            "exported_at": datetime.now().isoformat(),
            "categories": [],
            "roles": []
        }

        # Roles list
        md_lines.append("## Server Roles")
        for role in sorted(guild.roles, key=lambda r: r.position, reverse=True):
            if role.is_default():
                continue
            md_lines.append(f"- **{role.name}** (ID: `{role.id}`) | Members: {len(role.members)} | Mentionable: {role.mentionable}")
            json_data["roles"].append({
                "id": role.id,
                "name": role.name,
                "position": role.position,
                "member_count": len(role.members),
                "color": str(role.color)
            })

        md_lines.append("")
        md_lines.append("---")
        md_lines.append("")
        md_lines.append("## Channel Structure")

        # Process categories & channels
        def parse_overwrites(overwrites_dict):
            md_list = []
            json_list = []
            for target, overwrite in overwrites_dict.items():
                target_name = getattr(target, "name", str(target))
                target_type = "Role" if isinstance(target, discord.Role) else "Member"
                allows = []
                denies = []
                for perm, val in overwrite:
                    if val is True:
                        allows.append(perm)
                    elif val is False:
                        denies.append(perm)

                allow_str = f"ALLOW: [{', '.join(allows)}]" if allows else ""
                deny_str = f"DENY: [{', '.join(denies)}]" if denies else ""
                summary_str = " | ".join(filter(None, [allow_str, deny_str])) or "NO EXPLICIT OVERRIDES"

                md_list.append(f"  - **{target_name}** (`{target_type}`): {summary_str}")
                json_list.append({
                    "target_id": getattr(target, "id", None),
                    "target_name": target_name,
                    "target_type": target_type,
                    "allows": allows,
                    "denies": denies
                })
            return md_list, json_list

        for category, channels in guild.by_category():
            cat_name = category.name if category else "Uncategorized"
            cat_id = category.id if category else None
            md_lines.append(f"### Category: {cat_name} " + (f"(ID: `{cat_id}`)" if cat_id else ""))

            cat_json = {
                "category_name": cat_name,
                "category_id": cat_id,
                "category_overwrites": [],
                "channels": []
            }

            if category and category.overwrites:
                md_lines.append("**Category Overwrites:**")
                cat_md, cat_json_ow = parse_overwrites(category.overwrites)
                md_lines.extend(cat_md)
                cat_json["category_overwrites"] = cat_json_ow

            for ch in channels:
                ch_type = str(ch.type).upper()
                ch_topic = getattr(ch, "topic", "") or ""
                topic_str = f" - *{ch_topic}*" if ch_topic else ""
                is_synced = getattr(ch, "permissions_synced", False)
                sync_str = " (Synced with Category)" if is_synced else " (Custom Overwrites / Not Synced)"
                md_lines.append(f"- `[{ch_type}]` **#{ch.name}** (ID: `{ch.id}`){sync_str}{topic_str}")

                ch_md_ow, ch_json_ow = parse_overwrites(ch.overwrites) if ch.overwrites else ([], [])
                if ch_md_ow and not is_synced:
                    md_lines.append("  *Channel Overwrites:*")
                    for ow_line in ch_md_ow:
                        md_lines.append(f"  {ow_line}")

                cat_json["channels"].append({
                    "id": ch.id,
                    "name": ch.name,
                    "type": ch_type,
                    "topic": ch_topic,
                    "position": ch.position,
                    "permissions_synced": is_synced,
                    "channel_overwrites": ch_json_ow
                })

            md_lines.append("")
            json_data["categories"].append(cat_json)


        md_content = "\n".join(md_lines)
        json_content = json.dumps(json_data, indent=2)

        # Save Markdown file to workspace root locally
        try:
            with open("server_directory.md", "w", encoding="utf-8") as f:
                f.write(md_content)
        except Exception as e:
            logger.warning(f"Could not save local server_directory.md: {e}")

        # Attach files to Discord message
        clean_name = guild.name.lower().replace(" ", "_")
        md_file = discord.File(io.BytesIO(md_content.encode("utf-8")), filename=f"{clean_name}_directory.md")
        json_file = discord.File(io.BytesIO(json_content.encode("utf-8")), filename=f"{clean_name}_directory.json")

        await status_msg.edit(content=f"Channel and category directory export complete for **{ctx.guild.name}**!")
        await ctx.send(files=[md_file, json_file])

    @commands.command(name="usermod")
    async def usermod_command(self, ctx: commands.Context, *, user_type: Optional[str] = None):
        """
        Test Utility: Reconfigures the calling user's role assignment to a specific user type.
        Only available in the configured testing server.
        """
        if not (Config.is_testing() or ctx.guild.id == Config.TEST_GUILD_ID):
            await ctx.send("The `!usermod` command is only available in the testing server.")
            return

        if not isinstance(ctx.author, discord.Member):
            await ctx.send("This command can only be executed by server members.")
            return

        if not user_type:
            usage_msg = (
                "**Usage:** `!usermod <usertype>`\n\n"
                "**Valid User Types:**\n"
                "• `UNVERIFIED` - Assigns UNVERIFIED role\n"
                "• `TIER 1` (or `member`) - Assigns Tier 1 Member role\n"
                "• `TIER 2` (or `associate`) - Assigns Tier 2 Associate role\n"
                "• `TIER 3` (or `lugbulk`) - Assigns Tier 3 LUGBulk Member role\n"
                "• `TIER 4` (or `elevated`) - Assigns Tier 4 Recognized LUG Member role\n"
                "• `Admin` (or `admin`) - Assigns Admin role\n"
                "• `Website Contributor` (or `website`) - Assigns Website Contributor role"
            )
            await ctx.send(usage_msg)
            return

        ut_clean = user_type.strip().lower().replace(" ", "").replace("_", "").replace("-", "")

        from cogs.onboarding import get_or_fetch_role

        unverified_role = await get_or_fetch_role(ctx.guild, Config.get_unverified_role_id(ctx.guild.id), "unverified", "UNVERIFIED", discord.Color.light_gray())
        tier1_role = await get_or_fetch_role(ctx.guild, Config.get_member_role_id(ctx.guild.id), "member", "New Discord Member" if ctx.guild.id == Config.PROD_GUILD_ID else "Member", discord.Color.blue())
        tier2_role = await get_or_fetch_role(ctx.guild, Config.get_associate_role_id(ctx.guild.id), "associate", "Discord Associate" if ctx.guild.id == Config.PROD_GUILD_ID else "Associate LUG Member", discord.Color.purple())
        tier3_role = await get_or_fetch_role(ctx.guild, Config.get_tier3_role_id(ctx.guild.id), "lugbulk", "Discord Member" if ctx.guild.id == Config.PROD_GUILD_ID else "LUGBulk Member", discord.Color.green())
        tier4_role = await get_or_fetch_role(ctx.guild, Config.get_elevated_role_id(ctx.guild.id), "elevated", "Recognized LUG Member", discord.Color.gold())
        admin_role = await get_or_fetch_role(ctx.guild, Config.get_admin_role_id(ctx.guild.id), "admin", "Admin", discord.Color.red())
        contrib_role = await get_or_fetch_role(ctx.guild, Config.get_website_contributor_role_id(ctx.guild.id), "contributor", "Website Contributor", discord.Color.teal())

        all_managed_roles = [r for r in [unverified_role, tier1_role, tier2_role, tier3_role, tier4_role, admin_role, contrib_role] if r]

        target_role = None
        user_type_display = ""

        if ut_clean in ["unverified"]:
            target_role = unverified_role
            user_type_display = "UNVERIFIED"
        elif ut_clean in ["tier1", "t1", "member", "newdiscordmember"]:
            target_role = tier1_role
            user_type_display = "TIER 1 (Member)"
        elif ut_clean in ["tier2", "t2", "associate", "associatelugmember", "discordassociate"]:
            target_role = tier2_role
            user_type_display = "TIER 2 (Associate LUG Member)"
        elif ut_clean in ["tier3", "t3", "lugbulk", "lugbulkmember", "discordmember"]:
            target_role = tier3_role
            user_type_display = "TIER 3 (LUGBulk Member)"
        elif ut_clean in ["tier4", "t4", "elevated", "recognized", "recognizedlugmember"]:
            target_role = tier4_role
            user_type_display = "TIER 4 (Recognized LUG Member)"
        elif ut_clean in ["admin", "administrator"]:
            target_role = admin_role
            user_type_display = "Admin"
        elif ut_clean in ["websitecontributor", "website", "contributor"]:
            target_role = contrib_role
            user_type_display = "Website Contributor"
        else:
            await ctx.send(f"Unknown user type `{user_type}`. Valid types: `UNVERIFIED`, `TIER 1`, `TIER 2`, `TIER 3`, `TIER 4`, `Admin`, `Website Contributor`.")
            return

        if not target_role:
            await ctx.send(f"Role configuration for `{user_type_display}` is not set up on this server.")
            return

        tier_roles = [r for r in [unverified_role, tier1_role, tier2_role, tier3_role, tier4_role] if r]
        special_roles = [r for r in [admin_role, contrib_role] if r]

        if target_role.id in [r.id for r in special_roles]:
            roles_to_remove = []
        else:
            roles_to_remove = [r for r in tier_roles if r in ctx.author.roles and r.id != target_role.id]

        if roles_to_remove:
            try:
                await ctx.author.remove_roles(*roles_to_remove, reason=f"!usermod test role switch to {user_type_display}")
            except Exception as e:
                logger.warning(f"Could not remove roles {roles_to_remove}: {e}")

        if target_role not in ctx.author.roles:
            try:
                await ctx.author.add_roles(target_role, reason=f"!usermod test role switch to {user_type_display}")
            except Exception as e:
                await ctx.send(f"Failed to assign role **@{target_role.name}**: {e}")
                return

        embed = discord.Embed(
            title="Test User Mode Reconfigured",
            description=f"Successfully updated **{ctx.author.display_name}** to **{user_type_display}**.",
            color=target_role.color or discord.Color.blue(),
            timestamp=datetime.now()
        )
        embed.add_field(name="Assigned Role", value=f"`@{target_role.name}`", inline=True)
        embed.set_footer(text=f"Server: {ctx.guild.name} | Test Utility")

        await ctx.send(embed=embed)

    @commands.command(name="checkinactivereactions", aliases=["checkinactivereacts", "sweepinactivereactions"])
    async def check_inactive_reactions_command(self, ctx: commands.Context):
        """Admin/Owner command: Scans recent channel history (past 7 days) for reactions added by members holding the Inactive Members role, and removes the inactive role for active reactors."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        user_role_ids = [r.id for r in ctx.author.roles]
        is_owner = Config.is_owner(ctx.author, ctx.guild)
        is_admin = (admin_role_id in user_role_ids) or ctx.author.guild_permissions.administrator

        if not (is_admin or is_owner):
            await ctx.send("Only Administrators or Server Owners can execute the inactive reaction sweep.")
            return

        # Resolve Inactive Members role
        inactive_role_id = Config.get_inactive_role_id(ctx.guild.id)
        inactive_role = ctx.guild.get_role(inactive_role_id) if inactive_role_id > 0 else None
        if not inactive_role:
            inactive_role = discord.utils.get(ctx.guild.roles, name="Inactive Members") or discord.utils.get(ctx.guild.roles, name="Members to Purge")

        if not inactive_role:
            await ctx.send("Inactive Members role could not be resolved for this server.")
            return

        inactive_members = [m for m in ctx.guild.members if inactive_role in m.roles]
        if not inactive_members:
            await ctx.send(f"No members currently hold the **@{inactive_role.name}** role.")
            return

        inactive_member_ids = {m.id for m in inactive_members}
        status_msg = await ctx.send(f"Scanning channel history over the past 7 days for reactions from **{len(inactive_members)}** inactive members...")

        from datetime import timezone, timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)

        channels_scanned = 0
        messages_scanned = 0
        recovered_users = set()

        for channel in ctx.guild.channels:
            if isinstance(channel, (discord.TextChannel, discord.ForumChannel, discord.Thread)):
                # Skip channels the bot cannot read history in
                perms = channel.permissions_for(ctx.guild.me)
                if not perms.read_messages or not perms.read_message_history:
                    continue

                channels_scanned += 1
                try:
                    async for msg in channel.history(after=cutoff, limit=500):
                        messages_scanned += 1
                        if not msg.reactions:
                            continue

                        for reaction in msg.reactions:
                            try:
                                async for user in reaction.users():
                                    if user.id in inactive_member_ids and user.id not in {u.id for u in recovered_users}:
                                        member = ctx.guild.get_member(user.id)
                                        if member and inactive_role in member.roles:
                                            try:
                                                await member.remove_roles(inactive_role, reason="Reacted to message in past 7 days (Reaction Sweep)")
                                                database.record_reaction_added(ctx.guild.id, member.id)
                                                recovered_users.add(member)
                                                logger.info(f"[{ctx.guild.name}] Removed '{inactive_role.name}' from {member.display_name} via reaction sweep (reacted in #{channel.name})")
                                            except Exception as e:
                                                logger.error(f"[{ctx.guild.name}] Failed to remove '{inactive_role.name}' from {member.display_name}: {e}")
                            except Exception as e:
                                logger.warning(f"Could not fetch reaction users in #{channel.name}: {e}")
                except Exception as e:
                    logger.warning(f"Could not scan history for channel #{getattr(channel, 'name', 'unknown')}: {e}")

        recovered_names = [m.display_name for m in recovered_users]
        recovered_str = ", ".join(recovered_names) if recovered_names else "None"

        embed = discord.Embed(
            title="Inactive Member Reaction Sweep Completed",
            description=f"Completed 7-day reaction scan across **{channels_scanned}** channels and **{messages_scanned}** recent messages.",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        embed.add_field(name="Target Role", value=f"`@{inactive_role.name}`", inline=True)
        embed.add_field(name="Evaluated Members", value=f"**{len(inactive_members)}**", inline=True)
        embed.add_field(name="Roles Removed", value=f"**{len(recovered_users)}**", inline=True)
        embed.add_field(name="Recovered Members", value=recovered_str[:1024], inline=False)
        embed.set_footer(text=f"Server: {ctx.guild.name} | Admin Utility")

        await status_msg.edit(content=None, embed=embed)

    @commands.command(name="instructions", aliases=["buildinginstructions", "inst"])
    async def instructions_command(self, ctx: commands.Context, set_number: str):
        """Fetches building instructions and high-resolution product photos for a LEGO set."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not Config.is_feature_enabled("BRICKSET_INTEGRATION", ctx.guild.id):
            await ctx.send("Brickset Integration feature is not enabled for this server.")
            return

        from utils.brickset_client import BricksetClient

        status_msg = await ctx.send(f"Searching Brickset for building instructions for set `{set_number}`...")

        set_details = await BricksetClient.get_set_details(set_number)
        if not set_details:
            await status_msg.edit(content=f"No LEGO set details found on Brickset for `{set_number}`.")
            return

        set_id = set_details.get("setID")
        set_name = set_details.get("name", "Unknown Set")
        formatted_num = set_details.get("number", set_number)
        variant = set_details.get("numberVariant", 1)
        full_set_num = f"{formatted_num}-{variant}"
        theme = set_details.get("theme", "")
        year = set_details.get("year", "")
        pieces = set_details.get("pieces")
        main_img = set_details.get("image", {}).get("imageURL")

        instructions = await BricksetClient.get_instructions(full_set_num)
        additional_images = await BricksetClient.get_additional_images(set_id) if set_id else []

        embed = discord.Embed(
            title=f"LEGO Building Instructions: {set_name} (#{full_set_num})",
            color=discord.Color.gold(),
            timestamp=datetime.now()
        )

        display_img = None
        if additional_images and len(additional_images) > 0:
            display_img = additional_images[0].get("imageURL") or additional_images[0].get("thumbnailURL")
        if not display_img:
            display_img = main_img

        if display_img:
            embed.set_image(url=display_img)

        overview_lines = []
        if theme: overview_lines.append(f"• **Theme:** {theme}")
        if year: overview_lines.append(f"• **Release Year:** {year}")
        if pieces: overview_lines.append(f"• **Pieces:** {pieces:,}")
        if overview_lines:
            embed.add_field(name="Set Overview", value="\n".join(overview_lines), inline=False)

        if instructions:
            inst_links = []
            for idx, inst in enumerate(instructions[:5], start=1):
                pdf_url = inst.get("URL", "")
                desc = inst.get("description", f"Instruction Booklet #{idx}")
                if pdf_url:
                    inst_links.append(f"• [{desc}]({pdf_url})")

            embed.add_field(
                name="Official PDF Download Links",
                value="\n".join(inst_links) if inst_links else f"[View Instructions on Brickset](https://brickset.com/sets/{full_set_num})",
                inline=False
            )
        else:
            embed.add_field(
                name="Official PDF Download Links",
                value=f"Direct PDFs not returned. [View Instructions Page on Brickset](https://brickset.com/sets/{full_set_num})",
                inline=False
            )

        if additional_images:
            embed.add_field(
                name="High-Res Alternate Photos",
                value=f"Found **{len(additional_images)}** high-resolution product photos on Brickset.",
                inline=False
            )

        embed.set_footer(text=f"Server: {ctx.guild.name} | Brickset Integration")
        await status_msg.edit(content=None, embed=embed)

    @commands.hybrid_command(name="resetstats", description="Server owner utility: Resets achievement & engagement stats for a test server member.")
    async def resetstats_command(self, ctx: commands.Context, target: discord.Member):
        """Server owner utility: Resets achievement and engagement statistics for a member in testing mode."""
        # 1. Environment Guard: Must be in testing mode or on TEST_GUILD_ID
        is_test_env = Config.is_testing() or (ctx.guild and ctx.guild.id == Config.TEST_GUILD_ID)
        if not is_test_env:
            msg = "The /resetstats utility can only be executed in the testing environment."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        # 2. Server Owner Permission Check
        if not Config.is_owner(ctx.author, ctx.guild):
            msg = "Only the Server Owner can execute /resetstats."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        # 3. Target Admin / Server Owner Protection Check
        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        target_role_ids = [r.id for r in target.roles]
        is_target_admin_or_owner = (
            (admin_role_id > 0 and admin_role_id in target_role_ids)
            or target.guild_permissions.administrator
            or target.id == Config.OWNER_DISCORD_ID
            or (ctx.guild and target.id == ctx.guild.owner_id)
        )

        if is_target_admin_or_owner:
            msg = f"Cannot reset statistics for Admin or Server Owner accounts. Target user {target.mention} is an Admin or Server Owner."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        # 4. Perform SQLite Reset
        database.reset_user_stats(ctx.guild.id, target.id)
        confirm_msg = f"Successfully reset achievement and engagement statistics for {target.mention} ({target.display_name}) in SQLite."
        if ctx.interaction:
            await ctx.interaction.response.send_message(confirm_msg)
        else:
            await ctx.send(confirm_msg)
        logger.info(f"[{ctx.guild.name}] Server Owner {ctx.author.display_name} reset statistics for member {target.display_name}")

    @commands.hybrid_command(name="batchroleassign", description="Server owner utility: Resets roles and assigns a target role for a batch list of user IDs.")
    async def batch_role_assign_command(self, ctx: commands.Context, role_id: str, *, user_ids: str):
        """
        Server owner command: Accepts a list of User IDs (separated by newlines, spaces, or commas) and a target role ID.
        For each user, removes all current server roles and assigns the specified target role ID.
        Strictly restricted to the Server Owner.
        """
        # 1. Server Owner Permission Check
        is_owner = Config.is_owner(ctx.author, ctx.guild)

        if not is_owner:
            msg = "Only the Server Owner can execute /batchroleassign."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        if not ctx.guild:
            await ctx.send("This command can only be executed within a server.")
            return

        # 2. Parse Role ID and resolve target role
        target_role_id = 0
        clean_role_str = role_id.strip("<@&> ")
        if clean_role_str.isdigit():
            target_role_id = int(clean_role_str)

        if target_role_id <= 0:
            msg = "Invalid target Role ID provided."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        target_role = ctx.guild.get_role(target_role_id)
        if not target_role:
            try:
                target_role = await ctx.guild.fetch_role(target_role_id)
            except Exception:
                target_role = None

        if not target_role:
            msg = f"Could not find role with ID `{target_role_id}` in this server."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        # 3. Parse User IDs list
        import re
        parsed_ids = []
        raw_tokens = re.split(r'[\s,]+', user_ids.strip())
        for token in raw_tokens:
            clean_tok = token.strip("<@!> ")
            if clean_tok.isdigit():
                parsed_ids.append(int(clean_tok))

        if not parsed_ids:
            msg = "No valid User IDs found in the provided list."
            if ctx.interaction:
                await ctx.interaction.response.send_message(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            return

        if ctx.interaction:
            await ctx.interaction.response.defer(ephemeral=True)
            status_msg = None
        else:
            status_msg = await ctx.send(f"Processing batch role assignment for {len(parsed_ids)} users...")

        success_count = 0
        not_found_count = 0
        failed_count = 0

        for uid in parsed_ids:
            member = ctx.guild.get_member(uid)
            if not member:
                try:
                    member = await ctx.guild.fetch_member(uid)
                except Exception:
                    member = None

            if not member:
                not_found_count += 1
                logger.warning(f"[{ctx.guild.name}] /batchroleassign: User ID {uid} not found in guild.")
                continue

            try:
                # Remove all removable current server roles (excluding @everyone and managed integration roles)
                roles_to_remove = [r for r in member.roles if not r.is_default() and not r.managed]
                if roles_to_remove:
                    await member.remove_roles(*roles_to_remove, reason="/batchroleassign by server owner")

                # Add target role
                if target_role not in member.roles:
                    await member.add_roles(target_role, reason="/batchroleassign by server owner")

                success_count += 1
                logger.info(f"[{ctx.guild.name}] /batchroleassign: Reset roles and assigned '@{target_role.name}' to {member.display_name} ({uid})")
            except Exception as e:
                failed_count += 1
                logger.error(f"[{ctx.guild.name}] /batchroleassign: Failed for member {member.display_name} ({uid}): {e}")

        summary = (
            f"Batch Role Assignment Completed:\n"
            f"• Target Role: `@{target_role.name}` (`{target_role.id}`)\n"
            f"• Total User IDs Evaluated: **{len(parsed_ids)}**\n"
            f"• Successfully Updated: **{success_count}**\n"
            f"• Members Not Found: **{not_found_count}**\n"
            f"• Failed Updates: **{failed_count}**"
        )

        if ctx.interaction:
            await ctx.interaction.followup.send(summary, ephemeral=True)
        elif status_msg:
            await status_msg.edit(content=summary)

    @commands.hybrid_command(
        name="sync_commands",
        description="Synchronizes the bot's application slash commands to this server."
    )
    async def sync_commands(self, ctx: commands.Context):
        """Synchronizes slash commands for the current guild on demand."""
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
            g_obj = discord.Object(id=ctx.guild.id)
            self.bot.tree.copy_global_to(guild=g_obj)
            synced = await self.bot.tree.sync(guild=g_obj)
            msg = f"Successfully synced **{len(synced)}** slash command(s) to **{ctx.guild.name}**."
            logger.info(f"[{ctx.guild.name}] Admin {ctx.author.display_name} synced {len(synced)} slash commands.")
            if ctx.interaction:
                await ctx.interaction.followup.send(msg, ephemeral=True)
            else:
                await ctx.send(msg)
        except Exception as e:
            logger.error(f"Failed to sync slash commands in guild {ctx.guild.name}: {e}")
            err_msg = f"Failed to sync slash commands: `{e}`"
            if ctx.interaction:
                await ctx.interaction.followup.send(err_msg, ephemeral=True)
            else:
                await ctx.send(err_msg)

async def setup(bot: commands.Bot):
    await bot.add_cog(UtilitiesCog(bot))


