import sqlite3
import logging
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from typing import Dict, Any, Optional, List

logger = logging.getLogger("RVIS_Database")
DB_PATH = "bot_data.db"

@contextmanager
def get_db():
    """Context manager for thread-safe SQLite connection handling."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Database transaction error: {e}")
        raise e
    finally:
        conn.close()

def init_db():
    """Initializes SQLite database tables and schema indexes."""
    with get_db() as conn:
        cursor = conn.cursor()
        
        # 1. User Statistics Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_stats (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                message_count INTEGER DEFAULT 0,
                reactions_added INTEGER DEFAULT 0,
                reactions_received INTEGER DEFAULT 0,
                attachments_sent INTEGER DEFAULT 0,
                voice_seconds INTEGER DEFAULT 0,
                brickognize_uses INTEGER DEFAULT 0,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, user_id)
            )
        """)

        # Migration: ensure brickognize_uses column exists on pre-existing tables
        cursor.execute("PRAGMA table_info(user_stats)")
        columns = [row["name"] if isinstance(row, sqlite3.Row) else row[1] for row in cursor.fetchall()]
        if "brickognize_uses" not in columns:
            cursor.execute("ALTER TABLE user_stats ADD COLUMN brickognize_uses INTEGER DEFAULT 0")

        # 2. Achievement Registry Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS achievements (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                metric TEXT NOT NULL,
                threshold INTEGER NOT NULL,
                role_id INTEGER
            )
        """)
        
        # 3. Awarded Roles Audit Table (prevents duplicate role sync attempts)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS awarded_roles (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                achievement_id TEXT NOT NULL,
                awarded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, user_id, achievement_id)
            )
        """)

        # 4. Approved Posts Audit Table (prevents duplicate webhook dispatches)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS approved_posts (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                approved_by INTEGER NOT NULL,
                approved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 5. Website Digest Queue Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS website_digest_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                category TEXT NOT NULL DEFAULT 'MOC',
                source TEXT NOT NULL DEFAULT 'newpost',
                author_name TEXT NOT NULL,
                caption TEXT,
                link_url TEXT,
                image_url TEXT,
                queued_by INTEGER NOT NULL,
                queued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_published INTEGER DEFAULT 0,
                published_at TIMESTAMP,
                wp_post_id INTEGER,
                hashtags TEXT
            )
        """)

        # Migration: ensure hashtags column exists for existing DB tables
        cursor.execute("PRAGMA table_info(website_digest_queue)")
        cols = [row[1] for row in cursor.fetchall()]
        if "hashtags" not in cols:
            cursor.execute("ALTER TABLE website_digest_queue ADD COLUMN hashtags TEXT")
        
        # 6. Event Reminders Audit Table (prevents duplicate reminder pings)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS event_reminders_sent (
                event_id INTEGER NOT NULL,
                reminder_tier TEXT NOT NULL,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (event_id, reminder_tier)
            )
        """)

        # 7. Daily Price Guide Usage Tracking Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_priceguide_usage (
                user_id INTEGER NOT NULL,
                usage_date TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, usage_date)
            )
        """)

        # 8. Bot Managed Roles Tracking Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bot_managed_roles (
                guild_id INTEGER NOT NULL,
                role_key TEXT NOT NULL,
                role_id INTEGER NOT NULL,
                role_name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, role_key)
            )
        """)

        # 9. Member Verifications Tracking Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS member_verifications (
                user_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                verified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 10. Rules Message Tracking Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rules_message_tracking (
                guild_id INTEGER PRIMARY KEY,
                message_id INTEGER NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 11. Brickognize TOS Agreements Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS brickognize_tos_agreements (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, user_id)
            )
        """)

        # 12. Social Media TOS Agreements Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS social_media_tos_agreements (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'AGREED',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, user_id)
            )
        """)

        # 13. Pending Social Posts Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS pending_social_posts (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                creator_id INTEGER NOT NULL,
                title TEXT,
                caption TEXT,
                hashtags TEXT,
                link_url TEXT,
                image_urls TEXT,
                category TEXT,
                destinations TEXT,
                approved_summary TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 11. Member Invites Tracking Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS member_invites (
                user_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                inviter_id INTEGER,
                inviter_name TEXT,
                channel_name TEXT,
                invite_code TEXT,
                uses_count INTEGER DEFAULT 1,
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 8. Price Guide 2-Day Cache Table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS priceguide_cache (
                item_id TEXT NOT NULL,
                color_id TEXT NOT NULL,
                item_type TEXT NOT NULL,
                past_6mo_new TEXT,
                past_6mo_used TEXT,
                current_new TEXT,
                current_used TEXT,
                wtd_median_new TEXT,
                wtd_median_used TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (item_id, color_id, item_type)
            )
        """)

        # Migration: ensure wtd_median columns exist on pre-existing priceguide_cache tables
        cursor.execute("PRAGMA table_info(priceguide_cache)")
        pg_cols = [row["name"] if isinstance(row, sqlite3.Row) else row[1] for row in cursor.fetchall()]
        if "wtd_median_new" not in pg_cols:
            cursor.execute("ALTER TABLE priceguide_cache ADD COLUMN wtd_median_new TEXT")
        if "wtd_median_used" not in pg_cols:
            cursor.execute("ALTER TABLE priceguide_cache ADD COLUMN wtd_median_used TEXT")
        if "sold_median_label" not in pg_cols:
            cursor.execute("ALTER TABLE priceguide_cache ADD COLUMN sold_median_label TEXT")
            # Legacy rows predate the label column; their semantics are unknown.
            cursor.execute("DELETE FROM priceguide_cache")

        # 14. Minifig ID Cross-Reference Table (Catalog ID to Rebrickable)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS minifig_id_crossref (
                catalog_id TEXT PRIMARY KEY,
                rebrickable_fig_num TEXT NOT NULL,
                minifig_name TEXT,
                theme TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        logger.info("SQLite database tables initialized successfully.")

# --- DATA ACCESS HELPERS ---

def is_event_reminder_sent(event_id: Any, reminder_tier: str) -> bool:
    """Checks if a specific reminder tier (1week, 1day, 2hours) has already been sent for an event key or ID."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM event_reminders_sent WHERE event_id = ? AND reminder_tier = ?
        """, (str(event_id), reminder_tier))
        return cursor.fetchone() is not None

def mark_event_reminder_sent(event_id: Any, reminder_tier: str):
    """Records a sent event reminder tier in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO event_reminders_sent (event_id, reminder_tier)
            VALUES (?, ?)
        """, (str(event_id), reminder_tier))


def record_message(guild_id: int, user_id: int, attachment_count: int = 0):
    """Atomically increments message count and attachment count for a user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_stats (guild_id, user_id, message_count, attachments_sent, last_seen)
            VALUES (?, ?, 1, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                message_count = message_count + 1,
                attachments_sent = attachments_sent + ?,
                last_seen = CURRENT_TIMESTAMP
        """, (guild_id, user_id, attachment_count, attachment_count))

def record_reaction_added(guild_id: int, user_id: int):
    """Atomically increments reactions added by user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_stats (guild_id, user_id, reactions_added, last_seen)
            VALUES (?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                reactions_added = reactions_added + 1,
                last_seen = CURRENT_TIMESTAMP
        """, (guild_id, user_id))

def record_reaction_received(guild_id: int, author_id: int, count: int = 1):
    """Atomically increments reactions received on author's post."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_stats (guild_id, user_id, reactions_received, last_seen)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                reactions_received = reactions_received + ?,
                last_seen = CURRENT_TIMESTAMP
        """, (guild_id, author_id, count, count))

def add_voice_seconds(guild_id: int, user_id: int, seconds: int):
    """Adds voice activity seconds for a user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_stats (guild_id, user_id, voice_seconds, last_seen)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                voice_seconds = voice_seconds + ?,
                last_seen = CURRENT_TIMESTAMP
        """, (guild_id, user_id, seconds, seconds))

def record_brickognize_use(guild_id: int, user_id: int):
    """Atomically increments brickognize usage count for a user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_stats (guild_id, user_id, brickognize_uses, last_seen)
            VALUES (?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                brickognize_uses = brickognize_uses + 1,
                last_seen = CURRENT_TIMESTAMP
        """, (guild_id, user_id))

def get_user_stats(guild_id: int, user_id: int) -> Optional[Dict[str, Any]]:
    """Retrieves full stats dictionary for a specific user in a guild."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM user_stats WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))
        row = cursor.fetchone()
        return dict(row) if row else None

def is_role_awarded(guild_id: int, user_id: int, achievement_id: str) -> bool:
    """Checks if an achievement role has already been recorded in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM awarded_roles 
            WHERE guild_id = ? AND user_id = ? AND achievement_id = ?
        """, (guild_id, user_id, achievement_id))
        return cursor.fetchone() is not None

def mark_role_awarded(guild_id: int, user_id: int, achievement_id: str):
    """Records an awarded achievement role in the audit table."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO awarded_roles (guild_id, user_id, achievement_id)
            VALUES (?, ?, ?)
        """, (guild_id, user_id, achievement_id))

def reset_user_stats(guild_id: int, user_id: int):
    """Deletes user achievement, engagement, verification, invite, and priceguide records from SQLite for a test user."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM user_stats WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        cursor.execute("DELETE FROM awarded_roles WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        cursor.execute("DELETE FROM member_verifications WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        cursor.execute("DELETE FROM member_invites WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        cursor.execute("DELETE FROM user_priceguide_usage WHERE user_id = ?", (user_id,))
        logger.info(f"[{guild_id}] Reset statistics and records for user {user_id} in SQLite database")

def is_post_approved(message_id: int) -> bool:
    """Checks if a message ID has already been approved for social media cross-posting."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM approved_posts WHERE message_id = ?
        """, (message_id,))
        return cursor.fetchone() is not None

def mark_post_approved(message_id: int, guild_id: int, approved_by: int):
    """Records an approved message ID in SQLite to prevent duplicate webhook dispatches."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO approved_posts (message_id, guild_id, approved_by)
            VALUES (?, ?, ?)
        """, (message_id, guild_id, approved_by))

def queue_for_website(guild_id: int, category: str, source: str, author_name: str, caption: str, link_url: str, image_url: str, queued_by: int, hashtags: str = ""):
    """Inserts an item into the website digest queue in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO website_digest_queue (guild_id, category, source, author_name, caption, link_url, image_url, queued_by, hashtags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (guild_id, category, source, author_name, caption, link_url, image_url, queued_by, hashtags))

def get_pending_website_digest_items(guild_id: int) -> List[Dict[str, Any]]:
    """Retrieves all pending (unpublished) items in the website digest queue for a guild."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM website_digest_queue
            WHERE guild_id = ? AND is_published = 0
            ORDER BY id ASC
        """, (guild_id,))
        rows = cursor.fetchall()
        return [dict(row) for row in rows]

def mark_website_digest_published(guild_id: int, item_ids: List[int], wp_post_id: int):
    """Marks a list of website digest item IDs as published."""
    if not item_ids:
        return
    with get_db() as conn:
        cursor = conn.cursor()
        placeholders = ",".join("?" for _ in item_ids)
        cursor.execute(f"""
            UPDATE website_digest_queue
            SET is_published = 1, published_at = CURRENT_TIMESTAMP, wp_post_id = ?
            WHERE guild_id = ? AND id IN ({placeholders})
        """, [wp_post_id, guild_id] + list(item_ids))

def can_user_fetch_priceguide(user_id: int) -> bool:
    """
    Checks if a user is allowed to fetch Price Guide data today (UTC).
    Configured OWNER_DISCORD_ID is exempt and always returns True.
    Other users are allowed up to Config.DAILY_PRICEGUIDE_LIMIT_PER_USER calls/day.
    """
    from config import Config
    if user_id == Config.OWNER_DISCORD_ID:
        return True

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT count FROM user_priceguide_usage
            WHERE user_id = ? AND usage_date = ?
        """, (user_id, today_str))
        row = cursor.fetchone()
        if row:
            return row["count"] < Config.DAILY_PRICEGUIDE_LIMIT_PER_USER
        return True

def increment_user_priceguide_usage(user_id: int):
    """
    Increments the daily Price Guide usage count for a user for today (UTC).
    Exempts owner ID from usage incrementing.
    """
    from config import Config
    if user_id == Config.OWNER_DISCORD_ID:
        return

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_priceguide_usage (user_id, usage_date, count)
            VALUES (?, ?, 1)
            ON CONFLICT(user_id, usage_date) DO UPDATE SET count = count + 1
        """, (user_id, today_str))

