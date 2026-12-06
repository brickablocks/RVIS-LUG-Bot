import logging
import discord
from typing import Optional

from config import Config
import database

logger = logging.getLogger("RVIS_BrickognizeTOSViews")

async def update_user_brickognize_permissions(guild: discord.Guild, user_id: int, status: str) -> bool:
    """
    Applies channel permission overrides for a user in the Brickognize channel based on TOS status.
    - 'AGREED': view_channel=True, send_messages=True
    - 'VIEW_ONLY': view_channel=True, send_messages=False
    - 'OPTED_OUT': view_channel=False
    """
    channel_id = Config.get_brickognize_channel_id(guild.id)
    if not channel_id:
        logger.warning(f"Brickognize channel ID not configured for guild {guild.id}")
        return False

    channel = guild.get_channel(channel_id)
    if not channel:
        try:
            channel = await guild.fetch_channel(channel_id)
        except Exception as e:
            logger.error(f"Failed to fetch Brickognize channel {channel_id} in guild {guild.id}: {e}")
            return False

    member = guild.get_member(user_id)
    if not member:
        try:
            member = await guild.fetch_member(user_id)
        except Exception as e:
            logger.error(f"Failed to fetch member {user_id} in guild {guild.id}: {e}")
            return False

    try:
        if status == "AGREED":
            await channel.set_permissions(
                member,
                view_channel=True,
                send_messages=True,
                reason="Accepted Brickognize Terms of Service"
            )
        elif status == "VIEW_ONLY":
            await channel.set_permissions(
                member,
                view_channel=True,
                send_messages=False,
                reason="Opted out of Brickognize posting (View Only)"
            )
        elif status == "OPTED_OUT":
            await channel.set_permissions(
                member,
                view_channel=False,
                reason="Opted out of Brickognize (Channel Hidden)"
            )
        return True
    except discord.Forbidden:
        logger.error(f"Missing permissions to update channel overrides for {member} in #{channel.name}")
        return False
    except Exception as e:
        logger.error(f"Error setting permissions for {member} in #{channel.name}: {e}")
        return False


class BrickognizeOptOutConfirmView(discord.ui.View):
    """Ephemeral confirmation view when user clicks Opt Out."""

    def __init__(self):
        super().__init__(timeout=180)

    @discord.ui.button(label="Yes", style=discord.ButtonStyle.danger, custom_id="brickognize_optout_yes")
    async def confirm_yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        """User confirms opting out completely (hides channel)."""
        guild = interaction.guild
        user_id = interaction.user.id

        if not guild:
            await interaction.response.send_message("This action must be performed within a server.", ephemeral=True)
            return

        database.set_brickognize_tos_status(guild.id, user_id, "OPTED_OUT")
        await update_user_brickognize_permissions(guild, user_id, "OPTED_OUT")

        for child in self.children:
            child.disabled = True

        await interaction.response.edit_message(
            content="You have opted out of Brickognize. The channel is now hidden from view for your account.",
            view=None
        )

    @discord.ui.button(label="No", style=discord.ButtonStyle.secondary, custom_id="brickognize_optout_no")
    async def confirm_no(self, interaction: discord.Interaction, button: discord.ui.Button):
        """User declines hiding channel, keeping it view-only."""
        guild = interaction.guild
        user_id = interaction.user.id

        if not guild:
            await interaction.response.send_message("This action must be performed within a server.", ephemeral=True)
            return

        database.set_brickognize_tos_status(guild.id, user_id, "VIEW_ONLY")
        await update_user_brickognize_permissions(guild, user_id, "VIEW_ONLY")

        for child in self.children:
            child.disabled = True

        await interaction.response.edit_message(
            content="The brickognize channel will remain view only for your account.",
            view=None
        )


class BrickognizeTOSChoiceView(discord.ui.View):
    """Ephemeral TOS detail view presenting Agree, Opt Out, and TOS link buttons."""

    def __init__(self):
        super().__init__(timeout=300)
        self.add_item(discord.ui.Button(
            label="Read Full Terms of Service",
            style=discord.ButtonStyle.link,
            url=Config.BRICKOGNIZE_TOS_URL
        ))

    @discord.ui.button(label="Agree & Enable Posting", style=discord.ButtonStyle.success, custom_id="brickognize_agree_btn")
    async def agree_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        """User agrees to TOS."""
        guild = interaction.guild
        user_id = interaction.user.id

        if not guild:
            await interaction.response.send_message("This action must be performed within a server.", ephemeral=True)
            return

        database.set_brickognize_tos_status(guild.id, user_id, "AGREED")
        success = await update_user_brickognize_permissions(guild, user_id, "AGREED")

        if success:
            await interaction.response.send_message(
                "You have accepted the Brickognize Terms of Service. Posting permissions have been enabled for your account in the channel.",
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                "Your acceptance was recorded, but permission updates failed. Please notify a server administrator.",
                ephemeral=True
            )

    @discord.ui.button(label="Opt Out", style=discord.ButtonStyle.secondary, custom_id="brickognize_optout_btn")
    async def opt_out_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        """User selects Opt Out, prompting confirmation."""
        confirm_prompt = (
            "Opting out will hide this channel from view for your account. Do you wish to proceed? "
            "Click yes to continue, or no to make the brickognize channel view only for your account."
        )
        confirm_view = BrickognizeOptOutConfirmView()
        await interaction.response.send_message(
            content=confirm_prompt,
            view=confirm_view,
            ephemeral=True
        )


class BrickognizeTOSPersistentLaunchView(discord.ui.View):
    """Persistent button view deployed in #brickognize channel."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Click here to enable Brickognize",
        style=discord.ButtonStyle.primary,
        custom_id="brickognize_tos_launch_btn"
    )
    async def launch_tos(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Launches the ephemeral TOS review view."""
        guild = interaction.guild
        user_id = interaction.user.id

        if not guild:
            await interaction.response.send_message("This action must be performed within a server.", ephemeral=True)
            return

        # Check feature flag scoping
        if not Config.is_brickognize_tos_gating_enabled(guild.id):
            await interaction.response.send_message(
                "Brickognize TOS gating is currently disabled for this server.",
                ephemeral=True
            )
            return

        embed = discord.Embed(
            title="Brickognize Terms of Service",
            description=Config.BRICKOGNIZE_TOS_TEXT,
            color=discord.Color.blue()
        )
        embed.set_footer(text="Read full terms at brickognize.com/terms-of-service")

        choice_view = BrickognizeTOSChoiceView()
        await interaction.response.send_message(
            embed=embed,
            view=choice_view,
            ephemeral=True
        )
