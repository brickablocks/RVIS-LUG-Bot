import discord
import logging
from datetime import datetime
from discord.ext import commands
from typing import Optional, List

from config import Config

logger = logging.getLogger("RVIS_ServerAuditCog")

HIGH_RISK_PERMISSIONS = [
    ("administrator", "Administrator"),
    ("manage_guild", "Manage Server"),
    ("manage_roles", "Manage Roles"),
    ("manage_channels", "Manage Channels"),
    ("manage_webhooks", "Manage Webhooks"),
    ("kick_members", "Kick Members"),
    ("ban_members", "Ban Members"),
]

class ServerAuditCog(commands.Cog):
    """Native Server Security & Audit Logging Cog."""
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def send_audit_embed(self, guild: discord.Guild, embed: discord.Embed):
        """Sends an audit log embed to the configured Audit Thread or Queue Channel."""
        if not guild or not Config.is_guild_allowed(guild.id):
            return

        if not Config.is_feature_enabled("SERVER_AUDITING", guild.id):
            return

        thread_id = Config.get_audit_thread_id(guild.id)
        target_channel = None

        if thread_id > 0:
            target_channel = self.bot.get_channel(thread_id)
            if not target_channel:
                try:
                    target_channel = await self.bot.fetch_channel(thread_id)
                except Exception as e:
                    logger.warning(f"Could not fetch audit thread {thread_id} in {guild.name}: {e}")

        if not target_channel:
            queue_channel_id = Config.get_queue_channel_id(guild.id)
            if queue_channel_id > 0:
                target_channel = self.bot.get_channel(queue_channel_id)

        if not target_channel:
            logger.warning(f"No audit target channel resolved for guild {guild.name}")
            return

        try:
            await target_channel.send(embed=embed)
        except Exception as e:
            logger.error(f"Failed to post audit log embed in #{getattr(target_channel, 'name', 'unknown')}: {e}")

    # --- ROLE EVENTS ---

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        embed = discord.Embed(
            title="Role Created",
            description=f"**Role:** {role.mention} ({role.name})\n**Role ID:** {role.id}",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {role.guild.name} | Role Audit")
        await self.send_audit_embed(role.guild, embed)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        embed = discord.Embed(
            title="Role Deleted",
            description=f"**Role Name:** {role.name}\n**Role ID:** {role.id}",
            color=discord.Color.red(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {role.guild.name} | Role Audit")
        await self.send_audit_embed(role.guild, embed)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role):
        changes = []
        if before.name != after.name:
            changes.append(f"• **Name:** '{before.name}' -> '{after.name}'")
        if before.color != after.color:
            changes.append(f"• **Color:** {before.color} -> {after.color}")

        # Permission Diff Inspection
        perm_diffs = []
        for perm_attr, perm_label in HIGH_RISK_PERMISSIONS:
            before_val = getattr(before.permissions, perm_attr)
            after_val = getattr(after.permissions, perm_attr)
            if not before_val and after_val:
                perm_diffs.append(f"+ **{perm_label}** GRANTED")
            elif before_val and not after_val:
                perm_diffs.append(f"- **{perm_label}** REVOKED")

        if not changes and not perm_diffs:
            return

        embed = discord.Embed(
            title="Role Updated",
            description=f"**Role:** {after.mention} ({after.name})\n**Role ID:** {after.id}",
            color=discord.Color.gold() if perm_diffs else discord.Color.orange(),
            timestamp=datetime.now()
        )
        if changes:
            embed.add_field(name="Properties Changed", value="\n".join(changes), inline=False)
        if perm_diffs:
            embed.add_field(name="High-Risk Permission Diffs", value="\n".join(perm_diffs), inline=False)

        embed.set_footer(text=f"Server: {after.guild.name} | Role Audit")
        await self.send_audit_embed(after.guild, embed)

    # --- MEMBER EVENTS (Roles, Nicknames, Timeouts) ---

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild = after.guild
        if not Config.is_guild_allowed(guild.id):
            return

        # 1. Nickname Changes
        if before.nick != after.nick:
            old_nick = before.nick or before.name
            new_nick = after.nick or after.name
            embed = discord.Embed(
                title="Member Nickname Changed",
                description=f"**Member:** {after.mention} ({after.display_name})\n**Old Nickname:** {old_nick}\n**New Nickname:** {new_nick}",
                color=discord.Color.light_grey(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {guild.name} | Member Audit")
            await self.send_audit_embed(guild, embed)

        # 2. Role Additions / Removals
        added_roles = [r for r in after.roles if r not in before.roles]
        removed_roles = [r for r in before.roles if r not in after.roles]

        if added_roles or removed_roles:
            role_changes = []
            is_escalation = False

            for r in added_roles:
                role_changes.append(f"+ Granted: {r.mention}")
                if any(getattr(r.permissions, p[0]) for p in HIGH_RISK_PERMISSIONS):
                    is_escalation = True
            for r in removed_roles:
                role_changes.append(f"- Revoked: {r.name}")

            embed = discord.Embed(
                title="Member Roles Updated",
                description=f"**Member:** {after.mention} ({after.display_name})\n\n" + "\n".join(role_changes),
                color=discord.Color.gold() if is_escalation else discord.Color.blue(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {guild.name} | Member Audit")
            await self.send_audit_embed(guild, embed)

        # 3. Member Timeout Changes
        if before.timed_out_until != after.timed_out_until:
            if after.timed_out_until:
                embed = discord.Embed(
                    title="Member Timed Out",
                    description=f"**Member:** {after.mention} ({after.display_name})\n**Timeout Until:** {after.timed_out_until.strftime('%Y-%m-%d %H:%M:%S UTC')}",
                    color=discord.Color.dark_red(),
                    timestamp=datetime.now()
                )
            else:
                embed = discord.Embed(
                    title="Member Timeout Removed",
                    description=f"**Member:** {after.mention} ({after.display_name})\n**Status:** Communication restored",
                    color=discord.Color.green(),
                    timestamp=datetime.now()
                )
            embed.set_footer(text=f"Server: {guild.name} | Security Audit")
            await self.send_audit_embed(guild, embed)

    # --- CHANNEL EVENTS ---

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        embed = discord.Embed(
            title="Channel Created",
            description=f"**Channel:** {channel.mention} (`#{channel.name}`)\n**Type:** {str(channel.type).capitalize()}\n**ID:** {channel.id}",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {channel.guild.name} | Channel Audit")
        await self.send_audit_embed(channel.guild, embed)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        embed = discord.Embed(
            title="Channel Deleted",
            description=f"**Channel Name:** `#{channel.name}`\n**Type:** {str(channel.type).capitalize()}\n**ID:** {channel.id}",
            color=discord.Color.red(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {channel.guild.name} | Channel Audit")
        await self.send_audit_embed(channel.guild, embed)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
        changes = []
        if before.name != after.name:
            changes.append(f"• **Name:** `#{before.name}` -> `#{after.name}`")
        if getattr(before, "category", None) != getattr(after, "category", None):
            old_cat = before.category.name if getattr(before, "category", None) else "None"
            new_cat = after.category.name if getattr(after, "category", None) else "None"
            changes.append(f"• **Category:** '{old_cat}' -> '{new_cat}'")
        if getattr(before, "topic", None) != getattr(after, "topic", None):
            changes.append(f"• **Topic Updated**")

        if not changes:
            return

        embed = discord.Embed(
            title="Channel Updated",
            description=f"**Channel:** {after.mention}\n**ID:** {after.id}\n\n" + "\n".join(changes),
            color=discord.Color.orange(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {after.guild.name} | Channel Audit")
        await self.send_audit_embed(after.guild, embed)

    # --- EMOJI EVENTS ---

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before: List[discord.Emoji], after: List[discord.Emoji]):
        if not Config.is_guild_allowed(guild.id):
            return

        added_emojis = [e for e in after if e not in before]
        removed_emojis = [e for e in before if e not in after]

        if added_emojis:
            for emoji in added_emojis:
                embed = discord.Embed(
                    title="Custom Emoji Created",
                    description=f"**Emoji Name:** `:{emoji.name}:`\n**Emoji ID:** {emoji.id}",
                    color=discord.Color.green(),
                    timestamp=datetime.now()
                )
                embed.set_footer(text=f"Server: {guild.name} | Emoji Audit")
                await self.send_audit_embed(guild, embed)

        if removed_emojis:
            for emoji in removed_emojis:
                embed = discord.Embed(
                    title="Custom Emoji Deleted",
                    description=f"**Emoji Name:** `:{emoji.name}:`\n**Emoji ID:** {emoji.id}",
                    color=discord.Color.red(),
                    timestamp=datetime.now()
                )
                embed.set_footer(text=f"Server: {guild.name} | Emoji Audit")
                await self.send_audit_embed(guild, embed)

    # --- VOICE EVENTS ---

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        if not member.guild or not Config.is_guild_allowed(member.guild.id):
            return

        # Voice Channel Join
        if before.channel is None and after.channel is not None:
            embed = discord.Embed(
                title="Voice Channel Joined",
                description=f"**Member:** {member.mention} ({member.display_name})\n**Channel:** {after.channel.mention}",
                color=discord.Color.blue(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {member.guild.name} | Voice Audit")
            await self.send_audit_embed(member.guild, embed)

    # --- BANS & UNBANS ---

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        embed = discord.Embed(
            title="Member Banned",
            description=f"**User:** {user.mention} ({user.name})\n**User ID:** {user.id}",
            color=discord.Color.dark_red(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {guild.name} | Security Audit")
        await self.send_audit_embed(guild, embed)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        embed = discord.Embed(
            title="Member Unbanned",
            description=f"**User:** {user.mention} ({user.name})\n**User ID:** {user.id}",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {guild.name} | Security Audit")
        await self.send_audit_embed(guild, embed)

    # --- INVITES ---

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        if not invite.guild or not Config.is_guild_allowed(invite.guild.id):
            return

        inviter_str = invite.inviter.mention if invite.inviter else "Server / Direct Link"
        channel_str = invite.channel.mention if invite.channel else "sign-up"
        max_uses_str = str(invite.max_uses) if invite.max_uses > 0 else "Unlimited"

        embed = discord.Embed(
            title="Invite Created",
            description=(
                f"**Invite Code:** `{invite.code}`\n"
                f"**Created by:** {inviter_str}\n"
                f"**Target Channel:** {channel_str}\n"
                f"**Max Uses:** {max_uses_str}"
            ),
            color=discord.Color.teal(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {invite.guild.name} | Invite Audit")
        await self.send_audit_embed(invite.guild, embed)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite):
        if not invite.guild or not Config.is_guild_allowed(invite.guild.id):
            return

        embed = discord.Embed(
            title="Invite Deleted / Expired",
            description=f"**Invite Code:** `{invite.code}`",
            color=discord.Color.dark_grey(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {invite.guild.name} | Invite Audit")
        await self.send_audit_embed(invite.guild, embed)

    # --- MODERATOR COMMAND AUDITING ---

    @commands.Cog.listener()
    async def on_command(self, ctx: commands.Context):
        if not ctx.guild or not Config.is_guild_allowed(ctx.guild.id):
            return

        # 1. Skip auditing commands executed in designated #brickognize channel
        brickognize_channel_id = Config.get_brickognize_channel_id(ctx.guild.id)
        if brickognize_channel_id and ctx.channel.id == brickognize_channel_id:
            return

        if not ctx.command:
            return

        cmd_name = (ctx.command.name or "").lower()
        cog_name = ctx.command.cog_name or ""

        # 2. Skip auditing help command
        if cmd_name == "help":
            return

        # 3. Skip auditing building instructions commands
        if cmd_name in ["instructions", "buildinginstructions", "inst"]:
            return

        # 4. Skip auditing LEGO Catalog commands (Rebrickable cog)
        if cog_name == "RebrickableCog" or cmd_name in ["set", "setfigs", "alternates", "alterrnates"]:
            return

        # 5. Skip auditing !stats when inspecting oneself
        if cmd_name == "stats":
            msg_content = ctx.message.content.strip() if (ctx.message and ctx.message.content) else ""
            tokens = msg_content.split() if msg_content else []
            if len(tokens) <= 1:
                return
            arg = tokens[1].lower().strip("<@!>")
            author_id = str(ctx.author.id)
            author_name = (ctx.author.name or "").lower()
            author_display = (ctx.author.display_name or "").lower()
            if arg in (author_id, author_name, author_display):
                return

        # Determine command text representation for both prefix commands and slash interactions
        cmd_text = ""
        if ctx.interaction:
            cmd_text = f"/{ctx.command.qualified_name}"
            options = ctx.interaction.data.get("options", []) if ctx.interaction and ctx.interaction.data else []
            opts_parts = []
            for opt in options:
                opt_name = opt.get("name")
                opt_val = opt.get("value")
                if opt_name and opt_val is not None:
                    val_str = str(opt_val)
                    if len(val_str) > 50:
                        val_str = val_str[:47] + "..."
                    opts_parts.append(f"{opt_name}:{val_str}")
            if opts_parts:
                cmd_text = f"{cmd_text} {' '.join(opts_parts)}"
        elif ctx.message and ctx.message.content and ctx.message.content.strip():
            cmd_text = ctx.message.content.strip()
        else:
            cmd_text = f"/{ctx.command.qualified_name}" if ctx.command else "Unknown Command"

        embed = discord.Embed(
            title="Bot Command Executed",
            description=(
                f"**Executor:** {ctx.author.mention} ({ctx.author.display_name})\n"
                f"**Command:** `{cmd_text}`\n"
                f"**Channel:** {ctx.channel.mention}"
            ),
            color=discord.Color.purple(),
            timestamp=datetime.now()
        )
        embed.set_footer(text=f"Server: {ctx.guild.name} | Command Audit")
        await self.send_audit_embed(ctx.guild, embed)

async def setup(bot: commands.Bot):
    await bot.add_cog(ServerAuditCog(bot))
