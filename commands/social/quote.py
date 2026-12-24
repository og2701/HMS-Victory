import discord
from discord import app_commands
from config import ROLES
from lib.core.log_functions import create_quote_image

QUOTES_THREAD_ID = 1193950705355071539


async def _open_quotes_thread(client: discord.Client, guild: discord.Guild):
    """The Quotes thread, reopened if it went quiet. Discord archives idle threads, and archived
    ones drop out of the guild's cache, so a cache miss doesn't mean the thread is gone."""
    thread = guild.get_thread(QUOTES_THREAD_ID)
    if thread is None:
        try:
            thread = await client.fetch_channel(QUOTES_THREAD_ID)
        except discord.HTTPException as e:
            print(f"Error fetching the Quotes thread: {e}")
            return None
    if thread.archived:
        try:
            thread = await thread.edit(archived=False)
        except discord.HTTPException as e:
            print(f"Error reopening the Quotes thread: {e}")
            return None
    return thread


async def guard_quotes_thread(message: discord.Message) -> bool:
    """Keep typed messages in the Quotes thread to boosters and thread moderators; True if one was removed.

    Discord only lets thread moderators post in a locked thread and has no per-role setting for a
    single thread, so it stays unlocked and this does the gatekeeping. Quote Message is open to all."""
    if message.channel.id != QUOTES_THREAD_ID:
        return False
    member = message.author
    if any(r.id == ROLES.SERVER_BOOSTER for r in getattr(member, "roles", [])):
        return False
    if message.channel.permissions_for(member).manage_threads:
        return False
    try:
        await message.delete()
        await message.channel.send(
            f"{member.mention} only boosters can post in here. To add a quote, right click or hold a message, "
            "then Apps, then Quote Message.",
            delete_after=10, allowed_mentions=discord.AllowedMentions(users=[member]))
    except discord.HTTPException as e:
        print(f"Error guarding the Quotes thread: {e}")
    return True


async def handle_quote_context_menu(interaction: discord.Interaction, message: discord.Message):
    # Check if the message has content or attachments
    if not message.content and not message.attachments:
        await interaction.response.send_message("This message has nothing to quote.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    thread = await _open_quotes_thread(interaction.client, interaction.guild)
    if thread is None:
        await interaction.followup.send("Could not open the Quotes thread!", ephemeral=True)
        return

    try:
        image_buffer = await create_quote_image(interaction.client, message)
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"Error creating quote image: {e}")
        await interaction.followup.send("Failed to generate quote image.", ephemeral=True)
        return

    # Create the quote embed
    embed = discord.Embed(
        color=discord.Color.gold(),
        timestamp=message.created_at
    )
    
    embed.add_field(name="Original Message", value=f"[Jump to Message]({message.jump_url})")

    # Handle attachments that aren't images (since images are in the screenshot)
    has_image = any(a.content_type and a.content_type.startswith("image/") for a in message.attachments)
    if message.attachments and not has_image:
        embed.add_field(name="Attachment", value=message.attachments[0].url, inline=False)

    embed.set_image(url="attachment://quote.png")

    try:
        await thread.send(
            file=discord.File(image_buffer, filename="quote.png"),
            embed=embed
        )
        await interaction.followup.send("Message successfully quoted to the quotes thread!", ephemeral=True)
    except Exception as e:
        print(f"Error sending quote: {e}")
        await interaction.followup.send("Failed to send quote. Make sure the bot has permissions in that thread.", ephemeral=True)
