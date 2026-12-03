import discord
import logging
import asyncio
import aiohttp
from datetime import datetime
from discord.ext import commands
from typing import Optional, List, Dict, Any

from config import Config
import database
from router.bluesky_publisher import BlueskyPublisher
from router.meta_publisher import MetaPublisher
from router.wordpress_publisher import WordPressPublisher
from engine.text_formatter import format_social_post, format_wordpress_content, get_platform_images, count_graphemes
from utils.role_manager import get_or_create_managed_role

logger = logging.getLogger("RVIS_SocialQueueCog")

CATEGORIES = ["News", "MOC", "Build Challenge", "Deal Alert", "Event", "Other"]

class EditCaptionModal(discord.ui.Modal, title="Edit Draft Content"):
    title_input = discord.ui.TextInput(
        label="Post Title (Optional)",
        style=discord.TextStyle.short,
        placeholder="Enter post title...",
        required=False,
        max_length=200
    )
    caption_input = discord.ui.TextInput(
        label="Main Caption / Article Body",
        style=discord.TextStyle.paragraph,
        placeholder="Enter post main caption text...",
        required=True,
        max_length=2000
    )
    hashtags_input = discord.ui.TextInput(
        label="Hashtags (Optional)",
        style=discord.TextStyle.short,
        placeholder="#legomoc #afol #lego",
        required=False,
        max_length=500
    )
    link_input = discord.ui.TextInput(
        label="URL Link (Optional)",
        style=discord.TextStyle.short,
        placeholder="https://your-lug-website.com...",
        required=False,
        max_length=500
    )
    summary_input = discord.ui.TextInput(
        label="Custom Summary (Optional)",
        style=discord.TextStyle.paragraph,
        placeholder="Enter concise summary for Bluesky, Threads & WordPress...",
        required=False,
        max_length=300
    )

    def __init__(self, current_title: str, current_caption: str, current_hashtags: str, current_link: str, current_summary: str, parent_view: "NewPostControlView"):
        super().__init__()
        self.parent_view = parent_view
        self.title_input.default = current_title
        self.caption_input.default = current_caption
        self.hashtags_input.default = current_hashtags
        self.link_input.default = current_link
        self.summary_input.default = current_summary

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.title = self.title_input.value.strip() if self.title_input.value else ""
        self.parent_view.caption = self.caption_input.value.strip() if self.caption_input.value else ""
        self.parent_view.hashtags = self.hashtags_input.value.strip() if self.hashtags_input.value else ""
        self.parent_view.link_url = self.link_input.value.strip() if self.link_input.value else ""
        self.parent_view.approved_summary = self.summary_input.value.strip() if self.summary_input.value else ""

        await interaction.response.send_message("Draft text fields updated!", ephemeral=True)
        await self.parent_view.update_embed_message()

class EditSummaryModal(discord.ui.Modal, title="Edit Summary / SEO Excerpt"):
    summary_input = discord.ui.TextInput(
        label="Summary / SEO Excerpt (Under 250 Chars)",
        style=discord.TextStyle.paragraph,
        placeholder="Enter concise summary for Bluesky, Threads & WordPress SEO...",
        required=False,
        max_length=300
    )

    def __init__(self, current_summary: str, message_id: int, bot: commands.Bot):
        super().__init__()
        self.message_id = message_id
        self.bot = bot
        self.summary_input.default = (current_summary or "")[:300]


    async def on_submit(self, interaction: discord.Interaction):
        sanitized = self.summary_input.value.strip() if self.summary_input.value else ""
        
        draft = database.get_pending_social_post(self.message_id)
        if not draft:
            await interaction.response.send_message("Draft not found. It may have expired or already been processed.", ephemeral=True)
            return

        draft['approved_summary'] = sanitized
        database.save_pending_social_post(**draft)
        await interaction.response.send_message("Summary updated for approval!", ephemeral=True)
        
        creator = interaction.guild.get_member(draft['creator_id'])
        if not creator:
            try:
                creator = await interaction.guild.fetch_member(draft['creator_id'])
            except:
                pass
        
        if creator:
            dummy_view = NewPostControlView(creator, self.bot, title=draft['title'], caption=draft['caption'], hashtags=draft['hashtags'], link_url=draft['link_url'], image_urls=draft['image_urls'])
            dummy_view.category = draft['category']
            dummy_view.destinations = draft['destinations']
            dummy_view.approved_summary = draft['approved_summary']
            
            try:
                msg = await interaction.channel.fetch_message(self.message_id)
                review_view = PeerReviewApprovalView(self.bot)
                await msg.edit(embed=dummy_view.build_embed(), view=review_view)
            except Exception as e:
                logger.error(f"Error updating peer review approval embed: {e}")


