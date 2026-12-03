import discord
import logging
from typing import List, Dict, Any
from config import Config

logger = logging.getLogger("RVIS_MinifigViews")

class MinifigShowMoreView(discord.ui.View):
    def __init__(self, minifig_name: str, minifig_id: str, remaining_sets: List[Dict[str, Any]], total_sets_count: int):
        super().__init__(timeout=180)
        self.minifig_name = minifig_name
        self.minifig_id = minifig_id
        self.remaining_sets = remaining_sets
        self.total_sets_count = total_sets_count

        # Zero-emoji button label
        button_label = f"Show More Sets ({total_sets_count} total)"
        button = discord.ui.Button(
            label=button_label,
            style=discord.ButtonStyle.primary,
            custom_id="minifig_show_more"
        )
        button.callback = self.on_show_more_click
        self.add_item(button)

    async def on_show_more_click(self, interaction: discord.Interaction):
        """Callback triggered when user clicks the 'Show More Sets' button."""
        # Display next 3 sets (Sets 2, 3, and 4)
        sets_to_display = self.remaining_sets[:3]

        embed = discord.Embed(
            title=f"Additional Sets for {self.minifig_name} ({self.minifig_id})",
            description=f"Showing sets 2 through {1 + len(sets_to_display)} of {self.total_sets_count} total set appearances.",
            color=discord.Color.blue()
        )

        for idx, set_item in enumerate(sets_to_display, start=2):
            set_num = set_item.get("set_num", "N/A")
            name = set_item.get("name", "Unknown Set")
            year = set_item.get("year")
            year_str = f" ({year})" if year else ""
            brickset_url = f"https://brickset.com/sets/{set_num}"

            value_str = f"Release Year: {year_str.strip('()') if year_str else 'N/A'}\n[View Set on Brickset]({brickset_url})"
            embed.add_field(
                name=f"#{idx}. Set #{set_num}: {name}",
                value=value_str,
                inline=False
            )

        embed.set_footer(text=f"Minifigure ID: {self.minifig_id} | {Config.LUG_NAME} Brickset Integration")

        # Disable button after use
        for child in self.children:
            child.disabled = True

        await interaction.response.send_message(embed=embed, ephemeral=False)
        await interaction.message.edit(view=self)


class MinifigImageSelectView(discord.ui.View):
    def __init__(self, set_name: str, set_num: str, minifigs: List[Dict[str, Any]], set_theme: str = ""):
        super().__init__(timeout=180)
        self.set_name = set_name
        self.set_num = set_num
        self.minifigs = minifigs
        self.set_theme = set_theme

        options = []
        for idx, fig in enumerate(minifigs[:25]):
            name = fig.get("name", "Unknown Minifigure")
            qty = fig.get("quantity", 1)
            fig_num = fig.get("fig_num", f"fig_{idx}")
            label = f"{name[:90]} (x{qty})"
            options.append(discord.SelectOption(
                label=label,
                value=str(idx),
                description=f"View image for {fig_num}"[:100]
            ))

        select = discord.ui.Select(
            placeholder="Select a minifigure to view its image...",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="minifig_image_select"
        )
        select.callback = self.on_select_minifig
        self.add_item(select)

    async def on_select_minifig(self, interaction: discord.Interaction):
        """Callback triggered when a user selects a minifigure from the dropdown."""
        selected_idx = int(interaction.data["values"][0])
        fig = self.minifigs[selected_idx]

        fig_name = fig.get("name", "Unknown Minifigure")
        fig_num = fig.get("fig_num", "N/A")
        qty = fig.get("quantity", 1)
        img_url = fig.get("img_url", "")

        # Resolve standard catalog ID (e.g. 'ani025')
        catalog_id = fig.get("catalog_id")
        if not catalog_id:
            from utils.brickset_client import BricksetClient
            catalog_id = await BricksetClient.resolve_minifig_catalog_id(fig_name, self.set_theme)
            if catalog_id:
                fig["catalog_id"] = catalog_id

        embed = discord.Embed(
            title=f"Minifigure: {fig_name}",
            description=f"Included in **{self.set_name}** (#{self.set_num}) | Quantity: **{qty}**",
            color=discord.Color.gold()
        )

        display_id = catalog_id if catalog_id else fig_num
        embed.add_field(name="Minifigure ID", value=f"`{display_id}`", inline=True)

        if catalog_id:
            bricklink_url = f"https://www.bricklink.com/catalogPG.asp?M={catalog_id}&v=D&cID=N"
            embed.add_field(name="BrickLink Reference", value=f"[View Minifig #{catalog_id} on BrickLink]({bricklink_url})", inline=True)
        elif fig_num and not fig_num.startswith("fig-"):
            bricklink_url = f"https://www.bricklink.com/catalogPG.asp?M={fig_num}&v=D&cID=N"
            embed.add_field(name="BrickLink Reference", value=f"[View Minifig #{fig_num} on BrickLink]({bricklink_url})", inline=True)
        else:
            import urllib.parse
            search_url = f"https://www.bricklink.com/v2/search.page?q={urllib.parse.quote(fig_name)}"
            embed.add_field(name="BrickLink Reference", value=f"[Search '{fig_name}' on BrickLink]({search_url})", inline=True)

        if img_url:
            embed.set_image(url=img_url)

        embed.set_footer(text=f"Set #{self.set_num} | {Config.LUG_NAME} Minifigure Viewer")
        await interaction.response.send_message(embed=embed, ephemeral=False)

