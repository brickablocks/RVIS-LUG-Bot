import logging
import discord
import database
from config import Config

logger = logging.getLogger("RVIS_SocialTOSViews")

DISCLOSURE_TEXT = (
    f"Images or links shared in the {Config.LUG_NAME} Showcase & Deals channels may be featured on "
    f"{Config.LUG_NAME}'s official website and social media feeds (Instagram, Facebook, Threads, Bluesky).\n\n"
    "When shared, your Discord username will receive attribution for the MOC or deal alert.\n\n"
    "If you consent to your MOC photos or deal posts being shared outside Discord, please confirm here and try posting your content again."
)

class SocialMediaTOSPromptView(discord.ui.View):
    """Interactive view offering Consent & Continue or Decline for social media cross-posting."""
    def __init__(self, target_user_id: int):
        super().__init__(timeout=600)
        self.target_user_id = target_user_id

    @discord.ui.button(label="Consent & Continue", style=discord.ButtonStyle.primary, custom_id="social_tos_consent_btn")
    async def consent(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.target_user_id:
            user_name = interaction.user.display_name
            await interaction.response.send_message(
                f"Sorry, {user_name}, this disclosure prompt is for the author of the post.",
                ephemeral=True
            )
            return

        guild_id = interaction.guild_id or (interaction.guild.id if interaction.guild else 0)
        user_id = interaction.user.id

        database.set_social_media_tos_status(guild_id, user_id, "AGREED")
        logger.info(f"User {interaction.user.display_name} ({user_id}) consented to social media disclosure in guild {guild_id}.")

        self.stop()
        await interaction.response.send_message(
            f"Thank you {interaction.user.mention}! Your consent has been recorded. Please upload your image again now.",
            ephemeral=True
        )
        try:
            await interaction.message.delete()
        except Exception:
            pass

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.secondary, custom_id="social_tos_decline_btn")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.target_user_id:
            user_name = interaction.user.display_name
            await interaction.response.send_message(
                f"Sorry, {user_name}, this disclosure prompt is for the author of the post.",
                ephemeral=True
            )
            return

        logger.info(f"User {interaction.user.display_name} ({interaction.user.id}) declined social media disclosure.")

        self.stop()
        await interaction.response.send_message(
            f"You have declined consent. Your post was removed. You will be prompted again if you attempt to post media in Showcase & Deals in the future.",
            ephemeral=True
        )
        try:
            await interaction.message.delete()
        except Exception:
            pass
