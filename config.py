import os
import json
import logging
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Logging Configuration
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("RVIS_Config")


class Config:
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "testing").lower()
    DISCORD_TOKEN: str = os.getenv("DISCORD_TOKEN", "")
    OWNER_DISCORD_ID: int = int(os.getenv("OWNER_DISCORD_ID", 0))

    # LUG Branding & Locale Configuration
    LUG_NAME: str = os.getenv("LUG_NAME", "My LUG")
    LUG_WEBSITE_URL: str = os.getenv("LUG_WEBSITE_URL", "")
    LUG_CONTACT_URL: str = os.getenv("LUG_CONTACT_URL", "")
    LUG_DEFAULT_LOCATION: str = os.getenv("LUG_DEFAULT_LOCATION", "Local Community Center")
    LUG_TIMEZONE: str = os.getenv("LUG_TIMEZONE", "America/New_York")
    LUG_DEFAULT_HASHTAGS: str = os.getenv("LUG_DEFAULT_HASHTAGS", "#LEGO #AFOL #LEGOMOC")
    LUG_BYLAWS_URL: str = os.getenv("LUG_BYLAWS_URL", "")
    LUG_WELCOME_PACKET_URL: str = os.getenv("LUG_WELCOME_PACKET_URL", "")
    LUG_BLUESKY_URL: str = os.getenv("LUG_BLUESKY_URL", "")
    LUG_INSTAGRAM_URL: str = os.getenv("LUG_INSTAGRAM_URL", "")
    LUG_FACEBOOK_URL: str = os.getenv("LUG_FACEBOOK_URL", "")
    LUG_BANNER_URL: str = os.getenv("LUG_BANNER_URL", "")
    LUG_LOGO_CIRCULAR_URL: str = os.getenv("LUG_LOGO_CIRCULAR_URL", "")
    LUG_LOGO_BUILDING_URL: str = os.getenv("LUG_LOGO_BUILDING_URL", "")

    # Server Guild IDs
    TEST_GUILD_ID: int = int(os.getenv("TEST_GUILD_ID", 0))
    PROD_GUILD_ID: int = int(os.getenv("PROD_GUILD_ID", 0))

    # Testing Environment IDs
    TEST_SHOWCASE_CHANNEL_ID: int = int(os.getenv("TEST_SHOWCASE_CHANNEL_ID", 0))
    TEST_QUEUE_CHANNEL_ID: int = int(os.getenv("TEST_QUEUE_CHANNEL_ID", 0))
    TEST_ADMIN_ROLE_ID: int = int(os.getenv("TEST_ADMIN_ROLE_ID", 0))
    TEST_ACHIEVEMENT_CHANNEL_ID: int = int(os.getenv("TEST_ACHIEVEMENT_CHANNEL_ID", 0))
    TEST_BRICKOGNIZE_CHANNEL_ID: int = int(os.getenv("TEST_BRICKOGNIZE_CHANNEL_ID", 0))
    TEST_WEBSITE_CONTRIBUTOR_ROLE_ID: int = int(os.getenv("TEST_WEBSITE_CONTRIBUTOR_ROLE_ID", 0))
    TEST_DEAL_ALERTS_CHANNEL_ID: int = int(os.getenv("TEST_DEAL_ALERTS_CHANNEL_ID", 0))
    TEST_DEAL_CURATOR_ROLE_ID: int = int(os.getenv("TEST_DEAL_CURATOR_ROLE_ID", 0))
    TEST_ELEVATED_ROLE_ID: int = int(os.getenv("TEST_ELEVATED_ROLE_ID", 0))
    TEST_ADMIN_CATEGORY_ID: int = int(os.getenv("TEST_ADMIN_CATEGORY_ID", 0))
    TEST_WEBSITE_CATEGORY_ID: int = int(os.getenv("TEST_WEBSITE_CATEGORY_ID", 0))
    TEST_ARCHIVE_CATEGORY_ID: int = int(os.getenv("TEST_ARCHIVE_CATEGORY_ID", 0))
    TEST_VOICE_CATEGORY_ID: int = int(os.getenv("TEST_VOICE_CATEGORY_ID", 0))
    TEST_INACTIVE_ROLE_ID: int = int(os.getenv("TEST_INACTIVE_ROLE_ID", 0))
    TEST_INACTIVE_LOUNGE_CHANNEL_ID: int = int(os.getenv("TEST_INACTIVE_LOUNGE_CHANNEL_ID", 0))
    TEST_AUDIT_THREAD_ID: int = int(os.getenv("TEST_AUDIT_THREAD_ID", 0))

    # Production Environment IDs
    PROD_SHOWCASE_CHANNEL_ID: int = int(os.getenv("PROD_SHOWCASE_CHANNEL_ID", 0))
    PROD_QUEUE_CHANNEL_ID: int = int(os.getenv("PROD_QUEUE_CHANNEL_ID", 0))
    PROD_ADMIN_ROLE_ID: int = int(os.getenv("PROD_ADMIN_ROLE_ID", 0))
    PROD_ACHIEVEMENT_CHANNEL_ID: int = int(os.getenv("PROD_ACHIEVEMENT_CHANNEL_ID", 0))
    PROD_BRICKOGNIZE_CHANNEL_ID: int = int(os.getenv("PROD_BRICKOGNIZE_CHANNEL_ID", 0))
    PROD_WEBSITE_CONTRIBUTOR_ROLE_ID: int = int(os.getenv("PROD_WEBSITE_CONTRIBUTOR_ROLE_ID", 0))
    PROD_DEAL_ALERTS_CHANNEL_ID: int = int(os.getenv("PROD_DEAL_ALERTS_CHANNEL_ID", 0))
    PROD_DEAL_CURATOR_ROLE_ID: int = int(os.getenv("PROD_DEAL_CURATOR_ROLE_ID", 0))
    PROD_ELEVATED_ROLE_ID: int = int(os.getenv("PROD_ELEVATED_ROLE_ID", 0))
    PROD_ADMIN_CATEGORY_ID: int = int(os.getenv("PROD_ADMIN_CATEGORY_ID", 0))
    PROD_WEBSITE_CATEGORY_ID: int = int(os.getenv("PROD_WEBSITE_CATEGORY_ID", 0))
    PROD_ARCHIVE_CATEGORY_ID: int = int(os.getenv("PROD_ARCHIVE_CATEGORY_ID", 0))
    PROD_VOICE_CATEGORY_ID: int = int(os.getenv("PROD_VOICE_CATEGORY_ID", 0))
    PROD_INACTIVE_ROLE_ID: int = int(os.getenv("PROD_INACTIVE_ROLE_ID", 0))
    PROD_INACTIVE_LOUNGE_CHANNEL_ID: int = int(os.getenv("PROD_INACTIVE_LOUNGE_CHANNEL_ID", 0))
    PROD_AUDIT_THREAD_ID: int = int(os.getenv("PROD_AUDIT_THREAD_ID", 0))

    # Social Publishing Triggers
    MOC_APPROVAL_EMOJI_ID: int = int(os.getenv("MOC_APPROVAL_EMOJI_ID", 0))

    # Inactivity Purge Threshold (days)
    INACTIVITY_DAYS_THRESHOLD: int = int(os.getenv("INACTIVITY_DAYS_THRESHOLD", 730))

    # Optional Make.com Webhook Credentials
    MAKE_WEBHOOK_TEXT_URL: str = os.getenv("MAKE_WEBHOOK_TEXT_URL", "")
    MAKE_WEBHOOK_MEDIA_URL: str = os.getenv("MAKE_WEBHOOK_MEDIA_URL", "")
    MAKE_WEBHOOK_URL: str = os.getenv("MAKE_WEBHOOK_URL", "")
    MAKE_WEBHOOK_AUTH_TOKEN: str = os.getenv("MAKE_WEBHOOK_AUTH_TOKEN", "")

    # Optional Bluesky AT Protocol Credentials
    BLUESKY_HANDLE: str = os.getenv("BLUESKY_HANDLE", "")
    BLUESKY_APP_PASSWORD: str = os.getenv("BLUESKY_APP_PASSWORD", "")

    # Optional WordPress REST API Credentials
    WP_SITE_URL: str = os.getenv("WP_SITE_URL", "")
    DISCORD_VANITY_INVITE_URL: str = os.getenv("DISCORD_VANITY_INVITE_URL", "")
    WP_USERNAME: str = os.getenv("WP_USERNAME", "")
    WP_APP_PASSWORD: str = os.getenv("WP_APP_PASSWORD", "")
    WP_NEWS_CATEGORY_ID: int = int(os.getenv("WP_NEWS_CATEGORY_ID", 0))

    # Optional Sender.net v2 API Credentials
    SENDER_API_KEY: str = os.getenv("SENDER_API_KEY", "")
    SENDER_FROM_NAME: str = os.getenv("SENDER_FROM_NAME", "")
    SENDER_FROM_EMAIL: str = os.getenv("SENDER_FROM_EMAIL", "")

    # Optional Meta Graph API Credentials
    META_PAGE_ID: str = os.getenv("META_PAGE_ID", "")
    META_IG_USER_ID: str = os.getenv("META_IG_USER_ID", "")
    META_THREADS_USER_ID: str = os.getenv("META_THREADS_USER_ID", "")
    META_SYSTEM_USER_TOKEN: str = os.getenv("META_SYSTEM_USER_TOKEN", "")
    META_THREADS_ACCESS_TOKEN: str = os.getenv("META_THREADS_ACCESS_TOKEN", "")

    # Rebrickable API v3 Credentials
    REBRICKABLE_API_KEY: str = os.getenv("REBRICKABLE_API_KEY", "")

    # Brickset API v3 Credentials
    BRICKSET_API_KEY: str = os.getenv("BRICKSET_API_KEY", "")
    BRICKSET_API_URL: str = "https://brickset.com/api/v3.asmx"

    # API4Bricks Pricing API Credentials
    API4BRICKS_API_KEY: str = os.getenv("API4BRICKS_API_KEY", "")
    API4BRICKS_BASE_URL: str = os.getenv("API4BRICKS_BASE_URL", "https://api.api4bricks.com")
    DAILY_PRICEGUIDE_LIMIT_PER_USER: int = int(os.getenv("DAILY_PRICEGUIDE_LIMIT_PER_USER", 0))

    # Brickognize Settings
    BRICKOGNIZE_REQUEST_DELAY: float = float(os.getenv("BRICKOGNIZE_REQUEST_DELAY", "0.25"))
    BRICKOGNIZE_MULTI_IMAGE_LIMIT: int = int(os.getenv("BRICKOGNIZE_MULTI_IMAGE_LIMIT", "10"))

    # Google Calendar & Events Integration
    GOOGLE_CALENDAR_ICS_URL: str = os.getenv("GOOGLE_CALENDAR_ICS_URL", "")
    WEBSITE_CALENDAR_GUEST_EMAIL: str = os.getenv("WEBSITE_CALENDAR_GUEST_EMAIL", "")
    TEST_EVENTS_ANNOUNCEMENT_CHANNEL_ID: int = int(os.getenv("TEST_EVENTS_ANNOUNCEMENT_CHANNEL_ID", 0))
    TEST_EVENTS_PING_ROLE_ID: int = int(os.getenv("TEST_EVENTS_PING_ROLE_ID", 0))
    PROD_EVENTS_ANNOUNCEMENT_CHANNEL_ID: int = int(os.getenv("PROD_EVENTS_ANNOUNCEMENT_CHANNEL_ID", 0))
    PROD_EVENTS_PING_ROLE_ID: int = int(os.getenv("PROD_EVENTS_PING_ROLE_ID", 0))

    # Onboarding & Verification Environment IDs
    TEST_UNVERIFIED_ROLE_ID: int = int(os.getenv("TEST_UNVERIFIED_ROLE_ID", 0))
    TEST_MEMBER_ROLE_ID: int = int(os.getenv("TEST_MEMBER_ROLE_ID", 0))
    TEST_ASSOCIATE_ROLE_ID: int = int(os.getenv("TEST_ASSOCIATE_ROLE_ID", 0))
    TEST_LUGBULK_MEMBER_ROLE_ID: int = int(os.getenv("TEST_LUGBULK_MEMBER_ROLE_ID", 0))
    TEST_SIGNUP_CHANNEL_ID: int = int(os.getenv("TEST_SIGNUP_CHANNEL_ID", 0))
    TEST_GENERAL_CHANNEL_ID: int = int(os.getenv("TEST_GENERAL_CHANNEL_ID", 0))

    PROD_UNVERIFIED_ROLE_ID: int = int(os.getenv("PROD_UNVERIFIED_ROLE_ID", 0))
    PROD_NEW_MEMBER_ROLE_ID: int = int(os.getenv("PROD_NEW_MEMBER_ROLE_ID", 0))
    PROD_ASSOCIATE_ROLE_ID: int = int(os.getenv("PROD_ASSOCIATE_ROLE_ID", 0))
    PROD_MEMBER_ROLE_ID: int = int(os.getenv("PROD_MEMBER_ROLE_ID", 0))
    PROD_SIGNUP_CHANNEL_ID: int = int(os.getenv("PROD_SIGNUP_CHANNEL_ID", 0))
    PROD_GENERAL_CHANNEL_ID: int = int(os.getenv("PROD_GENERAL_CHANNEL_ID", 0))

    # Tier Promotion Featured Channel IDs (optional; used if ENABLE_PROGRESSIVE_UNLOCKING=true)
    TEST_TIER2_FEATURED_CHANNEL_ID: int = int(os.getenv("TEST_TIER2_FEATURED_CHANNEL_ID", 0))
    PROD_TIER2_FEATURED_CHANNEL_ID: int = int(os.getenv("PROD_TIER2_FEATURED_CHANNEL_ID", 0))
    TEST_TIER3_FEATURED_CHANNEL_ID: int = int(os.getenv("TEST_TIER3_FEATURED_CHANNEL_ID", 0))
    PROD_TIER3_FEATURED_CHANNEL_ID: int = int(os.getenv("PROD_TIER3_FEATURED_CHANNEL_ID", 0))

    # Optional Special Invite Code Labels (JSON object: '{"code": "Label"}')
    SPECIAL_INVITE_NAMES_RAW: str = os.getenv("SPECIAL_INVITE_NAMES_JSON", "{}")

    BRICKOGNIZE_TOS_URL: str = "https://brickognize.com/terms-of-service"
    BRICKOGNIZE_TOS_TEXT: str = (
        "Uploaded content\n"
        "Posting in the #brickognize channel uploads your content to the brickognize website. By uploading an image you accept that:\n"
        "- You are legally allowed to do so and you are not infringing any statutory provisions or third-party rights\n"
        "- You grant brickognize a non-exclusive, worldwide, fully paid-up and royalty-free, irrevocable, perpetual, sub-licensable and transferable license to use, access, store, reproduce, modify, distribute, publish, process into derivative works, train machine learning models, or otherwise exploit such content"
    )

    @classmethod
    def get_timezone(cls) -> ZoneInfo:
        try:
            return ZoneInfo(cls.LUG_TIMEZONE)
        except Exception:
            logger.warning(f"Invalid LUG_TIMEZONE '{cls.LUG_TIMEZONE}'; falling back to America/New_York.")
            return ZoneInfo("America/New_York")

    @classmethod
    def get_special_invite_names(cls) -> dict:
        try:
            data = json.loads(cls.SPECIAL_INVITE_NAMES_RAW or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @classmethod
    def is_testing(cls) -> bool:
        return cls.ENVIRONMENT == "testing"

    @classmethod
    def is_owner(cls, user, guild=None) -> bool:
        """Checks if a user is the configured bot owner or the Discord guild owner."""
        if not user:
            return False
        if cls.OWNER_DISCORD_ID > 0 and user.id == cls.OWNER_DISCORD_ID:
            return True
        if guild and guild.owner_id and user.id == guild.owner_id:
            return True
        return False

    @classmethod
    def is_guild_allowed(cls, guild_id: int) -> bool:
        if cls.is_testing():
            return guild_id == cls.TEST_GUILD_ID
        return True

    @classmethod
    def is_feature_enabled(cls, feature_name: str, guild_id: int = None) -> bool:
        """
        Evaluates guild-scoped and environment feature flags:
        - If ENABLE_<FEATURE_NAME>=true: True for all guilds.
        - If ENABLE_TEST_<FEATURE_NAME>=true and guild matches TEST_GUILD_ID: True.
        - If ENABLE_PROD_<FEATURE_NAME>=true and guild matches PROD_GUILD_ID: True.
        - Fallback: checks PROD_FEATURE_<FEATURE_NAME>=true.
        """
        feature_upper = feature_name.upper()
        if os.getenv(f"ENABLE_{feature_upper}", "false").lower() == "true":
            return True

        if guild_id:
            if guild_id == cls.TEST_GUILD_ID and os.getenv(f"ENABLE_TEST_{feature_upper}", "false").lower() == "true":
                return True
            if guild_id == cls.PROD_GUILD_ID and os.getenv(f"ENABLE_PROD_{feature_upper}", "false").lower() == "true":
                return True

        return os.getenv(f"PROD_FEATURE_{feature_upper}", "false").lower() == "true"

    @classmethod
    def is_brickognize_tos_gating_enabled(cls, guild_id: int = None) -> bool:
        if cls.is_testing():
            return os.getenv("ENABLE_TEST_BRICKOGNIZE_TOS_GATING", "true").lower() == "true"
        if guild_id:
            if guild_id == cls.TEST_GUILD_ID:
                return os.getenv("ENABLE_TEST_BRICKOGNIZE_TOS_GATING", "true").lower() == "true"
            if guild_id == cls.PROD_GUILD_ID:
                return os.getenv("ENABLE_PROD_BRICKOGNIZE_TOS_GATING", "true").lower() == "true"
        return os.getenv("ENABLE_BRICKOGNIZE_TOS_GATING", "true").lower() == "true"

    @classmethod
    def get_showcase_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_SHOWCASE_CHANNEL_ID
        return cls.PROD_SHOWCASE_CHANNEL_ID

    @classmethod
    def get_queue_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_QUEUE_CHANNEL_ID
        return cls.PROD_QUEUE_CHANNEL_ID

    @classmethod
    def get_admin_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_ADMIN_ROLE_ID
        return cls.PROD_ADMIN_ROLE_ID

    @classmethod
    def get_achievement_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_ACHIEVEMENT_CHANNEL_ID
        return cls.PROD_ACHIEVEMENT_CHANNEL_ID

    @classmethod
    def get_brickognize_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_BRICKOGNIZE_CHANNEL_ID
        return cls.PROD_BRICKOGNIZE_CHANNEL_ID

    @classmethod
    def get_website_contributor_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_WEBSITE_CONTRIBUTOR_ROLE_ID
        return cls.PROD_WEBSITE_CONTRIBUTOR_ROLE_ID

    @classmethod
    def get_deal_alerts_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_DEAL_ALERTS_CHANNEL_ID
        return cls.PROD_DEAL_ALERTS_CHANNEL_ID

    @classmethod
    def get_deal_curator_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_DEAL_CURATOR_ROLE_ID
        return cls.PROD_DEAL_CURATOR_ROLE_ID

    @classmethod
    def get_events_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_EVENTS_ANNOUNCEMENT_CHANNEL_ID
        return cls.PROD_EVENTS_ANNOUNCEMENT_CHANNEL_ID

    @classmethod
    def get_events_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_EVENTS_PING_ROLE_ID
        return cls.PROD_EVENTS_PING_ROLE_ID

    @classmethod
    def get_elevated_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_ELEVATED_ROLE_ID
        return cls.PROD_ELEVATED_ROLE_ID

    @classmethod
    def get_inactive_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_INACTIVE_ROLE_ID
        return cls.PROD_INACTIVE_ROLE_ID

    @classmethod
    def get_inactive_lounge_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_INACTIVE_LOUNGE_CHANNEL_ID
        return cls.PROD_INACTIVE_LOUNGE_CHANNEL_ID

    @classmethod
    def get_admin_category_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_ADMIN_CATEGORY_ID
        return cls.PROD_ADMIN_CATEGORY_ID

    @classmethod
    def get_website_category_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_WEBSITE_CATEGORY_ID
        return cls.PROD_WEBSITE_CATEGORY_ID

    @classmethod
    def get_archive_category_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_ARCHIVE_CATEGORY_ID
        return cls.PROD_ARCHIVE_CATEGORY_ID

    @classmethod
    def get_voice_category_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_VOICE_CATEGORY_ID
        return cls.PROD_VOICE_CATEGORY_ID

    @classmethod
    def get_signup_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_SIGNUP_CHANNEL_ID
        return cls.PROD_SIGNUP_CHANNEL_ID

    @classmethod
    def get_general_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_GENERAL_CHANNEL_ID
        return cls.PROD_GENERAL_CHANNEL_ID

    @classmethod
    def get_unverified_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_UNVERIFIED_ROLE_ID
        return cls.PROD_UNVERIFIED_ROLE_ID

    @classmethod
    def get_tier1_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_MEMBER_ROLE_ID
        return cls.PROD_NEW_MEMBER_ROLE_ID if cls.PROD_NEW_MEMBER_ROLE_ID > 0 else cls.PROD_MEMBER_ROLE_ID

    @classmethod
    def get_member_role_id(cls, guild_id: int = None) -> int:
        return cls.get_tier1_role_id(guild_id)

    @classmethod
    def get_tier2_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_ASSOCIATE_ROLE_ID
        return cls.PROD_ASSOCIATE_ROLE_ID

    @classmethod
    def get_associate_role_id(cls, guild_id: int = None) -> int:
        return cls.get_tier2_role_id(guild_id)

    @classmethod
    def get_tier3_role_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_LUGBULK_MEMBER_ROLE_ID
        return cls.PROD_MEMBER_ROLE_ID

    @classmethod
    def get_tier2_featured_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_TIER2_FEATURED_CHANNEL_ID
        return cls.PROD_TIER2_FEATURED_CHANNEL_ID

    @classmethod
    def get_tier3_featured_channel_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_TIER3_FEATURED_CHANNEL_ID
        return cls.PROD_TIER3_FEATURED_CHANNEL_ID

    @classmethod
    def get_audit_thread_id(cls, guild_id: int = None) -> int:
        if cls.is_testing() or (guild_id and guild_id == cls.TEST_GUILD_ID):
            return cls.TEST_AUDIT_THREAD_ID
        return cls.PROD_AUDIT_THREAD_ID

    # Backwards compatibility class properties
    SHOWCASE_CHANNEL_ID = property(lambda self: Config.get_showcase_channel_id())
    QUEUE_CHANNEL_ID = property(lambda self: Config.get_queue_channel_id())
    ADMIN_ROLE_ID = property(lambda self: Config.get_admin_role_id())


logger.info(f"Configuration loaded. LUG: '{Config.LUG_NAME}' | Mode: '{Config.ENVIRONMENT.upper()}' | Test Guild: {Config.TEST_GUILD_ID}")
