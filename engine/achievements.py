import discord
import logging
from dataclasses import dataclass
from typing import Callable, List, Optional, Dict, Any
from database import is_role_awarded, mark_role_awarded
from utils.role_manager import get_or_create_managed_role

from config import Config

logger = logging.getLogger("RVIS_AchievementEngine")

@dataclass
class Achievement:
    id: str
    name: str
    description: str
    metric: str
    threshold: int
    test_threshold: Optional[int]
    role_name: str
    role_color: discord.Color

    def get_threshold(self) -> int:
        if Config.is_testing() and self.test_threshold is not None:
            return self.test_threshold
        return self.threshold

    def get_description(self) -> str:
        if Config.is_testing() and self.test_threshold is not None:
            return f"{self.description} (Test threshold: {self.test_threshold})"
        return self.description

# Registry list holding all active achievements
ACHIEVEMENT_REGISTRY: List[Achievement] = []

def register_achievement(achievement: Achievement):
    """Decorator / Registration function to add an achievement to the engine."""
    ACHIEVEMENT_REGISTRY.append(achievement)
    threshold_str = f"Test: {achievement.test_threshold} | Prod: {achievement.threshold}" if achievement.test_threshold else f"{achievement.threshold}"
    logger.info(f"Registered Achievement: '{achievement.name}' (Metric: {achievement.metric} >= {threshold_str})")

# --- DEFAULT ACHIEVEMENTS ---

register_achievement(Achievement(
    id="trading_post_50",
    name="Trading Post Access",
    description="Sent 50+ messages in the server.",
    metric="message_count",
    threshold=50,
    test_threshold=3,
    role_name="TradingPost",
    role_color=discord.Color.green()
))

# register_achievement(Achievement(
#     id="active_contributor_500",
#     name="Active Contributor",
#     description="Sent 500+ messages in the server.",
#     metric="message_count",
#     threshold=500,
#     test_threshold=10,
#     role_name="Active Contributor",
#     role_color=discord.Color.blue()
# ))

register_achievement(Achievement(
    id="master_builder_10",
    name="Master Builder",
    description="Shared 10+ MOC photos or attachments.",
    metric="attachments_sent",
    threshold=10,
    test_threshold=2,
    role_name="Master Builder",
    role_color=discord.Color.gold()
))

register_achievement(Achievement(
    id="community_favorite_50",
    name="Community Favorite",
    description="Received 50+ reactions on posted messages.",
    metric="reactions_received",
    threshold=50,
    test_threshold=3,
    role_name="Community Favorite",
    role_color=discord.Color.purple()
))

register_achievement(Achievement(
    id="part_lookup_master_10",
    name="PART LOOKUP MASTER!",
    description="Identified 10+ LEGO parts using Brickognize.",
    metric="brickognize_uses",
    threshold=10,
    test_threshold=2,
    role_name="PART LOOKUP MASTER!",
    role_color=discord.Color.teal()
))

register_achievement(Achievement(
    id="anniversary_1yr",
    name="1 Year Club",
    description=f"Celebrating 1+ year of active membership in {Config.LUG_NAME}.",
    metric="anniversary_years",
    threshold=1,
    test_threshold=1,
    role_name="1 Year Club",
    role_color=discord.Color.green()
))

register_achievement(Achievement(
    id="anniversary_5yr",
    name="5 Year Member",
    description=f"Celebrating 5+ years of active membership in {Config.LUG_NAME}.",
    metric="anniversary_years",
    threshold=5,
    test_threshold=5,
    role_name="5 Year Member",
    role_color=discord.Color.purple()
))

register_achievement(Achievement(
    id="anniversary_10yr",
    name="10 Year Veteran",
    description=f"Celebrating 10+ years of active membership in {Config.LUG_NAME}.",
    metric="anniversary_years",
    threshold=10,
    test_threshold=10,
    role_name="10 Year Veteran",
    role_color=discord.Color.gold()
))

async def evaluate_user_achievements(guild: discord.Guild, member: discord.Member, stats: Dict[str, Any]) -> List[Achievement]:
    """
    Evaluates user statistics against all registered achievements.
    Auto-creates missing roles, awards new roles, and prevents duplicate attempts.
    Returns a list of newly unlocked Achievement objects for webhook notifications.
    """
    unlocked_now: List[Achievement] = []

    for ach in ACHIEVEMENT_REGISTRY:
        current_value = stats.get(ach.metric, 0)
        required_threshold = ach.get_threshold()
        
        # 1. Condition check
        if current_value < required_threshold:
            continue

        # 2. Duplicate audit check in SQLite
        if is_role_awarded(guild.id, member.id, ach.id):
            continue

        # 3. Check / Auto-create role in Discord
        role = await get_or_create_managed_role(guild, ach.id, ach.role_name, ach.role_color)
        if not role:
            continue

        # 4. Assign role if member does not have it
        if role not in member.roles:
            try:
                await member.add_roles(role, reason=f"Unlocked Achievement: {ach.name}")
                logger.info(f"[{guild.name}] Awarded role '{ach.role_name}' to {member.display_name}")
            except Exception as e:
                logger.error(f"[{guild.name}] Failed to assign role '{ach.role_name}' to {member.display_name}: {e}")
                continue

        # 5. Record achievement in SQLite database
        mark_role_awarded(guild.id, member.id, ach.id)
        unlocked_now.append(ach)

    return unlocked_now
