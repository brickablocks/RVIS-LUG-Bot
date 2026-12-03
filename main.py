import os
import asyncio
import logging
import discord
from discord.ext import commands

from config import Config
import database
from router.webhook_dispatcher import WebhookDispatcher

logger = logging.getLogger("RVIS_Main")
RETRY_DELAY_SECONDS = 300  # 5 minutes retry delay on connection failure


def log_integration_status():
    """Logs a concise summary of configured external services and optional features at startup."""
    integrations = [
        ("API4Bricks Pricing", bool(Config.API4BRICKS_API_KEY), "API4BRICKS_API_KEY"),
        ("Rebrickable Catalog", bool(Config.REBRICKABLE_API_KEY), "REBRICKABLE_API_KEY"),
        ("Brickset Metadata/Instructions", bool(Config.BRICKSET_API_KEY), "BRICKSET_API_KEY"),
        ("Google Calendar ICS", bool(Config.GOOGLE_CALENDAR_ICS_URL), "GOOGLE_CALENDAR_ICS_URL"),
        ("WordPress Publishing", bool(Config.WP_SITE_URL and Config.WP_USERNAME and Config.WP_APP_PASSWORD), "WP_SITE_URL/WP_USERNAME/WP_APP_PASSWORD"),
        ("Bluesky Publishing", bool(Config.BLUESKY_HANDLE and Config.BLUESKY_APP_PASSWORD), "BLUESKY_HANDLE/BLUESKY_APP_PASSWORD"),
        ("Meta Graph Publishing", bool(Config.META_SYSTEM_USER_TOKEN or Config.META_THREADS_ACCESS_TOKEN), "META_*"),
        ("Sender.net Email", bool(Config.SENDER_API_KEY), "SENDER_API_KEY"),
        ("Make.com Webhook", bool(Config.MAKE_WEBHOOK_URL or Config.MAKE_WEBHOOK_TEXT_URL or Config.MAKE_WEBHOOK_MEDIA_URL), "MAKE_WEBHOOK_*"),
    ]
    logger.info("=== RVIS-LUG-Bot Integration Status ===")
    for name, enabled, hint in integrations:
        status = "ENABLED" if enabled else f"DISABLED ({hint} not set)"
        logger.info(f"  - {name}: {status}")


def create_bot() -> commands.Bot:
    intents = discord.Intents.default()
    intents.messages = True
    intents.reactions = True
    intents.members = True
    intents.message_content = True
    intents.voice_states = True

    bot = commands.Bot(command_prefix="!", help_command=None, intents=intents)

    @bot.event
    async def on_ready():
        logger.info(f"Logged in successfully as {bot.user} (ID: {bot.user.id})")
        logger.info(f"LUG Name: '{Config.LUG_NAME}' | Environment: '{Config.ENVIRONMENT.upper()}'")
        logger.info("Connected Guilds:")

        for guild in bot.guilds:
            is_active = Config.is_guild_allowed(guild.id)
            status = "ACTIVE" if is_active else "IGNORED (Testing Scoping)"
            logger.info(f" - [{guild.name}] (ID: {guild.id}) -> {status}")

            if is_active:
                from cogs.onboarding import ensure_onboarding_provisioned
                await ensure_onboarding_provisioned(guild)

    @bot.event
    async def setup_hook():
        """Initializes database schema and loads cogs asynchronously."""
        database.init_db()

        core_cogs = [
            "cogs.tracker",
            "cogs.utilities",
            "cogs.brickognize",
            "cogs.social_queue",
            "cogs.anniversary",
            "cogs.rebrickable",
            "cogs.events_sync",
            "cogs.onboarding",
            "cogs.server_audit",
            "cogs.newsletter",
        ]
        for cog_name in core_cogs:
            try:
                await bot.load_extension(cog_name)
                logger.info(f"Loaded Cog: '{cog_name}'")
            except Exception as e:
                logger.error(f"Failed to load Cog '{cog_name}': {e}")

    return bot


async def main():
    if not os.path.exists(".env") and not Config.DISCORD_TOKEN:
        logger.error("No .env file found. Copy .env.example to .env and configure DISCORD_TOKEN before running.")
        return

    if not Config.DISCORD_TOKEN or Config.DISCORD_TOKEN == "your_bot_token_here":
        logger.error("Invalid DISCORD_TOKEN. Please update your .env file with a valid Discord Bot Token.")
        return

    log_integration_status()

    while True:
        bot = create_bot()
        try:
            logger.info("Starting Discord bot connection...")
            async with bot:
                await bot.start(Config.DISCORD_TOKEN)
            logger.info("Bot shut down cleanly.")
            break
        except discord.errors.LoginFailure as e:
            logger.critical(f"Invalid Discord Token: {e}. Stopping execution.")
            break
        except (KeyboardInterrupt, asyncio.CancelledError):
            logger.info("Bot execution terminated by user.")
            break
        except Exception as e:
            logger.error(f"Discord connection error encountered: {e}", exc_info=True)
            logger.info(f"Retrying startup in {RETRY_DELAY_SECONDS // 60} minutes ({RETRY_DELAY_SECONDS} seconds)...")
            await WebhookDispatcher.close_session()
            try:
                await asyncio.sleep(RETRY_DELAY_SECONDS)
            except (KeyboardInterrupt, asyncio.CancelledError):
                logger.info("Retry timer cancelled by user.")
                break
        finally:
            await WebhookDispatcher.close_session()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot execution terminated by user.")