def get_cached_priceguide(item_id: str, color_id: str, item_type: str = "part", max_age_days: int = 2) -> Optional[Dict[str, str]]:
    """
    Retrieves cached Price Guide data if updated within max_age_days (default 2 days / 48 hours).
    Returns None if cache entry is missing or older than max_age_days.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT past_6mo_new, past_6mo_used, current_new, current_used, wtd_median_new, wtd_median_used, sold_median_label, updated_at
            FROM priceguide_cache
            WHERE item_id = ? AND color_id = ? AND item_type = ?
        """, (str(item_id), str(color_id), item_type.lower()))
        row = cursor.fetchone()
        if not row:
            return None

        try:
            updated_str = row["updated_at"]
            if "." in updated_str:
                updated_str = updated_str.split(".")[0]
            updated_dt = datetime.strptime(updated_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            now_utc = datetime.now(timezone.utc)
            if (now_utc - updated_dt) <= timedelta(days=max_age_days):
                return {
                    "past_6mo_new": row["past_6mo_new"],
                    "past_6mo_used": row["past_6mo_used"],
                    "current_new": row["current_new"],
                    "current_used": row["current_used"],
                    "wtd_median_new": row["wtd_median_new"] if "wtd_median_new" in row.keys() and row["wtd_median_new"] else "N/A",
                    "wtd_median_used": row["wtd_median_used"] if "wtd_median_used" in row.keys() and row["wtd_median_used"] else "N/A",
                    "sold_median_label": row["sold_median_label"] or "Median"
                }
        except Exception as e:
            logger.warning(f"Error parsing cache updated_at timestamp '{row['updated_at']}': {e}")
        return None

def save_cached_priceguide(item_id: str, color_id: str, item_type: str, price_data: Dict[str, str]):
    """
    Stores or updates Price Guide data in SQLite cache with current UTC timestamp.
    """
    if not price_data or price_data.get("partial_warning"):
        return  # never cache partial results so the next lookup retries
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO priceguide_cache (item_id, color_id, item_type, past_6mo_new, past_6mo_used, current_new, current_used, wtd_median_new, wtd_median_used, sold_median_label, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id, color_id, item_type) DO UPDATE SET
                past_6mo_new = excluded.past_6mo_new,
                past_6mo_used = excluded.past_6mo_used,
                current_new = excluded.current_new,
                current_used = excluded.current_used,
                wtd_median_new = excluded.wtd_median_new,
                wtd_median_used = excluded.wtd_median_used,
                sold_median_label = excluded.sold_median_label,
                updated_at = excluded.updated_at
        """, (
            str(item_id),
            str(color_id),
            item_type.lower(),
            price_data.get("past_6mo_new", "N/A"),
            price_data.get("past_6mo_used", "N/A"),
            price_data.get("current_new", "N/A"),
            price_data.get("current_used", "N/A"),
            price_data.get("wtd_median_new", "N/A"),
            price_data.get("wtd_median_used", "N/A"),
            price_data.get("sold_median_label", "Median"),
            now_str
        ))

def get_cached_minifig_crossref(catalog_id: str) -> Optional[str]:
    """Retrieves the cached Rebrickable fig-###### ID for a catalog minifig ID."""
    if not catalog_id:
        return None
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT rebrickable_fig_num FROM minifig_id_crossref WHERE LOWER(catalog_id) = LOWER(?)", (catalog_id.strip(),))
        row = cursor.fetchone()
        return row["rebrickable_fig_num"] if row else None

def save_cached_minifig_crossref(catalog_id: str, rebrickable_fig_num: str, minifig_name: str = None, theme: str = None):
    """Caches a confirmed mapping from catalog minifig ID to Rebrickable fig-###### ID."""
    if not catalog_id or not rebrickable_fig_num:
        return
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO minifig_id_crossref (catalog_id, rebrickable_fig_num, minifig_name, theme, created_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(catalog_id) DO UPDATE SET
                rebrickable_fig_num = excluded.rebrickable_fig_num,
                minifig_name = COALESCE(excluded.minifig_name, minifig_id_crossref.minifig_name),
                theme = COALESCE(excluded.theme, minifig_id_crossref.theme)
        """, (catalog_id.strip(), rebrickable_fig_num.strip(), minifig_name, theme))

def get_managed_role_id(guild_id: int, role_key: str) -> Optional[int]:
    """Retrieves the Discord role ID for a bot-managed role key in a guild."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT role_id FROM bot_managed_roles
            WHERE guild_id = ? AND role_key = ?
        """, (guild_id, role_key))
        row = cursor.fetchone()
        return row["role_id"] if row else None

def register_managed_role(guild_id: int, role_key: str, role_id: int, role_name: str):
    """Registers or updates a bot-managed role ID in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO bot_managed_roles (guild_id, role_key, role_id, role_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id, role_key) DO UPDATE SET
                role_id = excluded.role_id,
                role_name = excluded.role_name
        """, (guild_id, role_key, role_id, role_name))

def record_member_verification(guild_id: int, user_id: int):
    """Records a member's rules verification timestamp in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO member_verifications (user_id, guild_id, verified_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        """, (user_id, guild_id))

def is_member_verified(guild_id: int, user_id: int) -> bool:
    """Checks if a member has already completed rules verification in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 1 FROM member_verifications
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))
        return cursor.fetchone() is not None

def save_rules_message_id(guild_id: int, message_id: int):
    """Saves the tracked Rules message ID for a guild."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO rules_message_tracking (guild_id, message_id, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id) DO UPDATE SET
                message_id = excluded.message_id,
                updated_at = excluded.updated_at
        """, (guild_id, message_id))

def get_rules_message_id(guild_id: int) -> Optional[int]:
    """Retrieves the tracked Rules message ID for a guild."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT message_id FROM rules_message_tracking
            WHERE guild_id = ?
        """, (guild_id,))
        row = cursor.fetchone()
        return row["message_id"] if row else None

def save_member_invite(guild_id: int, user_id: int, inviter_id: Optional[int], inviter_name: Optional[str], channel_name: Optional[str], invite_code: Optional[str], uses_count: int = 1):
    """Saves or updates member invite tracking details in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO member_invites (guild_id, user_id, inviter_id, inviter_name, channel_name, invite_code, uses_count, joined_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                guild_id = excluded.guild_id,
                inviter_id = excluded.inviter_id,
                inviter_name = excluded.inviter_name,
                channel_name = excluded.channel_name,
                invite_code = excluded.invite_code,
                uses_count = excluded.uses_count,
                joined_at = excluded.joined_at
        """, (guild_id, user_id, inviter_id, inviter_name, channel_name, invite_code, uses_count))

def get_member_invite(guild_id: int, user_id: int) -> Optional[dict]:
    """Retrieves member invite tracking details from SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT inviter_id, inviter_name, channel_name, invite_code, uses_count, joined_at
            FROM member_invites
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))
        row = cursor.fetchone()
        return dict(row) if row else None

def get_brickognize_tos_status(guild_id: int, user_id: int) -> Optional[str]:
    """Retrieves the user's Brickognize TOS status ('AGREED', 'OPTED_OUT', 'VIEW_ONLY', or None)."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT status FROM brickognize_tos_agreements
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))
        row = cursor.fetchone()
        return row["status"] if row else None

def set_brickognize_tos_status(guild_id: int, user_id: int, status: str):
    """Saves or updates a user's Brickognize TOS agreement status in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO brickognize_tos_agreements (guild_id, user_id, status, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at
        """, (guild_id, user_id, status))

def get_social_media_tos_status(guild_id: int, user_id: int) -> Optional[str]:
    """Retrieves the user's Social Media TOS agreement status ('AGREED' or None)."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT status FROM social_media_tos_agreements
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))
        row = cursor.fetchone()
        return row["status"] if row else None