class RetryWebhookView(discord.ui.View):
    def __init__(self, payload: Dict[str, Any]):
        super().__init__(timeout=86400)
        self.payload = payload

    @discord.ui.button(label="Retry Make.com Webhook Dispatch", style=discord.ButtonStyle.primary)
    async def retry_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        is_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator
        if not is_admin:
            await interaction.response.send_message("Only Administrators can retry webhook dispatches.", ephemeral=True)
            return

        await interaction.response.defer()
        success = await MetaPublisher.publish_via_make_webhook(self.payload)
        if success:
            button.disabled = True
            button.label = "Webhook Dispatched Successfully"
            button.style = discord.ButtonStyle.success
            await interaction.followup.send("Make.com Webhook dispatch retry succeeded!", ephemeral=True)
            await interaction.message.edit(view=self)
        else:
            await interaction.followup.send("Webhook dispatch retry failed again. Please check Make.com scenario settings.", ephemeral=True)

class NewPostControlView(discord.ui.View):
    def __init__(self, creator: discord.Member, bot: commands.Bot, title: str = "", caption: str = "", hashtags: str = "", link_url: str = "", image_urls: Optional[List[str]] = None):
        super().__init__(timeout=86400)
        self.creator = creator
        self.bot = bot
        self.title = title
        self.caption = caption
        self.hashtags = hashtags

        # Extract external deal link from caption if link_url is empty or a Discord jump URL
        sanitized_link = link_url or ""
        if not sanitized_link or "discord.com/channels/" in sanitized_link or "discordapp.com/channels/" in sanitized_link:
            import re
            extracted = ""
            if caption:
                found_urls = re.findall(r'https?://[^\s><"\'()]+', caption)
                ext_urls = [u for u in found_urls if "discord.com/channels/" not in u and "discordapp.com/channels/" not in u]
                if ext_urls:
                    extracted = ext_urls[0]
            sanitized_link = extracted

        self.link_url = sanitized_link
        self.image_urls = image_urls or []
        self.image_url = self.image_urls[0] if self.image_urls else ""
        self.category = "News"
        self.approved_summary: Optional[str] = None
        self.destinations = {
            "bluesky": True,
            "facebook": True,
            "instagram": True if self.image_url else False,
            "threads": True,
            "wordpress": True
        }
        self.message: Optional[discord.Message] = None
        self.submitted = False

    def build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title=f"Draft Post: {self.title}" if self.title else "Draft Custom Post",
            description=self.caption if self.caption else "*No caption provided*",
            color=discord.Color.blue(),
            timestamp=datetime.now()
        )
        if self.image_url:
            embed.set_image(url=self.image_url)

        embed.add_field(name="Category", value=f"`{self.category}`", inline=True)

        if self.hashtags:
            embed.add_field(name="Hashtags", value=self.hashtags, inline=True)

        dest_str = []
        for k, v in self.destinations.items():
            status = "[Yes]" if v else "[No]"
            dest_str.append(f"{status} {k.title()}")
        embed.add_field(name="Target Destinations", value=" | ".join(dest_str), inline=False)

        if self.link_url:
            embed.add_field(name="Attached Link", value=self.link_url, inline=False)

        if self.approved_summary:
            embed.add_field(name="AI Summary / SEO Excerpt", value=f"*{self.approved_summary}*", inline=False)

        # Character and grapheme counters
        full_text = f"{self.title}\n\n{self.caption}\n\n{self.hashtags}".strip()
        bs_graphemes = count_graphemes(full_text)
        threads_len = len(full_text)

        counter_info = f"Threads: **{threads_len}/500** chars | Bluesky: **{bs_graphemes}/300** graphemes"
        if threads_len > 500 or bs_graphemes > 300:
            counter_info += " (AI summary triggered on submit)"
        embed.add_field(name="Platform Counters & Validation", value=counter_info, inline=False)

        footer_text = f"Drafted by {self.creator.display_name} | Pending Review"
        if len(self.image_urls) > 1:
            footer_text = f"Drafted by {self.creator.display_name} | {len(self.image_urls)} Photos Attached | Pending Review"

        embed.set_footer(text=footer_text, icon_url=self.creator.display_avatar.url if self.creator.display_avatar else None)
        return embed

    async def update_embed_message(self):
        if self.message:
            try:
                await self.message.edit(embed=self.build_embed(), view=self)
            except Exception as e:
                logger.error(f"Error updating control panel embed: {e}")

    @discord.ui.select(
        placeholder="Choose Category...",
        row=0,
        options=[
            discord.SelectOption(label="News", description="LUG and LEGO community announcements"),
            discord.SelectOption(label="MOC", description="Member builds and custom MOCs"),
            discord.SelectOption(label="Build Challenge", description="Contests and monthly build challenges"),
            discord.SelectOption(label="Deal Alert", description="Sales and local clearance deals"),
            discord.SelectOption(label="Event", description="Meetings, displays, and public events"),
            discord.SelectOption(label="Other", description="General community updates")
        ]
    )
    async def select_category(self, interaction: discord.Interaction, select: discord.ui.Select):
        if interaction.user.id != self.creator.id:
            await interaction.response.send_message("Only the draft creator can adjust draft settings.", ephemeral=True)
            return

        self.category = select.values[0]
        await interaction.response.send_message(f"Selected category: **{self.category}**", ephemeral=True)
        await self.update_embed_message()

    @discord.ui.select(
        placeholder="Select Target Platforms / Destinations...",
        min_values=0,
        max_values=5,
        row=1,
        options=[
            discord.SelectOption(label="Bluesky", value="bluesky", description="Post to Bluesky AT Protocol"),
            discord.SelectOption(label="Facebook", value="facebook", description="Post to Facebook Page via Make.com"),
            discord.SelectOption(label="Instagram", value="instagram", description="Post to Instagram via Make.com"),
            discord.SelectOption(label="Threads", value="threads", description="Post to Threads via Make.com"),
            discord.SelectOption(label="WordPress Digest", value="wordpress", description="Queue for WordPress digest")
        ]
    )
    async def select_destinations(self, interaction: discord.Interaction, select: discord.ui.Select):
        if interaction.user.id != self.creator.id:
            await interaction.response.send_message("Only the draft creator can adjust draft settings.", ephemeral=True)
            return

        selected_vals = select.values
        for key in list(self.destinations.keys()):
            self.destinations[key] = (key in selected_vals)

        enabled_names = [k.title() for k, v in self.destinations.items() if v]
        summary = ", ".join(enabled_names) if enabled_names else "None"

        await interaction.response.send_message(f"Updated active platforms: **{summary}**", ephemeral=True)
        await self.update_embed_message()

    @discord.ui.button(label="Edit Text/Link", style=discord.ButtonStyle.secondary, row=2)
    async def edit_text_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.creator.id:
            await interaction.response.send_message("Only the draft creator can edit draft content.", ephemeral=True)
            return

        modal = EditCaptionModal(self.title, self.caption, self.hashtags, self.link_url, self.approved_summary or "", self)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Submit for Review", style=discord.ButtonStyle.success, row=2)
    async def submit_review_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.creator.id:
            await interaction.response.send_message("Only the draft creator can submit for review.", ephemeral=True)
            return

        await interaction.response.defer()
        self.submitted = True
        for child in self.children:
            child.disabled = True

        # Admin ping setup
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        ping_str = f"<@&{admin_role_id}>" if admin_role_id > 0 else "@here"

        review_view = PeerReviewApprovalView(self.bot)
        if self.message:
            await self.message.edit(content=f"{ping_str} **New Custom Post Pending Admin Approval!** (Drafted by {self.creator.mention})", embed=self.build_embed(), view=review_view)
            database.save_pending_social_post(
                message_id=self.message.id,
                guild_id=interaction.guild.id,
                creator_id=self.creator.id,
                title=self.title,
                caption=self.caption,
                hashtags=self.hashtags,
                link_url=self.link_url,
                image_urls=self.image_urls,
                category=self.category,
                destinations=self.destinations,
                approved_summary=self.approved_summary
            )

