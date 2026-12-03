import discord
import logging
import asyncio
import aiohttp
import re
import html
from datetime import datetime, timezone, timedelta
from discord.ext import commands
from typing import Optional, List, Dict, Any
from urllib.parse import quote

from config import Config
import database
from router.sender_publisher import SenderPublisher
from router.wordpress_publisher import WordPressPublisher


logger = logging.getLogger("RVIS_NewsletterCog")

import json
import os

def load_build_challenges() -> Dict[str, Dict[str, str]]:
    """Loads optional monthly build challenges from build_challenges.json."""
    challenges_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "build_challenges.json")
    if os.path.exists(challenges_path):
        try:
            with open(challenges_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception as e:
            logger.warning(f"Could not load build_challenges.json: {e}")
    return {}

BUILD_CHALLENGES = load_build_challenges()

def format_utc(dt: datetime) -> str:
    """Formats datetime object into UTC string format required for calendar links (YYYYMMDDTHHMMSSZ)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")

def generate_add_to_calendar_links(title: str, start: datetime, end: datetime, location: str, description: str) -> Dict[str, str]:
    """Builds Add-to-Calendar URLs for Google, Outlook, and Apple iCal."""
    gcal_dates = f"{format_utc(start)}/{format_utc(end)}"
    google_url = (
        f"https://calendar.google.com/calendar/render?action=TEMPLATE"
        f"&text={quote(title)}&dates={gcal_dates}"
        f"&details={quote(description)}&location={quote(location)}"
    )
    outlook_url = (
        f"https://outlook.live.com/calendar/0/deeplink/compose?path=%2Fcalendar%2Faction%2Fcompose"
        f"&rru=addevent&subject={quote(title)}"
        f"&startdt={start.isoformat()}&enddt={end.isoformat()}"
        f"&location={quote(location)}&body={quote(description)}"
    )
    apple_url = Config.GOOGLE_CALENDAR_ICS_URL.replace("https://", "webcal://").replace("http://", "webcal://")

    return {"google": google_url, "outlook": outlook_url, "apple": apple_url}

def format_email_html(html_content: str, live_blog_url: Optional[str] = None) -> str:
    """
    Formats the raw HTML content for email campaign distribution:
    1. Injects a top online view header banner if a live blog post URL is available.
    2. Limits multi-image news blocks to 1 primary image + a 'View full photo gallery online' CTA link.
    """
    if not html_content:
        return ""

    content = html_content

    # 1. Inject top banner if live blog link is available
    if live_blog_url:
        banner = (
            f'<div style="background-color: #f4f6f8; border-bottom: 1px solid #e1e4e8; padding: 10px 14px; '
            f'margin-bottom: 15px; font-size: 13px; text-align: center; color: #555555; border-radius: 4px;">\n'
            f'  Read this edition online: <a href="{live_blog_url}" target="_blank" style="color: #1a73e8; font-weight: bold; text-decoration: underline;">{live_blog_url}</a>\n'
            f'</div>\n'
        )
        if "<h1" in content:
            content = content.replace("<h1", banner + "<h1", 1)
        else:
            content = banner + content

    # 2. Filter news blocks so each card has at most 1 primary image
    def filter_news_card_images(match):
        block = match.group(0)
        img_tags = re.findall(r'<img[^>]+>', block)
        if len(img_tags) > 1:
            first_img = img_tags[0]
            for img in img_tags[1:]:
                block = block.replace(img, "", 1)
            block = re.sub(r'<p>\s*</p>', '', block)
            gallery_link = live_blog_url or f"{(Config.LUG_WEBSITE_URL or Config.WP_SITE_URL).rstrip('/')}/category/news/"
            cta = (
                f'<p style="margin-top: 10px; font-size: 13px; font-weight: bold;">\n'
                f'  <a href="{gallery_link}" target="_blank" style="color: #1a73e8; text-decoration: underline;">View full photo gallery online &rarr;</a>\n'
                f'</p>'
            )
            block += cta
        return block

    content = re.sub(
        r'<div style="margin-bottom: 14px; background-color: #f9f9f9;[^>]*>.*?</div>',
        filter_news_card_images,
        content,
        flags=re.DOTALL
    )

    return content

class NewsletterControlView(discord.ui.View):
    """Interactive Discord UI for selecting destinations, Sender groups, toggling dry-run mode, and publishing the newsletter."""

    def __init__(self, author: discord.Member, title: str, html_content: str, summary_text: str, groups_list: List[Dict[str, Any]], pending_digest_ids: List[int]):
        super().__init__(timeout=1800)
        self.author = author
        self.title = title
        self.html_content = html_content
        self.summary_text = summary_text
        self.groups_list = groups_list
        self.pending_digest_ids = pending_digest_ids

        self.selected_destinations: List[str] = ["sender"]
        self.selected_group_id: Optional[str] = "bD70k5"
        self.is_dry_run: bool = False

        self._build_destination_select()
        self._build_group_select()

    def _build_destination_select(self):
        select = discord.ui.Select(
            placeholder="Select Output Destination(s) (At least 1 required)...",
            min_values=1,
            max_values=2,
            options=[
                discord.SelectOption(label="Sender.net Email Campaign", value="sender", description="Create a draft email campaign in Sender.net", default=True),
                discord.SelectOption(label="Website Blog Post (WordPress)", value="website", description="Publish as a new post under News category on WordPress")
            ],
            row=0
        )
        select.callback = self._destination_callback
        self.add_item(select)

    def _build_group_select(self):
        options = [
            discord.SelectOption(label="All Subscribers (No Specific Group)", value="none", description="Draft campaign for all active subscribers", default=False)
        ]
        test_group_found = False
        for g in self.groups_list[:23]:
            gid_str = str(g["id"])
            is_default = (gid_str == "bD70k5")
            if is_default:
                test_group_found = True
            options.append(discord.SelectOption(
                label=g["title"][:100],
                value=gid_str,
                description=f"Target group ID: {g['id']}",
                default=is_default
            ))

        if not test_group_found:
            options.insert(0, discord.SelectOption(
                label="Test Group (bD70k5)",
                value="bD70k5",
                description="Default test subscriber group (bD70k5)",
                default=True
            ))

        select = discord.ui.Select(
            placeholder="Select Sender.net Target Group (Default: Test bD70k5)...",
            min_values=1,
            max_values=1,
            options=options,
            row=1
        )
        select.callback = self._group_callback
        self.add_item(select)

    async def _destination_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("Only the command author can modify options.", ephemeral=True)
            return

        values = interaction.data.get("values", [])
        self.selected_destinations = values
        await interaction.response.send_message(f"Selected destinations: {', '.join(values)}", ephemeral=True)

    async def _group_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("Only the command author can modify options.", ephemeral=True)
            return

        val = interaction.data.get("values", ["none"])[0]
        self.selected_group_id = None if val == "none" else val
        label = "All Subscribers" if val == "none" else val
        await interaction.response.send_message(f"Selected Sender.net group: {label}", ephemeral=True)

    @discord.ui.button(label="Dry-Run Test: OFF", style=discord.ButtonStyle.secondary, row=2)
    async def toggle_dry_run(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("Only the command author can toggle dry-run mode.", ephemeral=True)
            return

        self.is_dry_run = not self.is_dry_run
        if self.is_dry_run:
            button.label = "Dry-Run Test: ON (Simulated)"
            button.style = discord.ButtonStyle.primary
        else:
            button.label = "Dry-Run Test: OFF"
            button.style = discord.ButtonStyle.secondary

        await interaction.response.edit_message(view=self)
        status_msg = "Dry-Run Mode ENABLED (API network dispatches will be simulated)." if self.is_dry_run else "Dry-Run Mode DISABLED (Real API dispatches will occur)."
        await interaction.followup.send(status_msg, ephemeral=True)

    @discord.ui.button(label="Preview HTML", style=discord.ButtonStyle.secondary, row=2)
    async def preview_html(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("Only the command author can preview content.", ephemeral=True)
            return

        # Defer immediately to prevent Discord's 3-second interaction timeout
        await interaction.response.defer(ephemeral=True)

        import io
        email_html = format_email_html(self.html_content)
        web_html = self.html_content

        fp_email = io.BytesIO(email_html.encode("utf-8"))
        fp_web = io.BytesIO(web_html.encode("utf-8"))

        file_email = discord.File(fp_email, filename="newsletter_email_preview.html")
        file_web = discord.File(fp_web, filename="website_post_preview.html")

        await interaction.followup.send(
            content=(
                f"**Newsletter Title:** {self.title}\n"
                f"**Campaign Preview Summary:** {self.summary_text}\n\n"
                "Attached preview HTML files below:\n"
                "1. `newsletter_email_preview.html` (Email layout with 1 photo per card)\n"
                "2. `website_post_preview.html` (Webpage layout with full photo galleries)"
            ),
            files=[file_email, file_web],
            ephemeral=True
        )

    @discord.ui.button(label="Publish Newsletter", style=discord.ButtonStyle.success, row=2)
    async def publish_newsletter(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("Only the command author can publish.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=False)

        results = []
        live_blog_url = None

        # 1. Handle Website (WordPress) publishing FIRST
        if "website" in self.selected_destinations:
            if self.is_dry_run:
                results.append("Website (WordPress): [DRY-RUN SIMULATED] Blog post published successfully.")
                live_blog_url = f"{(Config.LUG_WEBSITE_URL or Config.WP_SITE_URL).rstrip('/')}/category/news/"
            else:
                wp_res = await WordPressPublisher.publish_newsletter_post(
                    title=self.title,
                    html_content=self.html_content
                )
                if wp_res and wp_res.get("success"):
                    live_blog_url = wp_res.get("link")
                    results.append(f"Website (WordPress): Published Post #{wp_res.get('wp_post_id')} ({live_blog_url}).")
                else:
                    err_msg = wp_res.get("error", "Unknown error") if wp_res else "No response"
                    results.append(f"Website Error: Failed to publish blog post ({err_msg}).")

        # 2. Format email HTML with single image filter and live blog link
        email_html = format_email_html(self.html_content, live_blog_url=live_blog_url)

        # 3. Handle Sender.net publishing SECOND (Default target group: bD70k5)
        if "sender" in self.selected_destinations:
            target_group = self.selected_group_id or "bD70k5"
            if self.is_dry_run:
                results.append(f"Sender.net: [DRY-RUN SIMULATED] Draft campaign created for target group '{target_group}'.")
            else:
                res = await SenderPublisher.create_campaign(
                    title=self.title,
                    subject=self.title,
                    html_content=email_html,
                    group_ids=[target_group],
                    preview_text=self.summary_text
                )
                if res and res.get("success"):
                    results.append(f"Sender.net: Draft Campaign Created Successfully (ID: `{res.get('id')}`). Target Group: `{target_group}`.")
                else:
                    err_msg = res.get("error", "Unknown error") if res else "No response"
                    results.append(f"Sender.net Error: Failed to create draft campaign ({err_msg}).")

        # 4. Mark pending digest queue items as published if not dry-run
        if not self.is_dry_run and self.pending_digest_ids:
            try:
                with database.get_db() as conn:
                    cursor = conn.cursor()
                    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    for digest_id in self.pending_digest_ids:
                        cursor.execute(
                            "UPDATE website_digest_queue SET is_published = 1, published_at = ? WHERE id = ?",
                            (now_str, digest_id)
                        )
                logger.info(f"Marked {len(self.pending_digest_ids)} digest items as published in database.")
            except Exception as e:
                logger.error(f"Failed to update website_digest_queue status: {e}")

        # Disable buttons
        for child in self.children:
            child.disabled = True

        await interaction.message.edit(view=self)

        result_summary = "\n".join(f"• {r}" for r in results)
        embed = discord.Embed(
            title="Newsletter Dispatch Complete",
            description=f"**Edition Title:** {self.title}\n\n{result_summary}",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        await interaction.followup.send(embed=embed)


class NewsletterCog(commands.Cog):
    """Cog managing automated monthly newsletter drafting, AI summarization, and multi-destination publishing."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_command(name="newsletter", description="Drafts and dispatches monthly newsletter to Sender.net and/or WordPress.")
    async def newsletter_command(self, ctx: commands.Context):
        """Drafts the monthly newsletter, parses calendar events & build challenges, and presents interactive dispatch controls."""
        if not Config.is_feature_enabled("NEWSLETTER_AUTOMATION", ctx.guild.id):
            await ctx.send("Newsletter Automation is currently disabled for this server.")
            return

        # 1. Permission check: Admin role, Admin permission, or Bot Owner
        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        user_role_ids = [r.id for r in ctx.author.roles] if isinstance(ctx.author, discord.Member) else []
        is_owner = (ctx.author.id == Config.OWNER_DISCORD_ID or (ctx.guild and ctx.author.id == ctx.guild.owner_id))
        is_admin = (admin_role_id in user_role_ids) or (isinstance(ctx.author, discord.Member) and ctx.author.guild_permissions.administrator) or is_owner

        if not is_admin:
            await ctx.send("Only Administrators have permission to execute the newsletter automation.")
            return

        # 2. Channel restriction: Must be executed in the Social Queue Channel (#queue)
        expected_queue_channel_id = Config.get_queue_channel_id(ctx.guild.id)
        if ctx.channel.id != expected_queue_channel_id:
            await ctx.send(f"This command can only be executed in the Social Queue channel (<#{expected_queue_channel_id}>).")
            return

        if ctx.interaction:
            await ctx.interaction.response.defer(ephemeral=False)
        else:
            async with ctx.typing():
                pass



        # 3. Calculate Edition Month & Build Challenge (with published detection)
        target_edition_date = await self._infer_target_edition_date()


        next_month_date = datetime(target_edition_date.year + (1 if target_edition_date.month == 12 else 0), (target_edition_date.month % 12) + 1, 1)

        edition_key = target_edition_date.strftime("%Y-%m")
        next_month_key = next_month_date.strftime("%Y-%m")

        edition_month_name = target_edition_date.strftime("%B")
        next_month_name = next_month_date.strftime("%B")
        newsletter_month_year = target_edition_date.strftime("%B %Y")

        curr_challenge = BUILD_CHALLENGES.get(edition_key, {
            'title': 'Member Choice MOC Show & Tell',
            'desc': 'Bring any recent custom creation or WIP build to share with the group at our monthly meeting.'
        })
        next_challenge = BUILD_CHALLENGES.get(next_month_key, {
            'title': 'Member Choice MOC Show & Tell',
            'desc': 'Start working on your custom creations for next month.'
        })

        # 4. Fetch upcoming Google Calendar events over next 45 days
        events_list = await self._fetch_calendar_events()

        # 5. Fetch date-bounded (last 28 days) & anti-recursive news items
        pending_digest_ids, news_notes_items = await self._fetch_news_items()

        # 6. Generate Newsletter HTML
        html_output = self._build_newsletter_html(
            month_year=newsletter_month_year,
            curr_month_name=edition_month_name,
            curr_challenge=curr_challenge,
            next_month_name=next_month_name,
            next_challenge=next_challenge,
            events=events_list,
            news_items=news_notes_items
        )

        # 7. Generate Campaign Preview Text (Fallback)
        summary_text = f"Check out the {newsletter_month_year} edition featuring upcoming meetups, {edition_month_name} build challenge '{curr_challenge['title']}', and club news."[:245]

        # 8. Fetch Sender.net subscriber groups for dropdown
        groups_list = await SenderPublisher.get_groups()

        title_str = f"{Config.LUG_NAME} Monthly Newsletter - {newsletter_month_year}"

        view = NewsletterControlView(
            author=ctx.author,
            title=title_str,
            html_content=html_output,
            summary_text=summary_text,
            groups_list=groups_list,
            pending_digest_ids=pending_digest_ids
        )

        embed = discord.Embed(
            title=f"Newsletter Draft Ready - {newsletter_month_year}",
            description=(
                f"**Title:** {title_str}\n"
                f"**Preview Summary:** {summary_text}\n"
                f"**Events Included:** {len(events_list)}\n"
                f"**News Items Included:** {len(news_notes_items)}\n"
                f"**Sender.net Groups Available:** {len(groups_list)}\n\n"
                "Use the controls below to select output destinations, choose target Sender subscriber groups, toggle dry-run test mode, or preview/publish."
            ),
            color=discord.Color.blue(),
            timestamp=datetime.now()
        )

        if ctx.interaction:
            await ctx.interaction.followup.send(embed=embed, view=view)
        else:
            await ctx.send(embed=embed, view=view)

    async def _infer_target_edition_date(self) -> datetime:
        """
        Queries recent WordPress REST API posts and Sender.net campaigns to check if the current month's
        newsletter has already been published. If current month is published, advances target edition to next month.
        """
        now = datetime.now(timezone.utc)
        current_month_name = now.strftime("%B")
        current_year_str = str(now.year)
        current_published = False

        # 1. Check recent WordPress posts in News category
        try:
            site_url = Config.WP_SITE_URL.rstrip('/')
            wp_url = f"{site_url}/wp-json/wp/v2/posts?categories={Config.WP_NEWS_CATEGORY_ID}&per_page=10"
            async with aiohttp.ClientSession() as session:
                async with session.get(wp_url, timeout=10) as resp:
                    if resp.status == 200:
                        posts = await resp.json()
                        for p in posts:
                            title_txt = p.get("title", {}).get("rendered", "")
                            if "newsletter" in title_txt.lower() and current_month_name.lower() in title_txt.lower() and current_year_str in title_txt:
                                current_published = True
                                logger.info(f"Detected existing published WordPress newsletter for current month: '{title_txt}'. Advancing target edition to next month.")
                                break
        except Exception as e:
            logger.warning(f"Could not check WordPress posts for newsletter edition inference: {e}")

        total_days_in_month = (datetime(now.year, now.month % 12 + 1, 1) - timedelta(days=1)).day if now.month < 12 else 31
        days_remaining = total_days_in_month - now.day
        is_end_of_month = days_remaining <= 3

        if current_published or is_end_of_month:
            target_date = datetime(now.year + (1 if now.month == 12 else 0), (now.month % 12) + 1, 1, tzinfo=timezone.utc)
        else:
            target_date = now

        return target_date

    def _sanitize_event_description(self, title: str, raw_desc: str) -> str:
        """Fallback sanitizer to clean Google Meet links, PIN numbers, and raw text clutter if AI summarizer is offline."""
        clean = ""
        if raw_desc:
            clean = re.sub(r"Join with Google Meet:.*", "", raw_desc, flags=re.IGNORECASE | re.DOTALL)
            clean = re.sub(r"Or dial:.*", "", clean, flags=re.IGNORECASE | re.DOTALL)
            clean = re.sub(r"More phone numbers:.*", "", clean, flags=re.IGNORECASE | re.DOTALL)
            clean = re.sub(r"https?://\S+", "", clean).strip()
            clean = re.sub(r"\s+", " ", clean).strip()

        if clean and len(clean) > 20 and not any(fluff in clean.lower() for fluff in ["join us for this community event", "join us for an event"]):
            if len(clean) > 230:
                clean = clean[:227].rstrip() + "..."
            return clean

        # Dynamic title-aware fallback if description is missing or generic
        t_lower = (title or "").lower()
        if any(k in t_lower for k in ["potluck", "cookout", "barbecue", "bbq", "summer"]):
            return "Annual {Config.LUG_NAME} potluck cookout and social gathering. Check the sign-up sheet to bring a dish!"
        elif any(k in t_lower for k in ["meeting", "monthly"]):
            return "Join us for our monthly {Config.LUG_NAME} meeting featuring project updates, MOC show-and-tell, and member displays."
        elif any(k in t_lower for k in ["display", "show", "exhibit", "expo", "fair"]):
            return "Interactive LEGO display featuring {Config.LUG_NAME} member builds and collaborative models."
        elif any(k in t_lower for k in ["build", "workshop"]):
            return "{Config.LUG_NAME} collaborative group build and hands-on workshop session."

        return f"{Config.LUG_NAME} community event: {title}. See event details and join fellow members."

    async def _fetch_calendar_events(self) -> List[Dict[str, Any]]:
        """Fetches and parses upcoming events over the next 6 weeks (42 days) using GoogleCalendarRouter."""
        from router.google_calendar import GoogleCalendarRouter

        events = []
        try:
            cal_events = await GoogleCalendarRouter.fetch_upcoming_events(max_days_ahead=42)
            for ev in cal_events:
                title = ev.get("summary", "LUG Event")
                start_dt = ev.get("start_time") or ev.get("start_dt")
                end_dt = ev.get("end_time") or ev.get("end_dt") or (start_dt + timedelta(hours=2) if start_dt else None)
                location = ev.get("location", Config.LUG_DEFAULT_LOCATION)
                raw_description = ev.get("description", f"Join us for {title}.")

                if start_dt:
                    start_east = start_dt.astimezone(Config.get_timezone()) if start_dt.tzinfo else start_dt.replace(tzinfo=Config.get_timezone())
                    end_east = end_dt.astimezone(Config.get_timezone()) if (end_dt and end_dt.tzinfo) else (end_dt.replace(tzinfo=Config.get_timezone()) if end_dt else None)

                    date_str = start_east.strftime("%A, %b %d, %Y")
                    if end_east:
                        start_ampm = start_east.strftime('%I:%M %p').lstrip('0')
                        end_ampm = end_east.strftime('%I:%M %p %Z').lstrip('0')
                        time_str = f"{start_ampm} - {end_ampm}"
                    else:
                        time_str = start_east.strftime('%I:%M %p %Z').lstrip('0')

                    final_description = self._sanitize_event_description(title, raw_description)

                    links = generate_add_to_calendar_links(title, start_dt, end_dt or start_dt, location, final_description)

                    events.append({
                        "title": title,
                        "when": f"{date_str} • {time_str}",
                        "location": location,
                        "description": final_description,
                        "links": links
                    })
        except Exception as e:
            logger.error(f"Error fetching Google Calendar events for newsletter via GoogleCalendarRouter: {e}")

        # Fallback event if none retrieved from Google Calendar
        if not events:
            now = datetime.now(timezone.utc)
            events.append({
                "title": f"Monthly {Config.LUG_NAME} General Meeting",
                "when": "3rd Saturday of the Month • 1:00 PM - 4:00 PM",
                "location": Config.LUG_DEFAULT_LOCATION,
                "description": "Our regular monthly meeting for project updates, show-and-tell MOCs, and community chatter.",
                "links": generate_add_to_calendar_links(f"Monthly {Config.LUG_NAME} General Meeting", now, now + timedelta(hours=3), Config.LUG_DEFAULT_LOCATION, f"Monthly {Config.LUG_NAME} General Meeting")
            })

        return events

    async def _fetch_news_items(self) -> tuple[List[int], List[Dict[str, str]]]:
        """Fetches pending digest items from SQLite database and date-bounded non-newsletter posts from WordPress."""
        pending_ids = []
        news_items = []

        # 1. Fetch unpublished social queue items from SQLite
        try:
            with database.get_db() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, category, author_name, caption, link_url FROM website_digest_queue WHERE is_published = 0 ORDER BY queued_at DESC LIMIT 10"
                )
                rows = cursor.fetchall()
                for row in rows:
                    pending_ids.append(row["id"])
                    news_items.append({
                        "title": f"{row['category']}: Update by {row['author_name']}",
                        "desc": row["caption"] or "Check out the latest community updates."
                    })
        except Exception as e:
            logger.error(f"Error reading website_digest_queue for newsletter: {e}")

        # 2. Date-bounded (last 28 days) WordPress REST API query strictly excluding newsletters
        try:
            site_url = Config.WP_SITE_URL.rstrip('/')
            twenty_eight_days_ago = (datetime.now(timezone.utc) - timedelta(days=28)).strftime("%Y-%m-%dT%H:%M:%SZ")
            wp_posts_url = f"{site_url}/wp-json/wp/v2/posts?categories={Config.WP_NEWS_CATEGORY_ID}&after={twenty_eight_days_ago}&per_page=5&_embed=1"
            headers = {"User-Agent": "RVIS-LUG-Bot/1.0 (Mozilla/5.0)"}

            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(wp_posts_url, timeout=10) as resp:
                    if resp.status == 200:
                        posts = await resp.json()
                        for p in posts:
                            title_txt = html.unescape(p.get("title", {}).get("rendered", ""))
                            # ANTI-RECURSION FILTER: Exclude previous newsletters
                            if "newsletter" in title_txt.lower():
                                continue
                            post_link = p.get("link", f"{site_url}/category/news/")
                            
                            # Extract embedded featured media thumbnail URL if present
                            img_url = None
                            embedded_media = p.get("_embedded", {}).get("wp:featuredmedia", [])
                            if embedded_media and isinstance(embedded_media, list):
                                media_obj = embedded_media[0]
                                sizes = media_obj.get("media_details", {}).get("sizes", {})
                                img_url = (
                                    sizes.get("medium", {}).get("source_url") or
                                    sizes.get("thumbnail", {}).get("source_url") or
                                    media_obj.get("source_url")
                                )

                            raw_excerpt = p.get("excerpt", {}).get("rendered", "")
                            excerpt_txt = html.unescape(re.sub(r'<[^>]+>', '', raw_excerpt)).strip()
                            excerpt_txt = re.sub(r'\[\.\.\.\]', '', excerpt_txt).strip()

                            news_items.append({
                                "title": title_txt,
                                "desc": excerpt_txt or "Read full update online.",
                                "link": post_link,
                                "image_url": img_url
                            })
        except Exception as e:
            logger.error(f"Error fetching WordPress posts for newsletter: {e}")

        if not news_items:
            news_items.append({
                "title": "{Config.LUG_NAME} Club News",
                "desc": "Stay up to date with local displays, group builds, and community events on our website.",
                "link": f"{(Config.LUG_WEBSITE_URL or Config.WP_SITE_URL).rstrip('/')}/category/news/",
                "image_url": None
            })

        return pending_ids, news_items

    def _build_newsletter_html(
        self,
        month_year: str,
        curr_month_name: str,
        curr_challenge: Dict[str, str],
        next_month_name: str,
        next_challenge: Dict[str, str],
        events: List[Dict[str, Any]],
        news_items: List[Dict[str, Any]]
    ) -> str:
        """Constructs clean, inline-styled HTML layout strictly adhering to neutral black styling and no-red-text rules."""

        events_html_blocks = []
        for ev in events:
            links = ev.get("links", {})
            block = (
                f'<div style="margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid #e0e0e0;">\n'
                f'  <h3 style="margin: 0 0 6px 0; color: #111111; font-weight: bold; font-size: 17px;">{ev["title"]}</h3>\n'
                f'  <p style="margin: 2px 0; font-size: 14px; color: #555555;"><strong>When:</strong> {ev["when"]}</p>\n'
                f'  <p style="margin: 2px 0; font-size: 14px; color: #555555;"><strong>Where:</strong> {ev["location"]}</p>\n'
                f'  <p style="margin: 8px 0; font-size: 14px; line-height: 1.4; color: #222222;">{ev["description"]}</p>\n'
                f'  <p style="margin: 8px 0 0 0; font-size: 13px;">\n'
                f'    <strong>Add to Calendar:</strong> \n'
                f'    <a href="{links.get("google", "#")}" target="_blank" style="color: #1a73e8; text-decoration: none;">Google</a> | \n'
                f'    <a href="{links.get("outlook", "#")}" target="_blank" style="color: #1a73e8; text-decoration: none;">Outlook</a> | \n'
                f'    <a href="{links.get("apple", "#")}" style="color: #1a73e8; text-decoration: none;">Apple / iCal</a>\n'
                f'  </p>\n'
                f'</div>'
            )
            events_html_blocks.append(block)

        events_section = "\n".join(events_html_blocks)

        news_html_blocks = []
        for item in news_items:
            title = item.get("title", "Club News")
            desc = item.get("desc", "")
            link = item.get("link")
            img_url = item.get("image_url")

            title_html = f'<a href="{link}" target="_blank" style="color: #111111; font-weight: bold; text-decoration: underline;">{title}</a>' if link else title
            cta_html = f'<p style="margin: 8px 0 0 0; font-size: 13px; font-weight: bold;"><a href="{link}" target="_blank" style="color: #1a73e8; text-decoration: underline;">Read full post online &rarr;</a></p>' if link else ''

            if img_url:
                block = (
                    f'<div style="margin-bottom: 14px; background-color: #f9f9f9; padding: 12px; border-left: 4px solid #111111;">\n'
                    f'  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse: collapse;">\n'
                    f'    <tr>\n'
                    f'      <td valign="top" style="vertical-align: top;">\n'
                    f'        <p style="margin: 0 0 4px 0; font-size: 14px; font-weight: bold; color: #111111;">{title_html}</p>\n'
                    f'        <p style="margin: 0; font-size: 14px; line-height: 1.4; color: #333333;">{desc}</p>\n'
                    f'        {cta_html}\n'
                    f'      </td>\n'
                    f'      <td width="120" align="right" valign="top" style="vertical-align: top; padding-left: 12px;">\n'
                    f'        <a href="{link or "#"}" target="_blank"><img src="{img_url}" alt="{title}" style="max-width: 110px; width: 100%; height: auto; display: block; border-radius: 4px; border: 1px solid #e0e0e0;" /></a>\n'
                    f'      </td>\n'
                    f'    </tr>\n'
                    f'  </table>\n'
                    f'</div>'
                )
            else:
                block = (
                    f'<div style="margin-bottom: 14px; background-color: #f9f9f9; padding: 12px; border-left: 4px solid #111111;">\n'
                    f'  <p style="margin: 0 0 4px 0; font-size: 14px; font-weight: bold; color: #111111;">{title_html}</p>\n'
                    f'  <p style="margin: 0; font-size: 14px; line-height: 1.4; color: #333333;">{desc}</p>\n'
                    f'  {cta_html}\n'
                    f'</div>'
                )
            news_html_blocks.append(block)

        news_section = "\n".join(news_html_blocks)

        html = f"""<div style="background-color: #ffffff; background: #ffffff; padding: 20px; font-family: Arial, Helvetica, sans-serif; max-width: 600px; color: #111111;">
  <!-- BRAND HEADER BANNER -->
  <div style="text-align: center; margin-bottom: 20px;">
    <img src="{Config.LUG_BANNER_URL}" alt="{Config.LUG_NAME}" style="max-width: 560px; width: 100%; height: auto; display: block; margin: 0 auto; border: 0;" />
  </div>

  <h1 style="margin: 0 0 15px 0; font-size: 24px; color: #111111; font-weight: bold; border-bottom: 2px solid #333333; padding-bottom: 8px;">{Config.LUG_NAME} Monthly Newsletter — {month_year}</h1>
  
  <p style="font-size: 15px; line-height: 1.5; margin: 0 0 20px 0; color: #333333;">
    Welcome to the {month_year} edition of the {Config.LUG_NAME} monthly newsletter. Below you will find our upcoming meeting dates, build challenge updates, and local club news.
  </p>

  <!-- BUILD CHALLENGES SECTION -->
  <h2 style="font-size: 18px; color: #111111; font-weight: bold; margin: 24px 0 12px 0; text-transform: uppercase; letter-spacing: 0.5px; border-bottom: 1px solid #cccccc; padding-bottom: 4px;">Monthly Build Challenges</h2>
  
  <div style="margin-bottom: 14px; background-color: #f9f9f9; padding: 12px; border-left: 4px solid #111111;">
    <p style="margin: 0 0 4px 0; font-size: 14px; font-weight: bold; color: #111111;">{curr_month_name} Challenge: {curr_challenge['title']}</p>
    <p style="margin: 0; font-size: 14px; line-height: 1.4; color: #333333;">{curr_challenge['desc']}</p>
  </div>

  <div style="margin-bottom: 24px; background-color: #f9f9f9; padding: 12px; border-left: 4px solid #666666;">
    <p style="margin: 0 0 4px 0; font-size: 14px; font-weight: bold; color: #111111;">Looking Ahead ({next_month_name}): {next_challenge['title']}</p>
    <p style="margin: 0; font-size: 14px; line-height: 1.4; color: #555555;">{next_challenge['desc']}</p>
  </div>

  <!-- UPCOMING EVENTS SECTION -->
  <h2 style="font-size: 18px; color: #111111; font-weight: bold; margin: 28px 0 12px 0; text-transform: uppercase; letter-spacing: 0.5px; border-bottom: 1px solid #cccccc; padding-bottom: 4px;">Upcoming Events & Meetups</h2>

{events_section}

  <!-- CLUB NEWS AND NOTES -->
  <h2 style="font-size: 18px; color: #111111; font-weight: bold; margin: 28px 0 12px 0; text-transform: uppercase; letter-spacing: 0.5px; border-bottom: 1px solid #cccccc; padding-bottom: 4px;">Club News and Notes</h2>
  
{news_section}

  <!-- CONNECT SECTION -->
  <div style="margin-top: 28px; background-color: #ffffff; border: 1px solid #e1e4e8; border-left: 4px solid #111111; padding: 16px; border-radius: 4px; color: #333333; font-size: 14px; line-height: 1.8;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse: collapse;">
      <tr>
        <td valign="top" style="vertical-align: top;">
          <h3 style="margin: 0 0 10px 0; font-size: 16px; color: #111111; font-weight: bold;">Connect with {Config.LUG_NAME}</h3>
          <p style="margin: 0 0 6px 0;"><strong>Website:</strong> <a href="{Config.LUG_WEBSITE_URL or Config.WP_SITE_URL or '#'}" target="_blank" style="color: #111111; font-weight: bold; text-decoration: underline;">{Config.LUG_WEBSITE_URL or Config.WP_SITE_URL or Config.LUG_NAME}</a></p>
          <p style="margin: 0 0 6px 0;"><strong>Discord Community:</strong> <a href="{Config.DISCORD_VANITY_INVITE_URL or '#'}" target="_blank" style="color: #111111; font-weight: bold; text-decoration: underline;">Join our Discord</a></p>
        </td>
        <td width="60" align="right" valign="middle" style="vertical-align: middle; padding-left: 12px;">
          <img src="{Config.LUG_LOGO_CIRCULAR_URL}" alt="{Config.LUG_NAME} Logo" style="width: 52px; height: 52px; display: block; border: 0;" />
        </td>
      </tr>
    </table>
  </div>
</div>"""
        return html

async def setup(bot: commands.Bot):
    await bot.add_cog(NewsletterCog(bot))
