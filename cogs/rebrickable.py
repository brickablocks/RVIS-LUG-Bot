import discord
import logging
from datetime import datetime
from discord.ext import commands
from typing import Optional

from config import Config
from utils.rebrickable_client import RebrickableClient

logger = logging.getLogger("RVIS_RebrickableCog")

class RebrickableCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="set")
    async def set_details_command(self, ctx: commands.Context, set_num: Optional[str] = None):
        """Displays details for a LEGO set (e.g. !set 41075-1 or !set 41075)."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not set_num:
            await ctx.send("Please specify a LEGO set number. Example: `!set 41075-1`")
            return

        status_msg = await ctx.send(f"Fetching details for LEGO Set `{set_num}` from Rebrickable...")

        formatted_num = RebrickableClient.format_set_num(set_num)
        set_data = await RebrickableClient.get_set_details(formatted_num)

        if not set_data:
            await status_msg.edit(content=f"Could not find LEGO set `{formatted_num}` on Rebrickable. Please check the set number.")
            return

        name = set_data.get("name", "Unknown Set")
        year = set_data.get("year", "N/A")
        num_parts = set_data.get("num_parts", 0)
        img_url = set_data.get("set_img_url")
        set_url = set_data.get("set_url", f"https://rebrickable.com/sets/{formatted_num}/")

        embed = discord.Embed(
            title=f"LEGO Set Details: {name} ({formatted_num})",
            url=set_url,
            color=discord.Color.red(),
            timestamp=datetime.now()
        )

        if img_url:
            embed.set_thumbnail(url=img_url)

        embed.add_field(name="Set Number", value=f"`{formatted_num}`", inline=True)
        embed.add_field(name="Release Year", value=f"**{year}**", inline=True)
        embed.add_field(name="Piece Count", value=f"**{num_parts:,} parts**", inline=True)
        embed.add_field(name="Rebrickable Page", value=f"[View on Rebrickable.com]({set_url})", inline=False)

        embed.set_footer(text=f"Server: {ctx.guild.name} | Rebrickable API Integration")

        await status_msg.edit(content=None, embed=embed)

    @commands.command(name="setfigs")
    async def set_minifigs_command(self, ctx: commands.Context, set_num: Optional[str] = None):
        """Displays the minifigures included in a LEGO set (e.g. !setfigs 41075-1)."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not set_num:
            await ctx.send("Please specify a LEGO set number. Example: `!setfigs 41075-1`")
            return

        formatted_num = RebrickableClient.format_set_num(set_num)
        status_msg = await ctx.send(f"Fetching minifigures for LEGO Set `{formatted_num}` from Rebrickable...")

        set_data = await RebrickableClient.get_set_details(formatted_num)
        minifigs = await RebrickableClient.get_set_minifigs(formatted_num)

        if minifigs is None:
            await status_msg.edit(content=f"Could not find minifigure data for LEGO set `{formatted_num}` on Rebrickable.")
            return

        set_name = set_data.get("name", formatted_num) if set_data else formatted_num
        set_url = set_data.get("set_url", f"https://rebrickable.com/sets/{formatted_num}/") if set_data else f"https://rebrickable.com/sets/{formatted_num}/"
        set_img = set_data.get("set_img_url") if set_data else None

        if not minifigs:
            embed = discord.Embed(
                title=f"Minifigures in {set_name} ({formatted_num})",
                description=f"No minifigures are listed for set **{formatted_num}** in the Rebrickable database.",
                color=discord.Color.gold(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {ctx.guild.name} | Rebrickable API Integration")
            await status_msg.edit(content=None, embed=embed)
            return

        embeds_list = []

        # 1. Header Summary Embed
        header_embed = discord.Embed(
            title=f"Minifigures in {set_name} ({formatted_num})",
            url=set_url,
            description=f"Found **{len(minifigs)}** unique minifigure(s) in set **{formatted_num}**:",
            color=discord.Color.gold(),
            timestamp=datetime.now()
        )
        if set_img:
            header_embed.set_thumbnail(url=set_img)
        header_embed.set_footer(text=f"Server: {ctx.guild.name} | Rebrickable API Integration")
        embeds_list.append(header_embed)

        # 2. Individual Embed per Minifigure (up to 9 to stay under Discord's 10 embed limit)
        max_figs = 9
        for fig in minifigs[:max_figs]:
            fig_num = fig.get("set_num", "N/A")
            fig_name = fig.get("name", "Unknown Minifig")
            quantity = fig.get("quantity", 1)
            fig_img = fig.get("set_img_url")

            fig_embed = discord.Embed(
                title=fig_name,
                description=f"• **Minifig ID**: `{fig_num}`\n• **Quantity**: `{quantity}`",
                color=discord.Color.gold()
            )
            if fig_img:
                fig_embed.set_thumbnail(url=fig_img)
            embeds_list.append(fig_embed)

        if len(minifigs) > max_figs:
            overflow_embed = discord.Embed(
                description=f"*...and {len(minifigs) - max_figs} more minifigure(s) on [Rebrickable]({set_url})*",
                color=discord.Color.gold()
            )
            if len(embeds_list) < 10:
                embeds_list.append(overflow_embed)

        await status_msg.edit(content=None, embeds=embeds_list)

    @commands.command(name="alternates", aliases=["alterrnates"])
    async def set_alternates_command(self, ctx: commands.Context, set_num: Optional[str] = None):
        """Displays alternate MOC builds for a LEGO set (e.g. !alternates 41075-1)."""
        if not Config.is_guild_allowed(ctx.guild.id):
            await ctx.send("Bot is in Testing Mode and restricted to the test server.")
            return

        if not set_num:
            await ctx.send("Please specify a LEGO set number. Example: `!alternates 41075-1`")
            return

        formatted_num = RebrickableClient.format_set_num(set_num)
        status_msg = await ctx.send(f"Fetching alternate builds for LEGO Set `{formatted_num}` from Rebrickable...")

        set_data = await RebrickableClient.get_set_details(formatted_num)
        alternates = await RebrickableClient.get_set_alternates(formatted_num)

        if alternates is None:
            await status_msg.edit(content=f"Could not find alternate build data for LEGO set `{formatted_num}` on Rebrickable.")
            return

        set_name = set_data.get("name", formatted_num) if set_data else formatted_num
        set_url = set_data.get("set_url", f"https://rebrickable.com/sets/{formatted_num}/") if set_data else f"https://rebrickable.com/sets/{formatted_num}/"

        if not alternates:
            embed = discord.Embed(
                title=f"Alternate Builds: {set_name} ({formatted_num})",
                description=f"No alternate MOC builds are listed for set **{formatted_num}** in the Rebrickable database.",
                color=discord.Color.purple(),
                timestamp=datetime.now()
            )
            embed.set_footer(text=f"Server: {ctx.guild.name} | Rebrickable API Integration")
            await status_msg.edit(content=None, embed=embed)
            return

        embed = discord.Embed(
            title=f"Alternate Builds: {set_name} ({formatted_num})",
            url=set_url,
            description=f"Found **{len(alternates)}** alternate MOC build(s) designable from set **{formatted_num}**:",
            color=discord.Color.purple(),
            timestamp=datetime.now()
        )

        first_moc_img = None
        for moc in alternates[:8]:  # Up to 8 alternate builds per embed
            moc_num = moc.get("set_num", "N/A")
            moc_name = moc.get("name", "Alternate Build")
            designer = moc.get("designer_name", "Unknown Designer")
            num_parts = moc.get("num_parts", 0)
            moc_url = moc.get("url", f"https://rebrickable.com/mocs/{moc_num}/")
            moc_img = moc.get("moc_img_url")
            if moc_img and not first_moc_img:
                first_moc_img = moc_img

            embed.add_field(
                name=f"{moc_name}",
                value=f"• **Designer**: {designer}\n• **Parts**: `{num_parts:,}`\n• **Link**: [View MOC on Rebrickable]({moc_url})",
                inline=False
            )

        if len(alternates) > 8:
            embed.add_field(name="More Alternate Builds", value=f"*...and {len(alternates) - 8} more alternate builds on Rebrickable*", inline=False)

        if first_moc_img:
            embed.set_thumbnail(url=first_moc_img)

        embed.set_footer(text=f"Server: {ctx.guild.name} | Rebrickable API Integration")

        await status_msg.edit(content=None, embed=embed)

async def setup(bot: commands.Bot):
    await bot.add_cog(RebrickableCog(bot))