class PeerReviewApprovalView(discord.ui.View):
    def __init__(self, bot: commands.Bot):
        super().__init__(timeout=None)
        self.bot = bot
        self.is_processing = set()

    @discord.ui.button(label="Edit Summary", style=discord.ButtonStyle.secondary, row=0, custom_id="sq_edit_summary")
    async def edit_summary_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        is_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator

        if not is_admin:
            await interaction.response.send_message("Only Administrators can edit draft summaries.", ephemeral=True)
            return

        draft = database.get_pending_social_post(interaction.message.id)
        if not draft:
            await interaction.response.send_message("Draft not found. It may have expired or already been processed.", ephemeral=True)
            return

        try:
            current_sum = draft['approved_summary'] or ""
            modal = EditSummaryModal(current_sum[:300], interaction.message.id, self.bot)
            await interaction.response.send_modal(modal)
        except Exception as e:
            logger.error(f"Error opening EditSummaryModal: {e}")
            if not interaction.response.is_done():
                await interaction.response.send_message(f"Could not open summary edit modal: {e}", ephemeral=True)


    @discord.ui.button(label="Approve & Publish", style=discord.ButtonStyle.success, row=0, custom_id="sq_approve_publish")
    async def approve_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        # 1. Admin Permission Check
        admin_role_id = Config.get_admin_role_id(interaction.guild.id)
        is_admin = (admin_role_id in [r.id for r in interaction.user.roles]) or interaction.user.guild_permissions.administrator

        if not is_admin:
            await interaction.response.send_message("You must be an Administrator to approve posts.", ephemeral=True)
            return

        draft = database.get_pending_social_post(interaction.message.id)
        if not draft:
            await interaction.response.send_message("Draft not found. It may have expired or already been processed.", ephemeral=True)
            return

        # 2. Peer Moderation Guard
        if interaction.user.id == draft['creator_id']:
            await interaction.response.send_message("You cannot approve your own draft! Another administrator must review and approve this post.", ephemeral=True)
            return

        # 3. Atomic Double-Click Race Guard
        if interaction.message.id in self.is_processing:
            await interaction.response.send_message("Approval dispatch is already in progress...", ephemeral=True)
            return

        self.is_processing.add(interaction.message.id)
        await interaction.response.defer()

        # Disable buttons on view
        for child in self.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=self)
        except Exception as e:
            logger.error(f"Error disabling buttons: {e}")

        title = draft['title']
        caption = draft['caption']
        hashtags = draft['hashtags']
        link_url = draft['link_url']
        category = draft['category']
        approved_summary = draft['approved_summary']
        image_urls = draft['image_urls']
        destinations = draft['destinations']

        creator = interaction.guild.get_member(draft['creator_id'])
        if not creator:
            try:
                creator = await interaction.guild.fetch_member(draft['creator_id'])
            except:
                pass

        author_name = creator.display_name if creator else f"User {draft['creator_id']}"
        creator_mention = creator.mention if creator else f"<@{draft['creator_id']}>"

        published_services = []
        meta_webhook_failed = False
        meta_payload = None

        # Guarantee all images are permanently hosted on the configured WordPress Media Library
        wp_image_urls = []
        if image_urls:
            async with aiohttp.ClientSession() as session:
                for img_u in image_urls:
                    up_res = await WordPressPublisher.upload_media_from_url(session, img_u)
                    if up_res and up_res.get("url"):
                        wp_image_urls.append(up_res["url"])
                    else:
                        wp_image_urls.append(img_u)

        # Update draft image_urls reference to permanent URLs
        image_urls = wp_image_urls

        # 1. WordPress Digest Queueing
        if destinations.get("wordpress"):
            primary_img = wp_image_urls[0] if wp_image_urls else ""
            wp_html = format_wordpress_content(title, caption, hashtags, wp_image_urls, author_name, link_url)

            database.queue_for_website(
                interaction.guild.id,
                category,
                "newpost",
                author_name,
                wp_html,
                link_url,
                primary_img,
                interaction.user.id,
                hashtags
            )
            published_services.append("Queued for WordPress Website Digest (Category ID 8)")


        # 2. Bluesky Publish
        if destinations.get("bluesky"):
            bs_text = format_social_post(
                title=title,
                caption=caption,
                hashtags=hashtags,
                platform="bluesky",
                approved_summary=approved_summary,
                prefer_summary=bool(approved_summary)
            )
            bs_imgs = get_platform_images(image_urls, "bluesky")
            bs_success = await BlueskyPublisher.publish(author_name, bs_text, link_url, bs_imgs)
            if bs_success:
                published_services.append("Bluesky")

        # 3. Meta Platforms (Facebook, Instagram, Threads) via Make.com Webhook
        fb_enabled = destinations.get("facebook", False)
        ig_enabled = destinations.get("instagram", False)
        th_enabled = destinations.get("threads", False)

        if fb_enabled or ig_enabled or th_enabled:
            fb_text = format_social_post(title, caption, hashtags, "facebook", approved_summary, prefer_summary=False)
            ig_text = format_social_post(title, caption, hashtags, "instagram", approved_summary, prefer_summary=False)
            th_text = format_social_post(title, caption, hashtags, "threads", approved_summary, prefer_summary=bool(approved_summary))

            fb_imgs = get_platform_images(image_urls, "facebook")
            meta_images = list(fb_imgs)

            # Select target Webhook URL dynamically based on image presence
            if meta_images:
                target_webhook_url = Config.MAKE_WEBHOOK_MEDIA_URL or Config.MAKE_WEBHOOK_URL
            else:
                target_webhook_url = Config.MAKE_WEBHOOK_TEXT_URL or Config.MAKE_WEBHOOK_URL

            meta_payload = {
                "post_id": str(interaction.message.id if interaction.message else datetime.now().timestamp()),
                "author": author_name,
                "category": category,
                "raw_fields": {
                    "title": title,
                    "caption": caption,
                    "approved_summary": approved_summary or "",
                    "hashtags": hashtags
                },
                "formatted_text": {
                    "facebook": fb_text,
                    "instagram": ig_text,
                    "threads": th_text
                },
                "media": {
                    "photo_count": len(meta_images),
                    "single_photo_url": meta_images[0] if meta_images else "",
                    "image_urls": meta_images,
                    "facebook_photos": [{"type": "url", "url": u} for u in meta_images],
                    "instagram_photos": [{"media_type": "IMAGE", "image_url": u, "imageUrl": u, "url": u} for u in meta_images],
                    "link_url": link_url or ""
                },
                "target_platforms": {
                    "facebook": fb_enabled,
                    "instagram": ig_enabled,
                    "threads": th_enabled
                }
            }


            meta_success = await MetaPublisher.publish_via_make_webhook(meta_payload, target_url=target_webhook_url)

            if meta_success:
                published_services.append("Meta Platforms (Facebook, Instagram, Threads)")
            else:
                meta_webhook_failed = True

        # Build clean completion Embed
        summary_txt = ", ".join(published_services) if published_services else "None"
        embed = discord.Embed(
            title="Custom Post Approved & Published!",
            description=f"**Approved by:** {interaction.user.mention}\n**Drafted by:** {creator_mention}",
            color=discord.Color.green(),
            timestamp=datetime.now()
        )
        embed.add_field(name="Category", value=f"`{category}`", inline=True)
        embed.add_field(name="Published Destinations", value=summary_txt, inline=False)

        retry_view = RetryWebhookView(meta_payload) if (meta_webhook_failed and meta_payload) else None
        status_header = "**Post Approved & Dispatched!**"
        if meta_webhook_failed:
            status_header = "**Post Approved** (Warning: Make.com Webhook dispatch failed after retries)"
        
        try:
            await interaction.message.edit(content=status_header, embed=embed, view=retry_view)
        except Exception as e:
            logger.error(f"Error editing message after approval: {e}")

        # Clean up database record
        database.delete_pending_social_post(interaction.message.id)



class SocialQueueCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        """Register persistent views for the Social Queue when the cog is loaded."""
        self.bot.add_view(PeerReviewApprovalView(self.bot))

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """Stages deal alerts from #deal-alerts to the social media queue for admin review."""
        if not payload.guild_id or not Config.is_guild_allowed(payload.guild_id):
            return

        deal_channel_id = Config.get_deal_alerts_channel_id(payload.guild_id)
        if payload.channel_id != deal_channel_id or str(payload.emoji) not in ["📥", "📤"]:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return

        member = guild.get_member(payload.user_id)
        if not member or member.bot:
            return

        # Restrict to Admins or configured Deal Curator role
        admin_role_id = Config.get_admin_role_id(guild.id)
        deal_curator_role_id = Config.get_deal_curator_role_id(guild.id)
        user_roles = [r.id for r in member.roles]

        has_permission = (
            (admin_role_id > 0 and admin_role_id in user_roles) or
            (deal_curator_role_id > 0 and deal_curator_role_id in user_roles) or
            member.guild_permissions.administrator
        )

        if not has_permission:
            return

        channel = self.bot.get_channel(payload.channel_id)
        if not channel:
            return

        try:
            message = await channel.fetch_message(payload.message_id)
            if not message or message.author.bot:
                return

            if database.is_post_approved(message.id):
                return

            # Extract details for staged draft card
            caption = message.content or ""
            image_urls = []
            if message.attachments:
                for att in message.attachments:
                    if att.url:
                        image_urls.append(att.url)
            elif message.embeds and message.embeds[0].image and message.embeds[0].image.url:
                image_urls.append(message.embeds[0].image.url)

            title = f"{Config.LUG_NAME} Deal Alert"
            hashtags = f"#legodeals #afol {Config.LUG_DEFAULT_HASHTAGS}".strip()

            queue_channel_id = Config.get_queue_channel_id(guild.id)
            if queue_channel_id > 0:
                queue_channel = self.bot.get_channel(queue_channel_id)
                if queue_channel:
                    # Create NewPostControlView staged item
                    view = NewPostControlView(
                        creator=message.author,
                        bot=self.bot,
                        title=title,
                        caption=caption,
                        hashtags=hashtags,
                        link_url="",
                        image_urls=image_urls
                    )
                    view.category = "Deal Alert"

                    review_view = PeerReviewApprovalView(self.bot)
                    admin_role_id = Config.get_admin_role_id(guild.id)
                    ping_str = f"<@&{admin_role_id}>" if admin_role_id > 0 else "@here"

                    msg = await queue_channel.send(
                        content=f"{ping_str} **New Deal Alert Pending Admin Approval!** (Drafted by {message.author.mention}, queued by {member.mention})",
                        embed=view.build_embed(),
                        view=review_view
                    )
                    view.message = msg
                    
                    database.save_pending_social_post(
                        message_id=msg.id,
                        guild_id=guild.id,
                        creator_id=message.author.id,
                        title=title,
                        caption=caption,
                        hashtags=hashtags,
                        link_url="",
                        image_urls=image_urls,
                        category="Deal Alert",
                        destinations=view.destinations,
                        approved_summary=view.approved_summary
                    )

                    logger.info(f"Staged Deal Alert from {message.author.display_name} in #queue (ID: {msg.id})")
        except Exception as e:
            logger.error(f"Error staging Deal Alert from reaction: {e}")

    @commands.command(name="newpost")
    async def new_post_command(self, ctx: commands.Context, *, initial_text: Optional[str] = None):
        """Drafts a new custom post with category selection, platform toggles, and peer review."""
        if not Config.is_guild_allowed(ctx.guild.id):
            return

        # 2. Permission Guard
        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        contrib_role_id = Config.get_website_contributor_role_id(ctx.guild.id)
        user_role_ids = [r.id for r in ctx.author.roles]

        has_access = (
            (admin_role_id in user_role_ids) or
            (contrib_role_id > 0 and contrib_role_id in user_role_ids) or
            ctx.author.guild_permissions.administrator
        )

        if not has_access:
            await ctx.send("You do not have permission to draft new posts. Requires Admin or Website Contributor role.")
            return

        # Determine target queue channel for draft control panel
        queue_channel_id = Config.get_queue_channel_id(ctx.guild.id)
        queue_channel = ctx.guild.get_channel(queue_channel_id) if queue_channel_id > 0 else ctx.channel
        if not queue_channel:
            queue_channel = ctx.channel

        collected_image_urls = []


        # Target messages: inspect replied-to message first, then command message
        target_messages = [ctx.message]
        if ctx.message.reference:
            ref_msg = ctx.message.reference.resolved
            if not isinstance(ref_msg, discord.Message):
                try:
                    ref_msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
                except Exception:
                    ref_msg = None
            if ref_msg:
                target_messages.insert(0, ref_msg)

        # Pre-flight Attachment Validation
        for msg in target_messages:
            for att in msg.attachments:
                # Validate size <= 10MB
                if att.size > 10 * 1024 * 1024:
                    await ctx.send(f"{ctx.author.mention}, attachment `{att.filename}` exceeds the 10MB file size limit!")
                    return

                # Validate image content type/extension
                is_img = (att.content_type and att.content_type.startswith("image/")) or (att.filename and att.filename.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')))
                if is_img and att.url not in collected_image_urls:
                    collected_image_urls.append(att.url)

            for emb in msg.embeds:
                if emb.image and emb.image.url and emb.image.url not in collected_image_urls:
                    collected_image_urls.append(emb.image.url)
                if emb.thumbnail and emb.thumbnail.url and emb.thumbnail.url not in collected_image_urls:
                    collected_image_urls.append(emb.thumbnail.url)

        raw_image_urls = collected_image_urls[:10]  # Cap at 10 images max

        # Immediate Media Upload to WordPress Media Library
        permanent_image_urls = []
        if raw_image_urls:
            upload_notice = await ctx.send("Uploading attachments to WordPress Media Library...")
            async with aiohttp.ClientSession() as session:
                for img_u in raw_image_urls:
                    up_res = await WordPressPublisher.upload_media_from_url(session, img_u)
                    if up_res and up_res.get("url"):
                        permanent_image_urls.append(up_res["url"])
                    else:
                        permanent_image_urls.append(img_u)
            try:
                await upload_notice.delete()
            except Exception:
                pass

        caption = initial_text or ""
        if not caption and len(target_messages) > 1 and target_messages[0].content:
            caption = target_messages[0].content

        view = NewPostControlView(ctx.author, self.bot, caption=caption, image_urls=permanent_image_urls)

        embed = view.build_embed()
        msg = await ctx.send(embed=embed, view=view)
        view.message = msg

    @commands.command(name="website")
    async def website_digest_command(self, ctx: commands.Context):
        """Admin command: Compiles all pending WP digest items into a single categorized blog post on WordPress."""
        if not Config.is_guild_allowed(ctx.guild.id):
            return

        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        has_admin = (admin_role_id in [r.id for r in ctx.author.roles]) or ctx.author.guild_permissions.administrator
        if not has_admin:
            await ctx.send("Only Administrators can publish the website digest.")
            return

        status_msg = await ctx.send("Fetching pending queue items and compiling WordPress digest...")

        items = database.get_pending_website_digest_items(ctx.guild.id)
        if not items:
            await status_msg.edit(content="No pending items found in the website digest queue.")
            return

        await status_msg.edit(content=f"Publishing **{len(items)}** queued items to WordPress...")

        res = await WordPressPublisher.publish_digest(ctx.guild.name, items)
        if res:
            wp_post_id = res["wp_post_id"]
            live_link = res["link"]
            item_ids = [itm["id"] for itm in items]

            database.mark_website_digest_published(ctx.guild.id, item_ids, wp_post_id)

            embed = discord.Embed(
                title="WordPress Digest Published!",
                description=f"Successfully published **{len(items)}** community items to WordPress under Category ID {Config.WP_NEWS_CATEGORY_ID} (News)!",
                color=discord.Color.green(),
                timestamp=datetime.now()
            )
            embed.add_field(name="Live Blog Post URL", value=f"[View Article on WordPress]({live_link})", inline=False)
            embed.set_footer(text=f"Published by {ctx.author.display_name} | Post ID: {wp_post_id}")

            await status_msg.edit(content=None, embed=embed)
        else:
            await status_msg.edit(content="Failed to publish WordPress digest. Please check bot log files.")

async def setup(bot: commands.Bot):
    await bot.add_cog(SocialQueueCog(bot))
