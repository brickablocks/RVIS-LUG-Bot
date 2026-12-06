import discord
import logging
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple
from discord.ext import commands, tasks

from config import Config
import database
from router.google_calendar import GoogleCalendarRouter

logger = logging.getLogger("RVIS_EventsSyncCog")

def parse_user_datetime(dt_str: str) -> Optional[datetime]:
    """Parses user input datetime string into a timezone-aware UTC datetime."""
    dt_str = dt_str.strip()
    formats = [
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %I:%M %p",
        "%Y-%m-%dT%H:%M",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y %I:%M %p"
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(dt_str, fmt)
            local_tz = Config.get_timezone()
            dt = dt.replace(tzinfo=local_tz)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None

def parse_end_datetime_or_duration(end_str: str, start_dt: datetime) -> datetime:
    """
    Parses end time or duration string.
    Supports:
    - Duration in hours (e.g., "2", "2.5", "3.0")
    - Full datetime (e.g., "2026-10-15 20:00")
    - Time-only on same day (e.g., "20:00", "8:00 PM")
    Defaults to start_dt + 2 hours if invalid or empty.
    """
    if not end_str or not end_str.strip():
        return start_dt + timedelta(hours=2)

    val = end_str.strip()

    # 1. Check if it's a numeric duration in hours
    try:
        hours = float(val)
        if hours > 0:
            return start_dt + timedelta(hours=hours)
    except ValueError:
        pass

    # 2. Check full datetime format via parse_user_datetime
    full_dt = parse_user_datetime(val)
    if full_dt:
        if full_dt > start_dt:
            return full_dt

    # 3. Check time-only formats (e.g. "20:00", "8:00 PM", "8pm", "8 pm")
    time_formats = ["%H:%M", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p"]
    for fmt in time_formats:
        try:
            t = datetime.strptime(val, fmt).time()
            end_dt = start_dt.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
            if end_dt <= start_dt:
                end_dt += timedelta(days=1)
            return end_dt
        except ValueError:
            continue

    return start_dt + timedelta(hours=2)


class EditEventModal(discord.ui.Modal, title="Edit Event Details"):
    name_input = discord.ui.TextInput(
        label="Event Name",
        style=discord.TextStyle.short,
        placeholder="LUG Build Meeting",
        required=True,
        max_length=100
    )
    location_input = discord.ui.TextInput(
        label="Location / Venue Address",
        style=discord.TextStyle.short,
        placeholder="Local Library or Community Center",
        required=False,
        max_length=100
    )
    start_input = discord.ui.TextInput(
        label="Start Time (YYYY-MM-DD HH:MM)",
        style=discord.TextStyle.short,
        placeholder="2026-10-15 18:00",
        required=True,
        max_length=30
    )
    end_input = discord.ui.TextInput(
        label="End Time or Duration in Hours",
        style=discord.TextStyle.short,
        placeholder="2 (hours), 20:00, or 2026-10-15 20:00",
        required=False,
        max_length=30
    )
    desc_input = discord.ui.TextInput(
        label="Event Description",
        style=discord.TextStyle.paragraph,
        placeholder="Enter event overview, guidelines, and details...",
        required=False,
        max_length=1000
    )

    def __init__(self, parent_view: "EventDraftControlView"):
        super().__init__()
        self.parent_view = parent_view
        self.name_input.default = (parent_view.event_name[:100]) if parent_view.event_name else ""
        self.location_input.default = (parent_view.location[:100]) if parent_view.location else ""
        self.start_input.default = parent_view.start_str
        self.desc_input.default = (parent_view.description[:1000]) if parent_view.description else ""

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.event_name = self.name_input.value or "LUG Event"
        self.parent_view.location = self.location_input.value or Config.LUG_DEFAULT_LOCATION
        self.parent_view.start_str = self.start_input.value or ""
        self.parent_view.description = self.desc_input.value or ""

        parsed_start = parse_user_datetime(self.start_input.value or "")
        if parsed_start:
            self.parent_view.start_dt = parsed_start
            self.parent_view.end_dt = parse_end_datetime_or_duration(self.end_input.value or "", parsed_start)

        await interaction.response.send_message("Event draft details updated!", ephemeral=True)
        await self.parent_view.update_embed_message()


class CreateEventModal(discord.ui.Modal, title="Draft New LUG Event"):
    name_input = discord.ui.TextInput(
        label="Event Name",
        style=discord.TextStyle.short,
        placeholder="LUG Monthly Meeting",
        required=True,
        max_length=100
    )
    location_input = discord.ui.TextInput(
        label="Location / Venue",
        style=discord.TextStyle.short,
        placeholder="123 Bricks St, Your City",
        required=False,
        max_length=100
    )
    start_input = discord.ui.TextInput(
        label="Start Date & Time (YYYY-MM-DD HH:MM)",
        style=discord.TextStyle.short,
        placeholder="2026-10-15 18:00",
        required=True,
        max_length=30
    )
    end_input = discord.ui.TextInput(
        label="End Time or Duration in Hours",
        style=discord.TextStyle.short,
        placeholder="2 (hours), 20:00, or 2026-10-15 20:00",
        required=False,
        default="2",
        max_length=30
    )
    desc_input = discord.ui.TextInput(
        label="Event Description",
        style=discord.TextStyle.paragraph,
        placeholder="Event details, guidelines, and agenda...",
        required=False,
        max_length=1000
    )

    def __init__(self, cog: "EventsSyncCog", creator: discord.Member, launcher_message: Optional[discord.Message] = None):
        super().__init__()
        self.cog = cog
        self.creator = creator
        self.launcher_message = launcher_message

    async def on_submit(self, interaction: discord.Interaction):
        start_str = self.start_input.value or ""
        parsed_start = parse_user_datetime(start_str)

        if not parsed_start:
            await interaction.response.send_message(
                "Invalid date/time format. Please use YYYY-MM-DD HH:MM (e.g. 2026-10-15 18:00).",
                ephemeral=True
            )
            return

        parsed_end = parse_end_datetime_or_duration(self.end_input.value or "", parsed_start)
        event_name = self.name_input.value or "LUG Event"
        location = self.location_input.value or Config.LUG_DEFAULT_LOCATION
        description = self.desc_input.value or ""

        # Create control view and post to #queue
        queue_channel_id = Config.get_queue_channel_id(interaction.guild.id)
        queue_channel = interaction.guild.get_channel(queue_channel_id)

        if not queue_channel:
            await interaction.response.send_message("Queue channel not found in server config.", ephemeral=True)
            return

        view = EventDraftControlView(
            creator=self.creator,
            event_name=event_name,
            location=location,
            start_dt=parsed_start,
            end_dt=parsed_end,
            start_str=start_str,
            description=description
        )

        embed = view.build_embed()
        msg = await queue_channel.send(content=f"**New Event Draft Pending Admin Approval** (Drafted by {self.creator.mention})", embed=embed, view=view)
        view.message = msg

        # Delete launcher message with button to keep channel clean
        if self.launcher_message:
            try:
                await self.launcher_message.delete()
            except Exception as e:
                logger.debug(f"Could not delete launcher message: {e}")

        await interaction.response.send_message(
            f"Event draft submitted for review in {queue_channel.mention}!",
            ephemeral=True
        )


class EventDraftControlView(discord.ui.View):
    def __init__(
        self,
        creator: discord.Member,
        event_name: str,
        location: str,
        start_dt: datetime,
        end_dt: datetime,
        start_str: str,
        description: str
    ):
        super().__init__(timeout=86400)
        self.creator = creator
        self.event_name = event_name
        self.location = location
        self.start_dt = start_dt
        self.end_dt = end_dt
        self.start_str = start_str
        self.description = description
        self.message: Optional[discord.Message] = None

    def build_embed(self) -> discord.Embed:
        desc = self.description if self.description else "*No description provided*"
        if len(desc) > 4000:
            desc = desc[:3997] + "..."
        embed = discord.Embed(
            title=f"Draft Event: {self.event_name[:100]}",
            description=desc,
            color=discord.Color.blue(),
            timestamp=datetime.now(timezone.utc)
        )
        embed.add_field(name="Location", value=f"`{self.location[:100]}`", inline=True)

        formatted_start = f"<t:{int(self.start_dt.timestamp())}:F>"
        formatted_end = f"<t:{int(self.end_dt.timestamp())}:t>"
        embed.add_field(name="Start Time", value=formatted_start, inline=True)
        embed.add_field(name="End Time", value=formatted_end, inline=True)
        embed.set_footer(text=f"Drafted by {self.creator.display_name} | Pending Approval", icon_url=self.creator.display_avatar.url if self.creator.display_avatar else None)
        return embed

    async def update_embed_message(self):
        if self.message:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except Exception as e:
                logger.error(f"Error updating event draft embed: {e}")

    @discord.ui.button(label="Approve: Public (Discord + Google Calendar)", style=discord.ButtonStyle.success, row=0)
    async def approve_public_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        has_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator

        if not has_admin:
            await interaction.response.send_message("You must be an Administrator to approve event drafts.", ephemeral=True)
            return

        # Peer Moderation Guard
        if interaction.user.id == self.creator.id:
            await interaction.response.send_message("You cannot approve your own event draft! Another administrator must review and approve this post.", ephemeral=True)
            return

        await interaction.response.defer()

        for child in self.children:
            child.disabled = True

        try:
            # Create Discord Scheduled Event
            disc_event = await interaction.guild.create_scheduled_event(
                name=self.event_name[:100],
                description=(self.description[:1000] if self.description else f"{Config.LUG_NAME} Event"),
                start_time=self.start_dt,
                end_time=self.end_dt,
                location=self.location[:100],
                entity_type=discord.EntityType.external,
                privacy_level=discord.PrivacyLevel.guild_only
            )

            embed = self.build_embed()
            embed.title = f"Approved Event: {self.event_name}"
            embed.color = discord.Color.green()
            embed.add_field(name="Discord Event Link", value=f"[Jump to Event]({disc_event.url})", inline=False)
            embed.add_field(
                name="Website Calendar Sync",
                value=f"To display this public event on the website calendar, invite guest:\n`{Config.WEBSITE_CALENDAR_GUEST_EMAIL}`",
                inline=False
            )
            embed.set_footer(text=f"Approved by {interaction.user.display_name} | Published Publicly", icon_url=interaction.user.display_avatar.url if interaction.user.display_avatar else None)

            if interaction.message:
                await interaction.message.edit(content=f"**Event Approved & Published by {interaction.user.mention}!**", embed=embed, view=self)

        except Exception as e:
            logger.error(f"Error creating Discord scheduled event: {e}")
            await interaction.followup.send(f"Failed to create scheduled event: {e}", ephemeral=True)

    @discord.ui.button(label="Approve: Private (Discord Only)", style=discord.ButtonStyle.primary, row=0)
    async def approve_private_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        has_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator

        if not has_admin:
            await interaction.response.send_message("You must be an Administrator to approve event drafts.", ephemeral=True)
            return

        if interaction.user.id == self.creator.id:
            await interaction.response.send_message("You cannot approve your own event draft! Another administrator must review and approve this post.", ephemeral=True)
            return

        await interaction.response.defer()

        for child in self.children:
            child.disabled = True

        try:
            disc_event = await interaction.guild.create_scheduled_event(
                name=self.event_name[:100],
                description=(self.description[:1000] if self.description else f"{Config.LUG_NAME} Member Event"),
                start_time=self.start_dt,
                end_time=self.end_dt,
                location=self.location[:100],
                entity_type=discord.EntityType.external,
                privacy_level=discord.PrivacyLevel.guild_only
            )

            embed = self.build_embed()
            embed.title = f"Approved Event (Discord Only): {self.event_name}"
            embed.color = discord.Color.green()
            embed.add_field(name="Discord Event Link", value=f"[Jump to Event]({disc_event.url})", inline=False)
            embed.add_field(
                name="Website Calendar Sync",
                value=f"Do NOT invite `{Config.WEBSITE_CALENDAR_GUEST_EMAIL}` (Private event restricted to Discord).",
                inline=False
            )
            embed.set_footer(text=f"Approved by {interaction.user.display_name} | Internal Discord Only", icon_url=interaction.user.display_avatar.url if interaction.user.display_avatar else None)

            if interaction.message:
                await interaction.message.edit(content=f"**Internal Event Approved by {interaction.user.mention}!**", embed=embed, view=self)

        except Exception as e:
            logger.error(f"Error creating private scheduled event: {e}")
            await interaction.followup.send(f"Failed to create scheduled event: {e}", ephemeral=True)

    @discord.ui.button(label="Edit Details", style=discord.ButtonStyle.secondary, row=1)
    async def edit_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        has_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator

        if not has_admin and interaction.user.id != self.creator.id:
            await interaction.response.send_message("Only Administrators or the draft creator can edit event details.", ephemeral=True)
            return

        modal = EditEventModal(self)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Reject / Cancel", style=discord.ButtonStyle.danger, row=1)
    async def reject_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        has_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator

        if not has_admin and interaction.user.id != self.creator.id:
            await interaction.response.send_message("You must be an Administrator to reject event drafts.", ephemeral=True)
            return

        for child in self.children:
            child.disabled = True

        embed = self.build_embed()
        embed.title = f"Event Rejected: {self.event_name}"
        embed.color = discord.Color.red()
        embed.set_footer(text=f"Rejected by {interaction.user.display_name}", icon_url=interaction.user.display_avatar.url if interaction.user.display_avatar else None)

        if interaction.message:
            await interaction.message.edit(content=f"**Event draft was rejected by {interaction.user.mention}.**", embed=embed, view=self)
        await interaction.response.send_message("Event draft cancelled.", ephemeral=True)


class CreateEventButtonView(discord.ui.View):
    def __init__(self, cog: "EventsSyncCog", creator: discord.User):
        super().__init__(timeout=180)
        self.cog = cog
        self.creator = creator

    @discord.ui.button(label="Draft New Event", style=discord.ButtonStyle.primary, row=0)
    async def open_modal_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.creator.id:
            await interaction.response.send_message("Only the user who initiated !createevent can open this form.", ephemeral=True)
            return
        modal = CreateEventModal(self.cog, interaction.user, launcher_message=interaction.message)
        await interaction.response.send_modal(modal)


class EventsSyncCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.auto_sync_loop.start()
        self.reminder_loop.start()

    def cog_unload(self):
        self.auto_sync_loop.cancel()
        self.reminder_loop.cancel()

    @commands.hybrid_command(name="createevent", aliases=["newevent"], description="Opens modal form to draft a new LUG event for admin review.")
    async def create_event_command(self, ctx: commands.Context):
        """Opens modal to draft a new LUG event for admin review."""
        if not Config.is_guild_allowed(ctx.guild.id):
            if ctx.interaction:
                await ctx.interaction.response.send_message("Bot is in Testing Mode and restricted to the test server.", ephemeral=True)
            else:
                await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        # Attempt to delete the user's triggering !createevent command message
        if not ctx.interaction and ctx.message:
            try:
                await ctx.message.delete()
            except Exception:
                pass

        if ctx.interaction:
            modal = CreateEventModal(self, ctx.author)
            await ctx.interaction.response.send_modal(modal)
        else:
            view = CreateEventButtonView(self, ctx.author)
            await ctx.send("Click the button below to draft a new LUG event for admin review:", view=view)

    @commands.command(name="syncevents")
    async def sync_events_command(self, ctx: commands.Context):
        """Admin command: Force syncs Google Calendar events to Discord Scheduled Events."""
        if not Config.is_guild_allowed(ctx.guild.id):
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        has_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator
        if not has_admin:
            await ctx.send("Only Administrators can run !syncevents.")
            return

        status_msg = await ctx.send("Fetching Google Calendar events and synchronizing Discord Scheduled Events...")
        created_count, updated_count, failed_count = await self.sync_guild_events(ctx.guild)
        msg = f"Sync complete! Created **{created_count}** new events and updated **{updated_count}** existing Discord Scheduled Events."
        if failed_count > 0:
            msg += f" ({failed_count} failed to create)."
        await status_msg.edit(content=msg)

    async def sync_guild_events(self, guild: discord.Guild) -> Tuple[int, int, int]:
        """Fetches Google Calendar events and creates missing or updates existing Discord Scheduled Events."""
        try:
            g_events = await GoogleCalendarRouter.fetch_upcoming_events()
            if not g_events:
                return 0, 0, 0

            existing_events = await guild.fetch_scheduled_events()

            created_count = 0
            updated_count = 0
            failed_count = 0
            used_discord_event_ids = set()

            for g_evt in g_events:
                name = g_evt["summary"][:100]
                start_dt = g_evt["start_time"]
                end_dt = g_evt["end_time"]
                location = g_evt["location"][:100]
                description = (g_evt["description"][:1000] if g_evt["description"] else f"{Config.LUG_NAME} Event")

                # Match an existing Discord event by normalized name AND close date/time (within 6 hours or same date)
                matched_event = None
                for e in existing_events:
                    if e.id in used_discord_event_ids:
                        continue
                    if e.status in (discord.EventStatus.cancelled, discord.EventStatus.completed):
                        continue
                    if e.name.lower().strip() == name.lower().strip():
                        # Check if start time is within 6 hours or same UTC date
                        time_diff = abs(int(e.start_time.timestamp()) - int(start_dt.timestamp()))
                        if time_diff <= 21600 or e.start_time.date() == start_dt.date():
                            matched_event = e
                            break

                if matched_event:
                    used_discord_event_ids.add(matched_event.id)
                    needs_update = (
                        abs(int(matched_event.start_time.timestamp()) - int(start_dt.timestamp())) > 60 or
                        matched_event.description != description or
                        matched_event.location != location
                    )
                    if needs_update:
                        try:
                            await matched_event.edit(
                                start_time=start_dt,
                                end_time=end_dt,
                                description=description,
                                location=location
                            )
                            updated_count += 1
                            logger.info(f"Updated Discord Scheduled Event '{name}' ({matched_event.id}) for guild {guild.name}")
                            await asyncio.sleep(1.0)
                        except Exception as update_err:
                            logger.error(f"Could not update scheduled event '{name}': {update_err}")
                else:
                    try:
                        await guild.create_scheduled_event(
                            name=name,
                            description=description,
                            start_time=start_dt,
                            end_time=end_dt,
                            location=location,
                            entity_type=discord.EntityType.external,
                            privacy_level=discord.PrivacyLevel.guild_only
                        )
                        created_count += 1
                        logger.info(f"Created Discord Scheduled Event '{name}' for guild {guild.name}")
                        await asyncio.sleep(1.5)  # Rate limit protection for Discord API
                    except Exception as e:
                        failed_count += 1
                        logger.error(f"Could not create scheduled event '{name}': {e}")

            return created_count, updated_count, failed_count
        except Exception as e:
            logger.error(f"Error syncing events for guild {guild.name}: {e}")
            return 0, 0, 0

    @tasks.loop(hours=12)
    async def auto_sync_loop(self):
        """Periodic task running every 12 hours to auto-sync Google Calendar into Discord."""
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            if Config.is_guild_allowed(guild.id):
                await self.sync_guild_events(guild)

    @tasks.loop(hours=1)
    async def reminder_loop(self):
        """Periodic task running every 1 hour checking 3-tier reminder intervals."""
        await self.bot.wait_until_ready()
        now_utc = datetime.now(timezone.utc)

        for guild in self.bot.guilds:
            if not Config.is_guild_allowed(guild.id):
                continue

            events_channel_id = Config.get_events_channel_id(guild.id)
            events_role_id = Config.get_events_role_id(guild.id)

            channel = guild.get_channel(events_channel_id)
            if not channel:
                continue

            try:
                scheduled_events = await guild.fetch_scheduled_events()
            except Exception as e:
                logger.error(f"Error fetching scheduled events for guild {guild.name}: {e}")
                continue

            for event in scheduled_events:
                if event.status != discord.EventStatus.scheduled:
                    continue

                delta = event.start_time - now_utc

                # Signature key based on normalized name and start hour to deduplicate across duplicate Discord events
                sig_key = f"{event.name.lower().strip()}_{int(event.start_time.timestamp() // 3600)}"

                # ----------------------------------------------------
                # TIER 1: 1 Week Before (6.5 days to 7.5 days)
                # ----------------------------------------------------
                if timedelta(days=6, hours=12) <= delta <= timedelta(days=7, hours=12):
                    if not database.is_event_reminder_sent(event.id, "1week") and not database.is_event_reminder_sent(sig_key, "1week"):
                        # Fetch interested members only when sending a reminder
                        interested_mentions = ""
                        try:
                            users = [user async for user in event.users()]
                            if users:
                                interested_mentions = " ".join([u.mention for u in users])
                        except Exception:
                            pass

                        embed = discord.Embed(
                            title=f"Upcoming Event Next Week: {event.name}",
                            description=f"**{event.name}** is scheduled for <t:{int(event.start_time.timestamp())}:F>!\n\n[Click here to view Event & RSVP]({event.url})",
                            color=discord.Color.blue(),
                            timestamp=now_utc
                        )
                        embed.add_field(name="Location", value=f"`{event.location}`" if event.location else "TBD", inline=True)
                        embed.set_footer(text=f"Server: {guild.name} | 1-Week Event Notification")

                        content_str = f"**Event Reminder (1 Week Out)**"
                        if interested_mentions:
                            content_str += f" | Interested: {interested_mentions}"

                        try:
                            await channel.send(content=content_str, embed=embed)
                            database.mark_event_reminder_sent(event.id, "1week")
                            database.mark_event_reminder_sent(sig_key, "1week")
                            logger.info(f"Sent 1-week reminder for event '{event.name}' in #{channel.name}")
                        except Exception as e:
                            logger.error(f"Error sending 1-week reminder: {e}")

                # ----------------------------------------------------
                # TIER 2: 1 Day Before (20 hours to 26 hours)
                # ----------------------------------------------------
                elif timedelta(hours=20) <= delta <= timedelta(hours=26):
                    if not database.is_event_reminder_sent(event.id, "1day") and not database.is_event_reminder_sent(sig_key, "1day"):
                        # Fetch interested members only when sending a reminder
                        interested_mentions = ""
                        try:
                            users = [user async for user in event.users()]
                            if users:
                                interested_mentions = " ".join([u.mention for u in users])
                        except Exception:
                            pass

                        embed = discord.Embed(
                            title=f"Event Tomorrow: {event.name}",
                            description=event.description or "*No detailed description provided*",
                            color=discord.Color.gold(),
                            timestamp=now_utc
                        )
                        embed.add_field(name="Start Time", value=f"<t:{int(event.start_time.timestamp())}:F>", inline=True)
                        embed.add_field(name="Location", value=f"`{event.location}`" if event.location else "TBD", inline=True)
                        embed.add_field(name="RSVP Link", value=f"[Open Event Page]({event.url})", inline=False)
                        embed.set_footer(text=f"Server: {guild.name} | 24-Hour Event Reminder")

                        content_str = f"**Event Reminder (Tomorrow!)**"
                        if interested_mentions:
                            content_str += f" | Interested: {interested_mentions}"

                        try:
                            await channel.send(content=content_str, embed=embed)
                            database.mark_event_reminder_sent(event.id, "1day")
                            database.mark_event_reminder_sent(sig_key, "1day")
                            logger.info(f"Sent 1-day reminder for event '{event.name}' in #{channel.name}")
                        except Exception as e:
                            logger.error(f"Error sending 1-day reminder: {e}")

                # ----------------------------------------------------
                # TIER 3: 2 Hours Before (15 mins to 2.5 hours)
                # ----------------------------------------------------
                elif timedelta(minutes=15) <= delta <= timedelta(hours=2, minutes=30):
                    if not database.is_event_reminder_sent(event.id, "2hours") and not database.is_event_reminder_sent(sig_key, "2hours"):
                        # Fetch interested members only when sending a reminder
                        interested_mentions = ""
                        try:
                            users = [user async for user in event.users()]
                            if users:
                                interested_mentions = " ".join([u.mention for u in users])
                        except Exception:
                            pass

                        evt_desc = f"\n\n{event.description}" if event.description else ""
                        desc = f"**{event.name[:100]}** starts in less than 2 hours at <t:{int(event.start_time.timestamp())}:t>!{evt_desc}"
                        if len(desc) > 4000:
                            desc = desc[:3997] + "..."
                        embed = discord.Embed(
                            title=f"Event Starting Soon: {event.name[:100]}",
                            description=desc,
                            color=discord.Color.green(),
                            timestamp=now_utc
                        )
                        embed.add_field(name="Location", value=f"`{event.location}`" if event.location else "TBD", inline=True)
                        embed.add_field(name="Direct Link", value=f"[Join Event]({event.url})", inline=False)
                        embed.set_footer(text=f"Server: {guild.name} | Final 2-Hour Reminder")

                        role_ping = f"<@&{events_role_id}>" if events_role_id > 0 else ""
                        pings = [p for p in [role_ping, interested_mentions] if p]
                        content_str = f"**Final Event Reminder!** " + " ".join(pings)

                        try:
                            await channel.send(content=content_str, embed=embed)
                            database.mark_event_reminder_sent(event.id, "2hours")
                            database.mark_event_reminder_sent(sig_key, "2hours")
                            logger.info(f"Sent 2-hour reminder for event '{event.name}' in #{channel.name}")
                        except Exception as e:
                            logger.error(f"Error sending 2-hour reminder: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(EventsSyncCog(bot))
