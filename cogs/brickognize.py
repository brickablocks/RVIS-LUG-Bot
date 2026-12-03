import asyncio
import logging
import random
import aiohttp
import discord
import io
from datetime import datetime
from discord.ext import commands
from typing import Optional

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    Image = None
    HAS_PIL = False

from config import Config
import database
from engine.achievements import evaluate_user_achievements
from utils.announcer import dispatch_achievement_embed

logger = logging.getLogger("RVIS_BrickognizeCog")

def compress_image_for_api(img_bytes: bytes, max_dim: int = 1200, quality: int = 80) -> bytes:
    """Compresses large images to save egress bandwidth before sending to Brickognize."""
    if not HAS_PIL or not img_bytes:
        return img_bytes
    try:
        image = Image.open(io.BytesIO(img_bytes))
        if image.mode in ("RGBA", "P"):
            image = image.convert("RGB")
            
        orig_w, orig_h = image.size
        if orig_w > max_dim or orig_h > max_dim:
            if orig_w > orig_h:
                new_w = max_dim
                new_h = int(orig_h * (max_dim / orig_w))
            else:
                new_h = max_dim
                new_w = int(orig_w * (max_dim / orig_h))
            image = image.resize((new_w, new_h), Image.Resampling.LANCZOS)
            
        out_io = io.BytesIO()
        image.save(out_io, format="JPEG", quality=quality, optimize=True)
        return out_io.getvalue()
    except Exception as e:
        logger.error(f"Error compressing image with PIL: {e}")
        return img_bytes

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")

BRICKOGNIZE_NOT_FOUND_RESPONSES = [
    "zero Ghosts detected.",
    "I ran this through 50 convolution layers just to confirm you sent me a picture of literally nothing. Thanks.",
    "these are not your car keys. Where did you last see them?",
    'maybe say "pretty please" next time.',
    "but why is it always look up this part, brickognize. Never how are you...",
    "not a single stud in sight. Lord Business must’ve swept the place.",
    "that is not a hotdog.",
    "I found it, but I am not telling.",
    "that is a hotdog.",
    "wow. Nothing. We’re really making great progress today.",
    "per my earlier email, that piece does not exist in our database.",
    "have you tried turning me off and then back on again?",
    "I am an advanced computer vision model, not a magician.",
    "this is not the droid you are looking for.",
    "while that was a great photo... exactly of what, remains a mystery.",
    "try another angle, or perhaps a different piece?",
    "I've checked my database, but this particular brick seems to be playing hard to get.",
    "I'm stumped. Perhaps you can describe it to me?",
    "that part seems to be avoiding identification. Sneaky.",
    "that's a 404 brick error. Try again!",
    "I've seen that brick before, but I can't quite place it.",
    "I've got nothing. This brick is a mystery wrapped in an enigma, covered in ABS plastic.",
    "Maybe if you say please? Just kidding, computers aren't real.",
    "I've got nothing. Maybe try mood lighting?",
]

class BrickognizeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def announce_achievement(self, guild: discord.Guild, member: discord.Member, achievement, fallback_channel: Optional[discord.TextChannel] = None):
        """Announces an unlocked achievement to the designated achievement channel or fallback channel."""
        fields = [
            {"name": "Role Awarded", "value": f"`@{achievement.role_name}`", "inline": True},
            {"name": "Description", "value": achievement.get_description(), "inline": True}
        ]
        await dispatch_achievement_embed(
            guild=guild,
            bot=self.bot,
            member=member,
            title="Achievement Unlocked!",
            description=f"Congratulations {member.mention}! You've earned the **{achievement.name}** achievement!",
            color=achievement.role_color,
            fields=fields,
            fallback_channel=fallback_channel
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # Ignore bot messages and system messages
        if message.author.bot or not message.guild:
            return

        # Check environment guild scoping
        if not Config.is_guild_allowed(message.guild.id):
            return

        # Get configured channel ID for this guild
        brickognize_channel_id = Config.get_brickognize_channel_id(message.guild.id)
        if not brickognize_channel_id or message.channel.id != brickognize_channel_id:
            return

        # Check if TOS gating is enabled and user has agreed
        if Config.is_brickognize_tos_gating_enabled(message.guild.id):
            tos_status = database.get_brickognize_tos_status(message.guild.id, message.author.id)
            if tos_status != "AGREED":
                try:
                    await message.delete()
                    from ui.brickognize_tos_views import BrickognizeTOSPersistentLaunchView
                    await message.channel.send(
                        f"{message.author.mention}, you must accept the **Brickognize Terms of Service** before uploading images for LEGO identification. Click the button below to review terms and enable posting!",
                        view=BrickognizeTOSPersistentLaunchView(),
                        delete_after=30
                    )
                except discord.Forbidden:
                    logger.warning(f"Missing permissions to delete message or send warning in #{message.channel.name}")
                except Exception as e:
                    logger.error(f"Error handling unverified TOS message in #{message.channel.name}: {e}")
                return

        # Check if message contains image attachments
        image_attachments = [
            att for att in message.attachments
            if (att.content_type and att.content_type.startswith("image/"))
            or att.filename.lower().endswith(IMAGE_EXTENSIONS)
        ]

        if not image_attachments:
            # Delete non-image message and issue 10-second temporary warning
            try:
                await message.delete()
                warning = await message.channel.send(
                    f"{message.author.mention}, the **#{message.channel.name}** channel is strictly reserved for image uploads for LEGO identification. Please upload an image!",
                    delete_after=10
                )
            except discord.Forbidden:
                logger.warning(f"Missing permissions to delete message or send warning in #{message.channel.name}")
            except Exception as e:
                logger.error(f"Error handling non-image message in #{message.channel.name}: {e}")
            return

        # Process image identification with Brickognize API
        target_attachments = image_attachments[:Config.BRICKOGNIZE_MULTI_IMAGE_LIMIT]
        total_images = len(target_attachments)
        has_mentioned = False

        for idx, attachment in enumerate(target_attachments, start=1):
            mention_author = not has_mentioned
            if idx > 1 and Config.BRICKOGNIZE_REQUEST_DELAY > 0:
                await asyncio.sleep(Config.BRICKOGNIZE_REQUEST_DELAY)

            try:
                async with message.channel.typing():
                    img_bytes = await attachment.read()
                    img_bytes = compress_image_for_api(img_bytes)

                    form = aiohttp.FormData()
                    form.add_field(
                        "query_image",
                        img_bytes,
                        filename="image.jpg",
                        content_type="image/jpeg"
                    )

                    async with aiohttp.ClientSession() as session:
                        async with session.post(
                            "https://api.brickognize.com/predict/?predict_color=true",
                            data=form,
                            timeout=20
                        ) as resp:
                            if resp.status != 200:
                                logger.error(f"Brickognize API HTTP Error: {resp.status}")
                                if total_images > 1:
                                    await message.reply(
                                        f"**Image {idx} of {total_images}**: Brickognize API returned status code `{resp.status}`.",
                                        mention_author=mention_author
                                    )
                                else:
                                    await message.reply(
                                        f"**Brickognize API Error**: Service returned status code `{resp.status}`. Please try again later.",
                                        mention_author=mention_author
                                    )
                                has_mentioned = True
                                continue

                            data = await resp.json()
                            items = data.get("items", [])
                            colors = data.get("colors", [])

                            if not items:
                                reason = random.choice(BRICKOGNIZE_NOT_FOUND_RESPONSES)
                                if total_images > 1:
                                    display_target = message.author.mention if mention_author else message.author.display_name
                                    await message.reply(
                                        f"**Image {idx} of {total_images}**: Sorry {display_target}, {reason}",
                                        mention_author=mention_author
                                    )
                                else:
                                    await message.reply(
                                        f"Sorry {message.author.mention}, {reason}",
                                        mention_author=mention_author
                                    )
                                has_mentioned = True
                                continue

                            # Top match details
                            top = items[0]
                            item_id = top.get("id", "N/A")
                            item_name = top.get("name", "Unknown Item")
                            category = top.get("category", "N/A")
                            item_type = top.get("type", "N/A")
                            score = top.get("score", 0.0)
                            score_pct = f"{score * 100:.1f}%"
                            img_url = top.get("img_url", "")

                            # Extract Color prediction if confidence > 70% (0.70)
                            predicted_color_name = None
                            predicted_color_id = None
                            color_confidence = 0.0

                            if colors:
                                top_color = colors[0]
                                color_confidence = top_color.get("score", 0.0)
                                if color_confidence >= 0.70:
                                    predicted_color_name = top_color.get("name") or top_color.get("color_name")
                                    predicted_color_id = top_color.get("id") or top_color.get("color_id")

                            is_part = item_type.lower() in ["part", "element"]
                            target_color_id = str(predicted_color_id) if (is_part and predicted_color_id) else "0"
                            should_fetch_price = (item_id != "N/A")

                            # Role & Owner Authorization Check
                            user_id = message.author.id
                            is_owner = (user_id == Config.OWNER_DISCORD_ID)
                            elevated_role_id = Config.get_elevated_role_id(message.guild.id if message.guild else None)
                            has_elevated_role = is_owner or (
                                isinstance(message.author, discord.Member) and
                                any(r.id == elevated_role_id or r.name.lower() == "recognized lug member" for r in message.author.roles)
                            )

                            # Fetch Price Guide via SQLite 2-Day Cache or API4Bricks
                            price_data = None

                            if should_fetch_price and item_id != "N/A":
                                # 1. Check 2-day SQLite cache
                                price_data = database.get_cached_priceguide(item_id, target_color_id, item_type, max_age_days=2)

                                # 2. If not in cache, fetch via API4Bricks
                                if not price_data:
                                    from router.api4bricks_api import API4BricksRouter
                                    g_id = str(message.guild.id) if message.guild else None
                                    g_name = str(message.guild.name) if message.guild else None
                                    m_count = message.guild.member_count if message.guild else None
                                    price_data = await API4BricksRouter.fetch_us_price_guide(
                                        item_id, target_color_id, item_type,
                                        guild_id=g_id, guild_name=g_name, member_count=m_count
                                    )
                                    if price_data:
                                        database.save_cached_priceguide(item_id, target_color_id, item_type, price_data)

                            # Extract or construct direct BrickLink Price Guide / Catalog URL
                            bricklink_url = None
                            for site in top.get("external_sites", []):
                                if site.get("name", "").lower() == "bricklink":
                                    bricklink_url = site.get("url")
                                    break

                            if item_id != "N/A":
                                it_lower = item_type.lower()
                                if it_lower in ["minifig", "minifigure", "figure", "fig", "m"]:
                                    bricklink_url = f"https://www.bricklink.com/catalogPG.asp?M={item_id}&v=D&cID=N"
                                elif it_lower in ["set", "sets", "building set", "s"]:
                                    bricklink_url = f"https://www.bricklink.com/catalogPG.asp?S={item_id}&v=D&cID=N"
                                elif it_lower in ["gear", "apparel", "keychain", "g"]:
                                    bricklink_url = f"https://www.bricklink.com/catalogPG.asp?G={item_id}&v=D&cID=N"
                                elif it_lower in ["book", "books", "b"]:
                                    bricklink_url = f"https://www.bricklink.com/catalogPG.asp?B={item_id}&v=D&cID=N"
                                elif it_lower in ["instruction", "instructions", "i"]:
                                    bricklink_url = f"https://www.bricklink.com/catalogPG.asp?I={item_id}&v=D&cID=N"
                                elif is_part and predicted_color_id and color_confidence >= 0.70:
                                    bricklink_url = f"https://www.bricklink.com/catalogPG.asp?P={item_id}&colorID={predicted_color_id}&viewExclude=N&v=D&cID=N"
                                elif not bricklink_url:
                                    item_type_code = "P" if is_part else "S"
                                    bricklink_url = f"https://www.bricklink.com/v2/catalog/catalogitem.page?{item_type_code}={item_id}"

                            embed = discord.Embed(
                                title=f"LEGO Identified: {item_name}",
                                color=discord.Color.gold(),
                                description=f"**Primary Match Confidence:** `{score_pct}`"
                            )

                            if img_url:
                                embed.set_thumbnail(url=img_url)

                            embed.add_field(name="Item ID", value=f"`{item_id}`", inline=True)
                            embed.add_field(name="Type", value=f"`{item_type.title()}`", inline=True)
                            embed.add_field(name="Category", value=f"`{category}`", inline=True)

                            if is_part and predicted_color_name and color_confidence >= 0.70:
                                color_score_pct = f"{color_confidence * 100:.1f}%"
                                embed.add_field(name="Predicted Color", value=f"**{predicted_color_name}** (`{color_score_pct}`)", inline=True)

                            if bricklink_url:
                                if is_part and predicted_color_name and color_confidence >= 0.70:
                                    ref_label = f"View Part #{item_id} ({predicted_color_name}) Price Guide on BrickLink"
                                elif not is_part:
                                    ref_label = f"View {item_type.title()} #{item_id} Price Guide on BrickLink"
                                else:
                                    ref_label = f"View Part #{item_id} on BrickLink"

                                embed.add_field(
                                    name="BrickLink Reference",
                                    value=f"[{ref_label}]({bricklink_url})",
                                    inline=False
                                )

                            if price_data:
                                past_new = price_data.get('past_6mo_new', 'N/A')
                                cur_new = price_data.get('current_new', 'N/A')
                                wtd_new = price_data.get('wtd_median_new', 'N/A')
                                past_used = price_data.get('past_6mo_used', 'N/A')
                                cur_used = price_data.get('current_used', 'N/A')
                                wtd_used = price_data.get('wtd_median_used', 'N/A')

                                table_text = (
                                    "```text\n"
                                    "     | 6-Mon    | Current   | Sold\n"
                                    "Cond | Avg      | Stock Avg | Wtd Med\n"
                                    "-----+----------+-----------+--------\n"
                                    f"New  | {past_new:<8} | {cur_new:<9} | {wtd_new:<7}\n"
                                    f"Used | {past_used:<8} | {cur_used:<9} | {wtd_used:<7}\n"
                                    "```"
                                )
                                embed.add_field(
                                    name="Market Price Averages",
                                    value=table_text,
                                    inline=False
                                )



                            # Alternate match candidates
                            if len(items) > 1:
                                alternates = []
                                for alt in items[1:4]:
                                    alt_id = alt.get("id", "N/A")
                                    alt_name = alt.get("name", "Unknown")
                                    alt_score = alt.get("score", 0.0)
                                    alternates.append(f"• **#{alt_id}** - {alt_name} (`{alt_score * 100:.1f}%`)")
                                embed.add_field(
                                    name="Other Top Candidates",
                                    value="\n".join(alternates),
                                    inline=False
                                )

                            # Check if Brickset integration is enabled for this guild
                            use_brickset = Config.is_feature_enabled("BRICKSET_INTEGRATION", message.guild.id if message.guild else None)
                            view_to_attach = None

                            if use_brickset and item_id != "N/A":
                                from utils.brickset_client import BricksetClient
                                from utils.rebrickable_client import RebrickableClient
                                from ui.minifig_views import MinifigShowMoreView

                                it_lower = item_type.lower()
                                if it_lower in ["set", "sets", "building set", "s"]:
                                    set_details = await BricksetClient.get_set_details(item_id)
                                    if set_details:
                                        pieces = set_details.get("pieces")
                                        theme = set_details.get("theme", "")
                                        subtheme = set_details.get("subtheme", "")
                                        year = set_details.get("year")
                                        legocom = set_details.get("LEGOCom", {})
                                        us_price = legocom.get("US", {}).get("retailPrice")
                                        ca_price = legocom.get("CA", {}).get("retailPrice")
                                        uk_price = legocom.get("UK", {}).get("retailPrice")
                                        de_price = legocom.get("DE", {}).get("retailPrice")
                                        pkg_type = set_details.get("packagingType", "")
                                        exit_date = set_details.get("exitDate")
                                        high_res_img = set_details.get("image", {}).get("imageURL")

                                        if high_res_img:
                                            embed.set_thumbnail(url=high_res_img)

                                        specs = []
                                        if pieces: specs.append(f"• **Pieces:** {pieces:,}")
                                        if us_price:
                                            specs.append(f"• **MSRP:** ${us_price:.2f}")
                                        elif ca_price:
                                            specs.append(f"• **MSRP:** ${ca_price:.2f} (CAD)")
                                        elif uk_price:
                                            specs.append(f"• **MSRP:** £{uk_price:.2f}")
                                        elif de_price:
                                            specs.append(f"• **MSRP:** €{de_price:.2f}")
                                        elif pkg_type and pkg_type.lower() in ["polybag", "foil pack", "box - promo"]:
                                            specs.append(f"• **MSRP:** Promotional / {pkg_type.title()} (No Retail MSRP)")
                                        else:
                                            specs.append("• **MSRP:** Promotional / N/A")

                                        if year: specs.append(f"• **Release Year:** {year}")
                                        if theme: specs.append(f"• **Theme:** {theme}" + (f" ({subtheme})" if subtheme else ""))
                                        if exit_date:
                                            specs.append(f"• **Retirement Date:** {exit_date[:10]}")

                                        if specs:
                                            embed.add_field(name="Set Specifications", value="\n".join(specs), inline=False)

                                        # Fetch PDF Instructions
                                        instructions = await BricksetClient.get_instructions(item_id)
                                        if instructions:
                                            inst_links = []
                                            for idx, inst in enumerate(instructions[:3], start=1):
                                                pdf_url = inst.get("URL", "")
                                                desc = inst.get("description", f"Instruction Booklet #{idx}")
                                                if pdf_url:
                                                    inst_links.append(f"• [{desc}]({pdf_url})")

                                            embed.add_field(
                                                name="Building Instructions",
                                                value="\n".join(inst_links) if inst_links else f"[View Instructions on Brickset](https://brickset.com/sets/{item_id})",
                                                inline=False
                                            )
                                        else:
                                            embed.add_field(
                                                name="Building Instructions",
                                                value=f"[View Instructions Page on Brickset](https://brickset.com/sets/{item_id})",
                                                inline=False
                                            )

                                        # Fetch Minifigures included in set
                                        set_minifigs = await RebrickableClient.get_minifigs_in_set(item_id)
                                        if set_minifigs:
                                            fig_lines = []
                                            for fig in set_minifigs[:5]:
                                                fig_name = fig.get("name", "Unknown Minifig")
                                                qty = fig.get("quantity", 1)
                                                img_url = fig.get("img_url", "")
                                                if img_url:
                                                    fig_lines.append(f"• [{fig_name}]({img_url}) (x{qty})")
                                                else:
                                                    fig_lines.append(f"• **{fig_name}** (x{qty})")

                                            if len(set_minifigs) > 5:
                                                fig_lines.append(f"*...and {len(set_minifigs) - 5} more minifigure(s)*")

                                            fig_lines.append("\n*Select a minifigure from the dropdown below to view its image.*")

                                            embed.add_field(
                                                name=f"Included Minifigures ({len(set_minifigs)} Total)",
                                                value="\n".join(fig_lines),
                                                inline=False
                                            )

                                            from ui.minifig_views import MinifigImageSelectView
                                            view_to_attach = MinifigImageSelectView(
                                                set_name=item_name,
                                                set_num=item_id,
                                                minifigs=set_minifigs,
                                                set_theme=theme if 'theme' in locals() else ""
                                            )

                                elif it_lower in ["minifig", "minifigure", "figure", "fig", "m"]:
                                    appearing_sets = await RebrickableClient.get_sets_for_minifig(item_id, item_name, category=category)
                                    if appearing_sets:
                                        top_set = appearing_sets[0]
                                        top_num = top_set.get("set_num", "N/A")
                                        top_name = top_set.get("name", "Unknown Set")
                                        top_year = top_set.get("year")
                                        year_str = f" ({top_year})" if top_year else ""

                                        embed.add_field(
                                            name="Most Recent Set Appearance",
                                            value=f"Set #{top_num}: **{top_name}**{year_str}\n[View Set on Brickset](https://brickset.com/sets/{top_num})",
                                            inline=False
                                        )

                                        if len(appearing_sets) > 1:
                                            view_to_attach = MinifigShowMoreView(
                                                minifig_name=item_name,
                                                minifig_id=item_id,
                                                remaining_sets=appearing_sets[1:],
                                                total_sets_count=len(appearing_sets)
                                            )

                            embed.add_field(
                                name="Data Sources",
                                value="Identified by [Brickognize](https://brickognize.com) | Metadata by [Rebrickable](https://rebrickable.com) & [Brickset](https://brickset.com) | Pricing by [API4Bricks](https://api4bricks.com)",
                                inline=False
                            )

                            if total_images > 1:
                                embed.set_footer(
                                    text=f"Image {idx} of {total_images} | Uploaded by {message.author.display_name}",
                                    icon_url=message.author.display_avatar.url
                                )
                            else:
                                embed.set_footer(
                                    text=f"Uploaded by {message.author.display_name}",
                                    icon_url=message.author.display_avatar.url
                                )

                            if view_to_attach:
                                await message.reply(embed=embed, view=view_to_attach, mention_author=mention_author)
                            else:
                                await message.reply(embed=embed, mention_author=mention_author)
                            has_mentioned = True

                            # Record brickognize usage & evaluate achievement
                            database.record_brickognize_use(message.guild.id, message.author.id)
                            stats = database.get_user_stats(message.guild.id, message.author.id)
                            if stats:
                                unlocked = await evaluate_user_achievements(message.guild, message.author, stats)
                                for ach in unlocked:
                                    await self.announce_achievement(message.guild, message.author, ach, message.channel)

            except asyncio.TimeoutError:
                logger.warning(f"Brickognize API request timed out for image {idx}/{total_images}.")
                if total_images > 1:
                    await message.reply(
                        f"**Image {idx} of {total_images}**: Brickognize API timed out while processing this image.",
                        mention_author=mention_author
                    )
                else:
                    await message.reply("Brickognize API timed out while processing your image. Please try again.", mention_author=mention_author)
                has_mentioned = True
            except Exception as e:
                logger.error(f"Error processing image {idx}/{total_images} with Brickognize API: {e}", exc_info=True)
                if total_images > 1:
                    await message.reply(
                        f"**Image {idx} of {total_images}**: An unexpected error occurred while communicating with the Brickognize API.",
                        mention_author=mention_author
                    )
                else:
                    await message.reply("An unexpected error occurred while communicating with the Brickognize API.", mention_author=mention_author)
                has_mentioned = True

    @commands.hybrid_command(
        name="setup_brickognize_panel",
        description="Deploys the persistent Brickognize TOS enablement panel in #brickognize."
    )
    async def setup_brickognize_panel(self, ctx: commands.Context):
        """Deploys the persistent Brickognize TOS enablement panel in the configured channel."""
        if not ctx.guild or not Config.is_guild_allowed(ctx.guild.id):
            if ctx.interaction:
                await ctx.interaction.response.send_message("Bot is restricted in this environment.", ephemeral=True)
            else:
                await ctx.send("Bot is restricted in this environment.")
            return

        # Owner / Admin restriction check
        admin_role_id = Config.get_admin_role_id(ctx.guild.id)
        is_owner = (ctx.author.id == Config.OWNER_DISCORD_ID)
        is_admin = is_owner or any(r.id == admin_role_id for r in getattr(ctx.author, "roles", []))

        if not is_admin:
            if ctx.interaction:
                await ctx.interaction.response.send_message("You must be a server administrator to deploy this panel.", ephemeral=True)
            else:
                await ctx.send("You must be a server administrator to deploy this panel.")
            return

        channel_id = Config.get_brickognize_channel_id(ctx.guild.id)
        channel = ctx.guild.get_channel(channel_id) if channel_id else None

        if not channel:
            if ctx.interaction:
                await ctx.interaction.response.send_message("Brickognize channel is not properly configured.", ephemeral=True)
            else:
                await ctx.send("Brickognize channel is not properly configured.")
            return

        from ui.brickognize_tos_views import BrickognizeTOSPersistentLaunchView

        embed = discord.Embed(
            title="Brickognize Image Identification",
            description=(
                "Welcome to the **#brickognize** channel! Upload an image of a LEGO part, set, or minifigure to instantly identify it and fetch live market price guides.\n\n"
                "Before uploading images, you must accept the **Brickognize Terms of Service**."
            ),
            color=discord.Color.gold()
        )
        embed.set_footer(text="Click the button below to review terms and enable posting.")

        view = BrickognizeTOSPersistentLaunchView()
        await channel.send(embed=embed, view=view)

        if ctx.interaction:
            await ctx.interaction.response.send_message(f"Brickognize TOS panel deployed to {channel.mention}.", ephemeral=True)
        else:
            await ctx.send(f"Brickognize TOS panel deployed to {channel.mention}.")

    @commands.hybrid_command(
        name="brickognize_tos",
        description="Opens the Brickognize Terms of Service agreement panel."
    )
    async def brickognize_tos_command(self, ctx: commands.Context):
        """Opens the Brickognize TOS review panel ephemerally."""
        if not ctx.guild or not Config.is_guild_allowed(ctx.guild.id):
            if ctx.interaction:
                await ctx.interaction.response.send_message("Bot is restricted in this environment.", ephemeral=True)
            else:
                await ctx.send("Bot is restricted in this environment.")
            return

        from ui.brickognize_tos_views import BrickognizeTOSChoiceView

        embed = discord.Embed(
            title="Brickognize Terms of Service",
            description=Config.BRICKOGNIZE_TOS_TEXT,
            color=discord.Color.blue()
        )
        embed.set_footer(text="Read full terms at brickognize.com/terms-of-service")

        choice_view = BrickognizeTOSChoiceView()
        if ctx.interaction:
            await ctx.interaction.response.send_message(embed=embed, view=choice_view, ephemeral=True)
        else:
            await ctx.send(embed=embed, view=choice_view)

async def setup(bot: commands.Bot):
    from ui.brickognize_tos_views import BrickognizeTOSPersistentLaunchView
    bot.add_view(BrickognizeTOSPersistentLaunchView())
    await bot.add_cog(BrickognizeCog(bot))