def set_social_media_tos_status(guild_id: int, user_id: int, status: str = "AGREED"):
    """Saves or updates a user's Social Media TOS agreement status in SQLite."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO social_media_tos_agreements (guild_id, user_id, status, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at
        """, (guild_id, user_id, status))


import json

def save_pending_social_post(message_id: int, guild_id: int, creator_id: int, title: str, caption: str, hashtags: str, link_url: str, image_urls: list, category: str, destinations: dict, approved_summary: Optional[str]):
    """Saves a pending social post draft to the database."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO pending_social_posts (
                message_id, guild_id, creator_id, title, caption, hashtags, link_url, image_urls, category, destinations, approved_summary
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(message_id) DO UPDATE SET
                title = excluded.title,
                caption = excluded.caption,
                hashtags = excluded.hashtags,
                link_url = excluded.link_url,
                image_urls = excluded.image_urls,
                category = excluded.category,
                destinations = excluded.destinations,
                approved_summary = excluded.approved_summary
        """, (
            message_id, guild_id, creator_id, title, caption, hashtags, link_url, 
            json.dumps(image_urls) if image_urls else "[]", 
            category, 
            json.dumps(destinations) if destinations else "{}", 
            approved_summary
        ))

def get_pending_social_post(message_id: int) -> Optional[Dict[str, Any]]:
    """Retrieves a pending social post draft from the database."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM pending_social_posts WHERE message_id = ?", (message_id,))
        row = cursor.fetchone()
        if not row:
            return None
        
        result = dict(row)
        try:
            result['image_urls'] = json.loads(result['image_urls']) if result['image_urls'] else []
        except Exception:
            result['image_urls'] = []
            
        try:
            result['destinations'] = json.loads(result['destinations']) if result['destinations'] else {}
        except Exception:
            result['destinations'] = {}
            
        return result

def delete_pending_social_post(message_id: int):
    """Deletes a pending social post draft from the database."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM pending_social_posts WHERE message_id = ?", (message_id,))
