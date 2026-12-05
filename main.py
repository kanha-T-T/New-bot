
import discord
from discord.ext import commands, tasks
from discord import app_commands
import aiosqlite
import asyncio
import random
import datetime
import os
import json
import re
import io
from collections import defaultdict, deque

# ==============================
# VEXORA CONFIGURATION
# ==============================

TOKEN = os.getenv("DISCORD_TOKEN")
BOT_NAME = "Vexora"
PREFIX = "!"
DB_NAME = "vexora.db"

RED = discord.Color.from_rgb(220, 20, 60)
BLACK = discord.Color.from_rgb(20, 20, 20)

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.guilds = True
intents.reactions = True
intents.presences = True

bot = commands.Bot(
    command_prefix=commands.when_mentioned_or(PREFIX),
    intents=intents,
    help_command=None
)

tree = bot.tree

# ==============================
# DATABASE
# ==============================

async def setup_database():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS warnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            user_id INTEGER,
            moderator_id INTEGER,
            reason TEXT,
            created_at TEXT
        );

        CREATE TABLE IF NOT EXISTS config (
            guild_id INTEGER PRIMARY KEY,
            welcome_channel INTEGER,
            goodbye_channel INTEGER,
            log_channel INTEGER,
            autorole INTEGER,
            welcome_message TEXT,
            goodbye_message TEXT,
            anti_link INTEGER DEFAULT 0,
            anti_spam INTEGER DEFAULT 0,
            level_channel INTEGER,
            ticket_category INTEGER
        );

        CREATE TABLE IF NOT EXISTS economy (
            guild_id INTEGER,
            user_id INTEGER,
            wallet INTEGER DEFAULT 0,
            bank INTEGER DEFAULT 0,
            last_daily TEXT,
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS levels (
            guild_id INTEGER,
            user_id INTEGER,
            xp INTEGER DEFAULT 0,
            level INTEGER DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            channel_id INTEGER,
            user_id INTEGER,
            claimed_by INTEGER,
            status TEXT DEFAULT 'open',
            created_at TEXT
        );

        CREATE TABLE IF NOT EXISTS suggestions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            user_id INTEGER,
            suggestion TEXT,
            status TEXT DEFAULT 'pending'
        );

        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            channel_id INTEGER,
            reminder TEXT,
            remind_at TEXT
        );

        CREATE TABLE IF NOT EXISTS afk (
            guild_id INTEGER,
            user_id INTEGER,
            reason TEXT,
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS inventory (
            guild_id INTEGER,
            user_id INTEGER,
            item TEXT,
            quantity INTEGER DEFAULT 1
        );
        """)
        await db.commit()


# ==============================
# EMBED HELPERS
# ==============================

def vex_embed(title, description=None):
    embed = discord.Embed(
        title=f"🔴 {title}",
        description=description or "",
        color=RED,
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    embed.set_footer(text="Vexora • Ultimate Discord Bot")
    return embed


async def send_log(guild, title, description):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT log_channel FROM config WHERE guild_id = ?",
            (guild.id,)
        ) as cursor:
            row = await cursor.fetchone()

    if row and row[0]:
        channel = guild.get_channel(row[0])
        if channel:
            try:
                await channel.send(
                    embed=vex_embed(title, description)
                )
            except discord.HTTPException:
                pass


async def get_config(guild_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT * FROM config WHERE guild_id = ?",
            (guild_id,)
        ) as cursor:
            return await cursor.fetchone()


async def ensure_economy(guild_id, user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO economy
            (guild_id, user_id, wallet, bank)
            VALUES (?, ?, 0, 0)
        """, (guild_id, user_id))
        await db.commit()


# ==============================
# BOT EVENTS
# ==============================

@bot.event
async def on_ready():
    await setup_database()

    try:
        synced = await tree.sync()
        print(f"Synced {len(synced)} slash commands.")
    except Exception as error:
        print(f"Command sync error: {error}")

    print("--------------------------------")
    print(f"{BOT_NAME} is online!")
    print(f"Logged in as: {bot.user}")
    print(f"Bot ID: {bot.user.id}")
    print("--------------------------------")

    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.watching,
            name="over your server • /help"
        ),
        status=discord.Status.online
    )


@bot.event
async def on_guild_join(guild):
    await send_log(
        guild,
        "Bot Added",
        f"Vexora has joined **{guild.name}**."
    )


@bot.event
async def on_guild_remove(guild):
    print(f"Removed from server: {guild.name}")


@bot.event
async def on_member_join(member):
    config = await get_config(member.guild.id)

    if config:
        # Autorole
        autorole_id = config[4]
        if autorole_id:
            role = member.guild.get_role(autorole_id)
            if role:
                try:
                    await member.add_roles(
                        role,
                        reason="Vexora automatic role"
                    )
                except discord.Forbidden:
                    pass

        # Welcome message
        welcome_channel_id = config[1]
        welcome_message = config[6]

        if welcome_channel_id:
            channel = member.guild.get_channel(welcome_channel_id)
            if channel:
                message = welcome_message or (
                    f"Welcome {member.mention} to **{member.guild.name}**!"
                )
                await channel.send(
                    embed=vex_embed("Welcome!", message)
                )

    await send_log(
        member.guild,
        "Member Joined",
        f"{member.mention} joined the server."
    )


@bot.event
async def on_member_remove(member):
    config = await get_config(member.guild.id)

    if config:
        goodbye_channel_id = config[2]
        goodbye_message = config[7]

        if goodbye_channel_id:
            channel = member.guild.get_channel(goodbye_channel_id)
            if channel:
                message = goodbye_message or (
                    f"**{member}** has left the server."
                )
                await channel.send(
                    embed=vex_embed("Goodbye!", message)
                )

    await send_log(
        member.guild,
        "Member Left",
        f"**{member}** left the server."
    )


# ==============================
# ERROR HANDLING
# ==============================

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(
            embed=vex_embed(
                "Permission Denied",
                "You don't have permission to use this command."
            )
        )
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(
            embed=vex_embed(
                "Missing Argument",
                "Please provide all required arguments."
            )
        )
    elif isinstance(error, commands.CommandNotFound):
        return
    else:
        print(f"Command error: {error}")


@tree.error
async def slash_error(interaction, error):
    message = "Something went wrong while running that command."

    if isinstance(error, app_commands.MissingPermissions):
        message = "You don't have permission to use this command."

    if interaction.response.is_done():
        await interaction.followup.send(
            message,
            ephemeral=True
        )
    else:
        await interaction.response.send_message(
            message,
            ephemeral=True
        )

# ==============================
# MODERATION COMMANDS
# ==============================

@tree.command(name="ban", description="Ban a member")
@app_commands.checks.has_permissions(ban_members=True)
async def ban(interaction: discord.Interaction,
              member: discord.Member,
              reason: str = "No reason provided"):

    if member.top_role >= interaction.user.top_role:
        return await interaction.response.send_message(
            "You cannot ban someone with an equal or higher role.",
            ephemeral=True
        )

    try:
        await member.ban(reason=reason)
        await interaction.response.send_message(
            embed=vex_embed(
                "Member Banned",
                f"**Member:** {member.mention}\n**Reason:** {reason}"
            )
        )
        await send_log(
            interaction.guild,
            "Member Banned",
            f"{member} was banned by {interaction.user}. Reason: {reason}"
        )
    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to ban this member.",
            ephemeral=True
        )


@tree.command(name="unban", description="Unban a user by ID")
@app_commands.checks.has_permissions(ban_members=True)
async def unban(interaction: discord.Interaction, user_id: str):

    try:
        user = await bot.fetch_user(int(user_id))
        await interaction.guild.unban(user)

        await interaction.response.send_message(
            embed=vex_embed("User Unbanned", f"{user} has been unbanned.")
        )

        await send_log(
            interaction.guild,
            "User Unbanned",
            f"{user} was unbanned by {interaction.user}."
        )

    except (ValueError, discord.NotFound):
        await interaction.response.send_message(
            "Invalid user ID or user is not banned.",
            ephemeral=True
        )


@tree.command(name="kick", description="Kick a member")
@app_commands.checks.has_permissions(kick_members=True)
async def kick(interaction: discord.Interaction,
               member: discord.Member,
               reason: str = "No reason provided"):

    if member.top_role >= interaction.user.top_role:
        return await interaction.response.send_message(
            "You cannot kick someone with an equal or higher role.",
            ephemeral=True
        )

    try:
        await member.kick(reason=reason)

        await interaction.response.send_message(
            embed=vex_embed(
                "Member Kicked",
                f"**Member:** {member}\n**Reason:** {reason}"
            )
        )

        await send_log(
            interaction.guild,
            "Member Kicked",
            f"{member} was kicked by {interaction.user}. Reason: {reason}"
        )

    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to kick this member.",
            ephemeral=True
        )


@tree.command(name="timeout", description="Timeout a member")
@app_commands.checks.has_permissions(moderate_members=True)
async def timeout(interaction: discord.Interaction,
                  member: discord.Member,
                  minutes: app_commands.Range[int, 1, 40320],
                  reason: str = "No reason provided"):

    if member.top_role >= interaction.user.top_role:
        return await interaction.response.send_message(
            "You cannot timeout someone with an equal or higher role.",
            ephemeral=True
        )

    try:
        until = discord.utils.utcnow() + datetime.timedelta(minutes=minutes)

        await member.timeout(until, reason=reason)

        await interaction.response.send_message(
            embed=vex_embed(
                "Member Timed Out",
                f"**Member:** {member.mention}\n"
                f"**Duration:** {minutes} minutes\n"
                f"**Reason:** {reason}"
            )
        )

        await send_log(
            interaction.guild,
            "Member Timed Out",
            f"{member} timed out by {interaction.user} for {minutes} minutes."
        )

    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to timeout this member.",
            ephemeral=True
        )


@tree.command(name="untimeout", description="Remove a member's timeout")
@app_commands.checks.has_permissions(moderate_members=True)
async def untimeout(interaction: discord.Interaction,
                    member: discord.Member):

    try:
        await member.timeout(None)

        await interaction.response.send_message(
            embed=vex_embed(
                "Timeout Removed",
                f"Timeout removed for {member.mention}."
            )
        )

    except discord.Forbidden:
        await interaction.response.send_message(
            "I don't have permission to do that.",
            ephemeral=True
        )


# ==============================
# WARNING SYSTEM
# ==============================

@tree.command(name="warn", description="Warn a member")
@app_commands.checks.has_permissions(moderate_members=True)
async def warn(interaction: discord.Interaction,
               member: discord.Member,
               reason: str = "No reason provided"):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT INTO warnings
            (guild_id, user_id, moderator_id, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            interaction.guild.id,
            member.id,
            interaction.user.id,
            reason,
            datetime.datetime.now(datetime.timezone.utc).isoformat()
        ))
        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Warning Added",
            f"**Member:** {member.mention}\n**Reason:** {reason}"
        )
    )

    await send_log(
        interaction.guild,
        "Warning Added",
        f"{member} warned by {interaction.user}. Reason: {reason}"
    )


@tree.command(name="warnings", description="View a member's warnings")
@app_commands.checks.has_permissions(moderate_members=True)
async def warnings(interaction: discord.Interaction,
                   member: discord.Member):

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT id, reason, moderator_id, created_at
            FROM warnings
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
            LIMIT 10
        """, (interaction.guild.id, member.id)) as cursor:
            rows = await cursor.fetchall()

    if not rows:
        return await interaction.response.send_message(
            f"{member.mention} has no warnings.",
            ephemeral=True
        )

    embed = vex_embed("Warning History", f"Warnings for {member.mention}")

    for warning_id, reason, moderator_id, created_at in rows:
        embed.add_field(
            name=f"Warning #{warning_id}",
            value=(
                f"**Reason:** {reason}\n"
                f"**Moderator ID:** {moderator_id}\n"
                f"**Date:** {created_at[:10]}"
            ),
            inline=False
        )

    await interaction.response.send_message(embed=embed)


@tree.command(name="clearwarnings", description="Clear a member's warnings")
@app_commands.checks.has_permissions(administrator=True)
async def clearwarnings(interaction: discord.Interaction,
                        member: discord.Member):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            DELETE FROM warnings
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, member.id))
        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Warnings Cleared",
            f"All warnings for {member.mention} have been cleared."
        )
    )


# ==============================
# PURGE MESSAGES
# ==============================

@tree.command(name="purge", description="Delete recent messages")
@app_commands.checks.has_permissions(manage_messages=True)
async def purge(interaction: discord.Interaction,
                amount: app_commands.Range[int, 1, 100]):

    await interaction.response.defer(ephemeral=True)

    deleted = await interaction.channel.purge(limit=amount)

    await interaction.followup.send(
        embed=vex_embed(
            "Messages Deleted",
            f"Deleted **{len(deleted)}** messages."
        ),
        ephemeral=True
    )

    await send_log(
        interaction.guild,
        "Messages Purged",
        f"{interaction.user} deleted {len(deleted)} messages."
    )


# ==============================
# AUTOMOD CONFIGURATION
# ==============================

@tree.command(name="antilink", description="Enable or disable anti-link")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.choices(
    setting=[
        app_commands.Choice(name="Enable", value="on"),
        app_commands.Choice(name="Disable", value="off")
    ]
)
async def antilink(interaction: discord.Interaction,
                   setting: app_commands.Choice[str]):

    enabled = 1 if setting.value == "on" else 0

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET anti_link = ?
            WHERE guild_id = ?
        """, (enabled, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Anti-Link Updated",
            f"Anti-link protection is now **{setting.value.upper()}**."
        )
    )


@tree.command(name="antispam", description="Enable or disable anti-spam")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.choices(
    setting=[
        app_commands.Choice(name="Enable", value="on"),
        app_commands.Choice(name="Disable", value="off")
    ]
)
async def antispam(interaction: discord.Interaction,
                   setting: app_commands.Choice[str]):

    enabled = 1 if setting.value == "on" else 0

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET anti_spam = ?
            WHERE guild_id = ?
        """, (enabled, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Anti-Spam Updated",
            f"Anti-spam protection is now **{setting.value.upper()}**."
        )
    )


# ==============================
# ANTI-LINK + ANTI-SPAM ENGINE
# ==============================

spam_tracker = defaultdict(lambda: deque(maxlen=6))

@bot.event
async def on_message(message):

    if message.author.bot or not message.guild:
        await bot.process_commands(message)
        return

    config = await get_config(message.guild.id)

    if config:
        anti_link = config[8]
        anti_spam = config[9]

        # Anti-link
        if anti_link and re.search(
            r"(https?://|www\.|discord\.gg/)",
            message.content,
            re.IGNORECASE
        ):
            if not message.author.guild_permissions.manage_messages:
                try:
                    await message.delete()
                    await message.channel.send(
                        f"{message.author.mention}, links are not allowed here.",
                        delete_after=5
                    )
                    await send_log(
                        message.guild,
                        "Anti-Link Triggered",
                        f"Link removed from {message.author}."
                    )
                except discord.Forbidden:
                    pass

                return

        # Anti-spam: more than 5 messages within 5 seconds
        if anti_spam:
            now = datetime.datetime.now(datetime.timezone.utc).timestamp()
            key = (message.guild.id, message.author.id)

            spam_tracker[key].append(now)

            recent = [
                timestamp for timestamp in spam_tracker[key]
                if now - timestamp <= 5
            ]

            if len(recent) >= 5:
                if not message.author.guild_permissions.manage_messages:
                    try:
                        await message.channel.purge(
                            limit=5,
                            check=lambda m: m.author.id == message.author.id
                        )

                        await message.channel.send(
                            f"{message.author.mention}, please slow down.",
                            delete_after=5
                        )

                        await send_log(
                            message.guild,
                            "Anti-Spam Triggered",
                            f"Spam detected from {message.author}."
                        )

                    except discord.Forbidden:
                        pass

                    spam_tracker[key].clear()
                    return

    await bot.process_commands(message)

# ==============================
# TICKET SYSTEM
# ==============================

class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Support",
        emoji="🎫",
        style=discord.ButtonStyle.danger,
        custom_id="vexora_ticket_support"
    )
    async def support(self, interaction, button):
        await create_ticket(interaction, "Support")

    @discord.ui.button(
        label="Report",
        emoji="🚨",
        style=discord.ButtonStyle.secondary,
        custom_id="vexora_ticket_report"
    )
    async def report(self, interaction, button):
        await create_ticket(interaction, "Report")

    @discord.ui.button(
        label="Appeal",
        emoji="⚖️",
        style=discord.ButtonStyle.secondary,
        custom_id="vexora_ticket_appeal"
    )
    async def appeal(self, interaction, button):
        await create_ticket(interaction, "Appeal")


async def create_ticket(interaction, ticket_type):

    guild = interaction.guild
    user = interaction.user

    existing = None

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT channel_id FROM tickets
            WHERE guild_id = ? AND user_id = ? AND status = 'open'
        """, (guild.id, user.id)) as cursor:
            existing = await cursor.fetchone()

    if existing:
        channel = guild.get_channel(existing[0])

        if channel:
            return await interaction.response.send_message(
                f"You already have an open ticket: {channel.mention}",
                ephemeral=True
            )

    category = None
    config = await get_config(guild.id)

    if config and config[10]:
        category = guild.get_channel(config[10])

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=False
        ),
        user: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            read_message_history=True
        )
    }

    channel = await guild.create_text_channel(
        name=f"{ticket_type.lower()}-{user.name[:20]}",
        category=category,
        overwrites=overwrites,
        reason="Vexora ticket creation"
    )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT INTO tickets
            (guild_id, channel_id, user_id, claimed_by, status, created_at)
            VALUES (?, ?, ?, NULL, 'open', ?)
        """, (
            guild.id,
            channel.id,
            user.id,
            datetime.datetime.now(datetime.timezone.utc).isoformat()
        ))
        await db.commit()

    embed = vex_embed(
        f"{ticket_type} Ticket",
        f"Hello {user.mention}!\n"
        "Please explain your issue. Staff will assist you soon."
    )

    await channel.send(
        content=user.mention,
        embed=embed,
        view=TicketControlView()
    )

    await interaction.response.send_message(
        f"Your ticket has been created: {channel.mention}",
        ephemeral=True
    )

    await send_log(
        guild,
        "Ticket Created",
        f"{user} opened a {ticket_type} ticket."
    )


class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Claim",
        emoji="🙋",
        style=discord.ButtonStyle.success,
        custom_id="vexora_ticket_claim"
    )
    async def claim(self, interaction, button):

        if not interaction.user.guild_permissions.manage_channels:
            return await interaction.response.send_message(
                "Only staff can claim tickets.",
                ephemeral=True
            )

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("""
                UPDATE tickets
                SET claimed_by = ?
                WHERE channel_id = ? AND status = 'open'
            """, (interaction.user.id, interaction.channel.id))
            await db.commit()

        await interaction.response.send_message(
            f"Ticket claimed by {interaction.user.mention}."
        )

        await send_log(
            interaction.guild,
            "Ticket Claimed",
            f"{interaction.user} claimed {interaction.channel.mention}."
        )

    @discord.ui.button(
        label="Close",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="vexora_ticket_close"
    )
    async def close(self, interaction, button):

        async with aiosqlite.connect(DB_NAME) as db:
            async with db.execute("""
                SELECT user_id FROM tickets
                WHERE channel_id = ? AND status = 'open'
            """, (interaction.channel.id,)) as cursor:
                row = await cursor.fetchone()

        if not row:
            return await interaction.response.send_message(
                "This is not an open Vexora ticket.",
                ephemeral=True
            )

        is_owner = interaction.user.id == row[0]
        is_staff = interaction.user.guild_permissions.manage_channels

        if not (is_owner or is_staff):
            return await interaction.response.send_message(
                "You cannot close this ticket.",
                ephemeral=True
            )

        await interaction.response.defer()

        messages = []

        async for msg in interaction.channel.history(
            limit=None,
            oldest_first=True
        ):
            messages.append(
                f"[{msg.created_at.isoformat()}] "
                f"{msg.author}: {msg.content}"
            )

        transcript = "\n".join(messages)

        file = discord.File(
            io.BytesIO(transcript.encode("utf-8")),
            filename=f"ticket-{interaction.channel.id}.txt"
        )

        log_message = await send_transcript(
            interaction.guild,
            file
        )

        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("""
                UPDATE tickets SET status = 'closed'
                WHERE channel_id = ?
            """, (interaction.channel.id,))
            await db.commit()

        await interaction.followup.send(
            "Ticket closed. This channel will be deleted shortly."
        )

        await send_log(
            interaction.guild,
            "Ticket Closed",
            f"Ticket closed by {interaction.user}."
        )

        await asyncio.sleep(5)

        try:
            await interaction.channel.delete(
                reason="Vexora ticket closed"
            )
        except discord.Forbidden:
            pass


async def send_transcript(guild, file):

    config = await get_config(guild.id)

    if config and config[3]:
        channel = guild.get_channel(config[3])

        if channel:
            try:
                return await channel.send(
                    embed=vex_embed("Ticket Transcript"),
                    file=file
                )
            except discord.HTTPException:
                pass

    return None


@tree.command(name="ticketsetup", description="Create ticket panel")
@app_commands.checks.has_permissions(administrator=True)
async def ticketsetup(interaction):

    embed = vex_embed(
        "Vexora Support Center",
        "Choose a button below to open a ticket.\n\n"
        "🎫 **Support** — General assistance\n"
        "🚨 **Report** — Report a problem\n"
        "⚖️ **Appeal** — Submit an appeal"
    )

    await interaction.channel.send(
        embed=embed,
        view=TicketView()
    )

    await interaction.response.send_message(
        "Ticket panel created!",
        ephemeral=True
    )


@tree.command(name="ticketcategory", description="Set ticket category")
@app_commands.checks.has_permissions(administrator=True)
async def ticketcategory(
    interaction,
    category: discord.CategoryChannel
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET ticket_category = ?
            WHERE guild_id = ?
        """, (category.id, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        f"Ticket category set to {category.mention}."
    )


# ==============================
# WELCOME / GOODBYE SETTINGS
# ==============================

@tree.command(name="setwelcome", description="Set welcome channel")
@app_commands.checks.has_permissions(administrator=True)
async def setwelcome(
    interaction,
    channel: discord.TextChannel
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET welcome_channel = ?
            WHERE guild_id = ?
        """, (channel.id, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        f"Welcome channel set to {channel.mention}."
    )


@tree.command(name="setgoodbye", description="Set goodbye channel")
@app_commands.checks.has_permissions(administrator=True)
async def setgoodbye(
    interaction,
    channel: discord.TextChannel
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET goodbye_channel = ?
            WHERE guild_id = ?
        """, (channel.id, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        f"Goodbye channel set to {channel.mention}."
    )


@tree.command(name="setlog", description="Set moderation log channel")
@app_commands.checks.has_permissions(administrator=True)
async def setlog(
    interaction,
    channel: discord.TextChannel
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET log_channel = ?
            WHERE guild_id = ?
        """, (channel.id, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        f"Log channel set to {channel.mention}."
    )


@tree.command(name="setwelcomemessage", description="Customize welcome message")
@app_commands.checks.has_permissions(administrator=True)
async def setwelcomemessage(
    interaction,
    message: str
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET welcome_message = ?
            WHERE guild_id = ?
        """, (message, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        "Welcome message updated."
    )


@tree.command(name="setgoodbyemessage", description="Customize goodbye message")
@app_commands.checks.has_permissions(administrator=True)
async def setgoodbyemessage(
    interaction,
    message: str
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET goodbye_message = ?
            WHERE guild_id = ?
        """, (message, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        "Goodbye message updated."
    )


# ==============================
# AUTOROLE
# ==============================

@tree.command(name="setautorole", description="Set automatic member role")
@app_commands.checks.has_permissions(administrator=True)
async def setautorole(
    interaction,
    role: discord.Role
):

    if role >= interaction.guild.me.top_role:
        return await interaction.response.send_message(
            "My role must be above the autorole.",
            ephemeral=True
        )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO config (guild_id)
            VALUES (?)
        """, (interaction.guild.id,))

        await db.execute("""
            UPDATE config SET autorole = ?
            WHERE guild_id = ?
        """, (role.id, interaction.guild.id))

        await db.commit()

    await interaction.response.send_message(
        f"Autorole set to {role.mention}."
    )


@tree.command(name="removeautorole", description="Remove automatic role")
@app_commands.checks.has_permissions(administrator=True)
async def removeautorole(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE config SET autorole = NULL
            WHERE guild_id = ?
        """, (interaction.guild.id,))
        await db.commit()

    await interaction.response.send_message(
        "Autorole removed."
    )


# ==============================
# ADD / REMOVE TICKET MEMBERS
# ==============================

@tree.command(name="ticketadd", description="Add a member to this ticket")
@app_commands.checks.has_permissions(manage_channels=True)
async def ticketadd(
    interaction,
    member: discord.Member
):

    await interaction.channel.set_permissions(
        member,
        view_channel=True,
        send_messages=True,
        read_message_history=True
    )

    await interaction.response.send_message(
        f"{member.mention} added to this ticket."
    )


@tree.command(name="ticketremove", description="Remove a member from this ticket")
@app_commands.checks.has_permissions(manage_channels=True)
async def ticketremove(
    interaction,
    member: discord.Member
):

    await interaction.channel.set_permissions(
        member,
        overwrite=None
    )

    await interaction.response.send_message(
        f"{member.mention} removed from this ticket."
    )

# ==============================
# ECONOMY SYSTEM
# ==============================

@tree.command(name="balance", description="Check your wallet and bank")
async def balance(interaction, member: discord.Member = None):

    member = member or interaction.user

    await ensure_economy(interaction.guild.id, member.id)

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT wallet, bank FROM economy
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, member.id)) as cursor:
            row = await cursor.fetchone()

    embed = vex_embed(
        f"{member.display_name}'s Balance",
        f"💵 Wallet: **{row[0]}** coins\n"
        f"🏦 Bank: **{row[1]}** coins\n"
        f"💰 Total: **{row[0] + row[1]}** coins"
    )

    await interaction.response.send_message(embed=embed)


@tree.command(name="daily", description="Claim daily coins")
async def daily(interaction):

    user = interaction.user
    guild_id = interaction.guild.id

    await ensure_economy(guild_id, user.id)

    now = datetime.datetime.now(datetime.timezone.utc)
    today = now.date().isoformat()

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT last_daily FROM economy
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user.id)) as cursor:
            row = await cursor.fetchone()

        if row[0] == today:
            return await interaction.response.send_message(
                "You already claimed your daily reward. Come back tomorrow!",
                ephemeral=True
            )

        reward = random.randint(100, 300)

        await db.execute("""
            UPDATE economy
            SET wallet = wallet + ?, last_daily = ?
            WHERE guild_id = ? AND user_id = ?
        """, (reward, today, guild_id, user.id))

        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Daily Reward",
            f"You received **{reward} coins**! 🎁"
        )
    )


@tree.command(name="work", description="Work to earn coins")
async def work(interaction):

    reward = random.randint(50, 150)

    await ensure_economy(interaction.guild.id, interaction.user.id)

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE economy SET wallet = wallet + ?
            WHERE guild_id = ? AND user_id = ?
        """, (reward, interaction.guild.id, interaction.user.id))

        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Work Complete",
            f"You earned **{reward} coins**! 💼"
        )
    )


@tree.command(name="transfer", description="Transfer coins to another member")
async def transfer(
    interaction,
    member: discord.Member,
    amount: app_commands.Range[int, 1, 1000000]
):

    if member.id == interaction.user.id or member.bot:
        return await interaction.response.send_message(
            "You cannot transfer coins to this account.",
            ephemeral=True
        )

    await ensure_economy(interaction.guild.id, interaction.user.id)
    await ensure_economy(interaction.guild.id, member.id)

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT wallet FROM economy
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, interaction.user.id)) as cursor:
            row = await cursor.fetchone()

        if row[0] < amount:
            return await interaction.response.send_message(
                "You don't have enough coins.",
                ephemeral=True
            )

        await db.execute("""
            UPDATE economy SET wallet = wallet - ?
            WHERE guild_id = ? AND user_id = ?
        """, (amount, interaction.guild.id, interaction.user.id))

        await db.execute("""
            UPDATE economy SET wallet = wallet + ?
            WHERE guild_id = ? AND user_id = ?
        """, (amount, interaction.guild.id, member.id))

        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Transfer Complete",
            f"{interaction.user.mention} sent **{amount} coins** "
            f"to {member.mention}."
        )
    )


# ==============================
# BANK SYSTEM
# ==============================

@tree.command(name="deposit", description="Deposit coins into your bank")
async def deposit(
    interaction,
    amount: app_commands.Range[int, 1, 1000000]
):

    await ensure_economy(interaction.guild.id, interaction.user.id)

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT wallet FROM economy
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, interaction.user.id)) as cursor:
            row = await cursor.fetchone()

        if row[0] < amount:
            return await interaction.response.send_message(
                "Insufficient wallet balance.",
                ephemeral=True
            )

        await db.execute("""
            UPDATE economy
            SET wallet = wallet - ?, bank = bank + ?
            WHERE guild_id = ? AND user_id = ?
        """, (amount, amount, interaction.guild.id, interaction.user.id))

        await db.commit()

    await interaction.response.send_message(
        f"Deposited **{amount} coins** into your bank."
    )


@tree.command(name="withdraw", description="Withdraw coins from your bank")
async def withdraw(
    interaction,
    amount: app_commands.Range[int, 1, 1000000]
):

    await ensure_economy(interaction.guild.id, interaction.user.id)

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT bank FROM economy
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, interaction.user.id)) as cursor:
            row = await cursor.fetchone()

        if row[0] < amount:
            return await interaction.response.send_message(
                "Insufficient bank balance.",
                ephemeral=True
            )

        await db.execute("""
            UPDATE economy
            SET bank = bank - ?, wallet = wallet + ?
            WHERE guild_id = ? AND user_id = ?
        """, (amount, amount, interaction.guild.id, interaction.user.id))

        await db.commit()

    await interaction.response.send_message(
        f"Withdrew **{amount} coins** from your bank."
    )


# ==============================
# SHOP AND INVENTORY
# ==============================

SHOP_ITEMS = {
    "vip": 1000,
    "premium": 2500,
    "legendary": 5000,
    "mystery": 750
}


@tree.command(name="shop", description="View the Vexora shop")
async def shop(interaction):

    embed = vex_embed("Vexora Shop")

    for item, price in SHOP_ITEMS.items():
        embed.add_field(
            name=item.capitalize(),
            value=f"Price: **{price} coins**",
            inline=False
        )

    await interaction.response.send_message(embed=embed)


@tree.command(name="buy", description="Buy an item")
@app_commands.choices(
    item=[
        app_commands.Choice(name="VIP", value="vip"),
        app_commands.Choice(name="Premium", value="premium"),
        app_commands.Choice(name="Legendary", value="legendary"),
        app_commands.Choice(name="Mystery", value="mystery")
    ]
)
async def buy(
    interaction,
    item: app_commands.Choice[str]
):

    item_name = item.value
    price = SHOP_ITEMS[item_name]

    await ensure_economy(interaction.guild.id, interaction.user.id)

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT wallet FROM economy
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, interaction.user.id)) as cursor:
            row = await cursor.fetchone()

        if row[0] < price:
            return await interaction.response.send_message(
                "You don't have enough coins.",
                ephemeral=True
            )

        await db.execute("""
            UPDATE economy SET wallet = wallet - ?
            WHERE guild_id = ? AND user_id = ?
        """, (price, interaction.guild.id, interaction.user.id))

        async with db.execute("""
            SELECT quantity FROM inventory
            WHERE guild_id = ? AND user_id = ? AND item = ?
        """, (interaction.guild.id, interaction.user.id, item_name)) as cursor:
            existing = await cursor.fetchone()

        if existing:
            await db.execute("""
                UPDATE inventory SET quantity = quantity + 1
                WHERE guild_id = ? AND user_id = ? AND item = ?
            """, (interaction.guild.id, interaction.user.id, item_name))
        else:
            await db.execute("""
                INSERT INTO inventory
                (guild_id, user_id, item, quantity)
                VALUES (?, ?, ?, 1)
            """, (interaction.guild.id, interaction.user.id, item_name))

        await db.commit()

    await interaction.response.send_message(
        f"You purchased **{item_name}** for **{price} coins**!"
    )


@tree.command(name="inventory", description="View your inventory")
async def inventory(
    interaction,
    member: discord.Member = None
):

    member = member or interaction.user

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT item, quantity FROM inventory
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, member.id)) as cursor:
            rows = await cursor.fetchall()

    embed = vex_embed(f"{member.display_name}'s Inventory")

    if not rows:
        embed.description = "Inventory is empty."
    else:
        for item, quantity in rows:
            embed.add_field(
                name=item.capitalize(),
                value=f"Quantity: {quantity}",
                inline=False
            )

    await interaction.response.send_message(embed=embed)


# ==============================
# LEVELING SYSTEM
# ==============================

level_cooldowns = {}

@bot.listen("on_message")
async def leveling_system(message):

    if message.author.bot or not message.guild:
        return

    key = (message.guild.id, message.author.id)
    now = datetime.datetime.now(datetime.timezone.utc).timestamp()

    if now - level_cooldowns.get(key, 0) < 60:
        return

    level_cooldowns[key] = now
    gained_xp = random.randint(10, 25)

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO levels
            (guild_id, user_id, xp, level)
            VALUES (?, ?, 0, 0)
        """, (message.guild.id, message.author.id))

        async with db.execute("""
            SELECT xp, level FROM levels
            WHERE guild_id = ? AND user_id = ?
        """, (message.guild.id, message.author.id)) as cursor:
            row = await cursor.fetchone()

        xp = row[0] + gained_xp
        level = row[1]
        required = (level + 1) * 100

        if xp >= required:
            xp -= required
            level += 1

            await message.channel.send(
                embed=vex_embed(
                    "Level Up!",
                    f"{message.author.mention} reached **Level {level}**! 🎉"
                )
            )

        await db.execute("""
            UPDATE levels SET xp = ?, level = ?
            WHERE guild_id = ? AND user_id = ?
        """, (xp, level, message.guild.id, message.author.id))

        await db.commit()


@tree.command(name="level", description="Check your level")
async def level(
    interaction,
    member: discord.Member = None
):

    member = member or interaction.user

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT xp, level FROM levels
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, member.id)) as cursor:
            row = await cursor.fetchone()

    if not row:
        xp, current_level = 0, 0
    else:
        xp, current_level = row

    required = (current_level + 1) * 100

    await interaction.response.send_message(
        embed=vex_embed(
            f"{member.display_name}'s Level",
            f"⭐ Level: **{current_level}**\n"
            f"✨ XP: **{xp}/{required}**"
        )
    )


@tree.command(name="leaderboard", description="View server XP leaderboard")
async def leaderboard(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT user_id, level, xp
            FROM levels
            WHERE guild_id = ?
            ORDER BY level DESC, xp DESC
            LIMIT 10
        """, (interaction.guild.id,)) as cursor:
            rows = await cursor.fetchall()

    embed = vex_embed("XP Leaderboard")

    if not rows:
        embed.description = "No leaderboard data yet."
    else:
        for position, (user_id, level_value, xp) in enumerate(rows, 1):
            member = interaction.guild.get_member(user_id)
            name = member.display_name if member else f"User {user_id}"

            embed.add_field(
                name=f"#{position} {name}",
                value=f"Level {level_value} • {xp} XP",
                inline=False
            )

    await interaction.response.send_message(embed=embed)


# ==============================
# FUN COMMANDS
# ==============================

@tree.command(name="8ball", description="Ask the magic 8ball")
async def eightball(interaction, question: str):

    answers = [
        "Yes!",
        "No!",
        "Definitely!",
        "Maybe.",
        "Ask again later.",
        "Absolutely not!",
        "It looks promising.",
        "I don't think so."
    ]

    await interaction.response.send_message(
        embed=vex_embed(
            "Magic 8Ball",
            f"**Question:** {question}\n"
            f"🎱 **Answer:** {random.choice(answers)}"
        )
    )


@tree.command(name="coinflip", description="Flip a coin")
async def coinflip(interaction):

    result = random.choice(["Heads", "Tails"])

    await interaction.response.send_message(
        embed=vex_embed("Coin Flip", f"🪙 Result: **{result}**")
    )


@tree.command(name="rps", description="Play Rock Paper Scissors")
@app_commands.choices(
    choice=[
        app_commands.Choice(name="Rock", value="rock"),
        app_commands.Choice(name="Paper", value="paper"),
        app_commands.Choice(name="Scissors", value="scissors")
    ]
)
async def rps(
    interaction,
    choice: app_commands.Choice[str]
):

    user_choice = choice.value
    bot_choice = random.choice(["rock", "paper", "scissors"])

    if user_choice == bot_choice:
        result = "It's a tie!"
    elif (
        (user_choice == "rock" and bot_choice == "scissors")
        or (user_choice == "paper" and bot_choice == "rock")
        or (user_choice == "scissors" and bot_choice == "paper")
    ):
        result = "You win!"
    else:
        result = "Vexora wins!"

    await interaction.response.send_message(
        embed=vex_embed(
            "Rock Paper Scissors",
            f"Your choice: **{user_choice}**\n"
            f"Vexora's choice: **{bot_choice}**\n\n"
            f"🏆 **{result}**"
        )
    )


@tree.command(name="trivia", description="Get a trivia question")
async def trivia(interaction):

    questions = [
        ("What is the largest planet?", ["Earth", "Jupiter", "Mars"], "Jupiter"),
        ("How many sides does a hexagon have?", ["5", "6", "8"], "6"),
        ("Which planet is known as the Red Planet?", ["Mars", "Venus", "Saturn"], "Mars"),
        ("What is the capital of Japan?", ["Tokyo", "Seoul", "Beijing"], "Tokyo")
    ]

    question, options, answer = random.choice(questions)

    await interaction.response.send_message(
        embed=vex_embed(
            "Trivia",
            f"**{question}**\n" +
            "\n".join(f"• {option}" for option in options) +
            f"\n\nAnswer: ||{answer}||"
        )
    )


# ==============================
# POLLS
# ==============================

@tree.command(name="poll", description="Create a poll")
async def poll(
    interaction,
    question: str
):

    embed = vex_embed("📊 Poll", question)

    await interaction.response.send_message(embed=embed)

    message = await interaction.original_response()

    await message.add_reaction("👍")
    await message.add_reaction("👎")


# ==============================
# SUGGESTIONS
# ==============================

@tree.command(name="suggest", description="Submit a suggestion")
async def suggest(
    interaction,
    suggestion: str
):

    config = await get_config(interaction.guild.id)

    channel = None

    if config and config[3]:
        channel = interaction.guild.get_channel(config[3])

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT INTO suggestions
            (guild_id, user_id, suggestion)
            VALUES (?, ?, ?)
        """, (
            interaction.guild.id,
            interaction.user.id,
            suggestion
        ))
        await db.commit()

    embed = vex_embed(
        "New Suggestion",
        f"**From:** {interaction.user.mention}\n\n{suggestion}"
    )

    if channel:
        await channel.send(embed=embed)

    await interaction.response.send_message(
        "Your suggestion has been submitted. Thank you!",
        ephemeral=True
    )


# ==============================
# MEME COMMAND
# ==============================

@tree.command(name="meme", description="Get a random meme")
async def meme(interaction):

    memes = [
        "https://i.imgflip.com/30b1gx.jpg",
        "https://i.imgflip.com/1bij.jpg",
        "https://i.imgflip.com/26am.jpg"
    ]

    embed = vex_embed("Random Meme")
    embed.set_image(url=random.choice(memes))

    await interaction.response.send_message(embed=embed)

# ==========================================
# VEXORA PART 5/5
# UTILITY + GIVEAWAYS + AUTOPINGER + STARTUP
# ==========================================

# Additional database tables

async def setup_extra_database():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS giveaways (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            channel_id INTEGER,
            message_id INTEGER,
            host_id INTEGER,
            prize TEXT,
            winners INTEGER,
            ends_at TEXT,
            ended INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS giveaway_entries (
            giveaway_id INTEGER,
            user_id INTEGER,
            UNIQUE(giveaway_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS premium (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS pingonjoin (
            guild_id INTEGER PRIMARY KEY,
            channel_id INTEGER,
            enabled INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS autopinger (
            guild_id INTEGER,
            slot INTEGER,
            channel_id INTEGER,
            last_user_id INTEGER DEFAULT 0,
            enabled INTEGER DEFAULT 1,
            PRIMARY KEY(guild_id, slot)
        );

        CREATE TABLE IF NOT EXISTS autopinger_optins (
            guild_id INTEGER,
            user_id INTEGER,
            PRIMARY KEY(guild_id, user_id)
        );
        """)
        await db.commit()


async def is_premium(guild_id):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT enabled FROM premium WHERE guild_id = ?",
            (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()

    return bool(row and row[0])


# ==========================================
# GIVEAWAY SYSTEM
# ==========================================

class GiveawayJoinView(discord.ui.View):
    def __init__(self, giveaway_id):
        super().__init__(timeout=None)
        self.giveaway_id = giveaway_id

        button = discord.ui.Button(
            label="Enter Giveaway",
            emoji="🎉",
            style=discord.ButtonStyle.success,
            custom_id=f"vexora_giveaway_{giveaway_id}"
        )
        button.callback = self.join
        self.add_item(button)

    async def join(self, interaction):
        async with aiosqlite.connect(DB_NAME) as db:
            async with db.execute("""
                SELECT ended FROM giveaways WHERE id = ?
            """, (self.giveaway_id,)) as cursor:
                row = await cursor.fetchone()

            if not row or row[0]:
                return await interaction.response.send_message(
                    "This giveaway has ended.",
                    ephemeral=True
                )

            try:
                await db.execute("""
                    INSERT INTO giveaway_entries
                    (giveaway_id, user_id)
                    VALUES (?, ?)
                """, (self.giveaway_id, interaction.user.id))
                await db.commit()
                message = "You successfully entered the giveaway! 🎉"

            except aiosqlite.IntegrityError:
                return await interaction.response.send_message(
                    "You have already entered!",
                    ephemeral=True
                )

        await interaction.response.send_message(
            message,
            ephemeral=True
        )


async def finish_giveaway(giveaway_id, reroll=False):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT guild_id, channel_id, message_id, prize, winners, ended
            FROM giveaways WHERE id = ?
        """, (giveaway_id,)) as cursor:
            giveaway = await cursor.fetchone()

        if not giveaway:
            return None, "Giveaway not found."

        guild_id, channel_id, message_id, prize, winner_count, ended = giveaway

        if ended and not reroll:
            return None, "This giveaway has already ended."

        if not reroll:
            await db.execute("""
                UPDATE giveaways SET ended = 1 WHERE id = ?
            """, (giveaway_id,))
            await db.commit()

        async with db.execute("""
            SELECT user_id FROM giveaway_entries
            WHERE giveaway_id = ?
        """, (giveaway_id,)) as cursor:
            entries = await cursor.fetchall()

    guild = bot.get_guild(guild_id)
    if not guild:
        return None, "Server not found."

    channel = guild.get_channel(channel_id)
    if not channel:
        return None, "Giveaway channel not found."

    eligible = []

    for entry in entries:
        member = guild.get_member(entry[0])
        if member and not member.bot:
            eligible.append(member)

    if not eligible:
        if not reroll:
            try:
                old_message = await channel.fetch_message(message_id)
                await old_message.edit(
                    embed=vex_embed(
                        "Giveaway Ended",
                        f"Prize: **{prize}**\nNo eligible entries."
                    ),
                    view=None
                )
            except discord.HTTPException:
                pass

        return None, "No eligible entries."

    winners = random.sample(
        eligible,
        min(winner_count, len(eligible))
    )

    winner_text = ", ".join(member.mention for member in winners)

    if not reroll:
        try:
            old_message = await channel.fetch_message(message_id)
            await old_message.edit(
                embed=vex_embed(
                    "Giveaway Ended 🎉",
                    f"**Prize:** {prize}\n"
                    f"**Winner(s):** {winner_text}"
                ),
                view=None
            )
        except discord.HTTPException:
            pass

    await channel.send(
        f"🎉 Congratulations {winner_text}! You won **{prize}**!"
    )

    return winners, "Giveaway completed."


@tree.command(name="giveaway", description="Start a giveaway")
@app_commands.checks.has_permissions(manage_guild=True)
async def giveaway(
    interaction: discord.Interaction,
    prize: str,
    duration_minutes: app_commands.Range[int, 1, 10080],
    winners: app_commands.Range[int, 1, 20] = 1
):
    await interaction.response.defer(ephemeral=True)

    ends_at = (
        datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(minutes=duration_minutes)
    )

    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("""
            INSERT INTO giveaways
            (guild_id, channel_id, host_id, prize, winners, ends_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            interaction.guild.id,
            interaction.channel.id,
            interaction.user.id,
            prize,
            winners,
            ends_at.isoformat()
        ))

        giveaway_id = cursor.lastrowid
        await db.commit()

    embed = vex_embed(
        "🎉 GIVEAWAY 🎉",
        f"**Prize:** {prize}\n"
        f"**Winners:** {winners}\n"
        f"**Hosted by:** {interaction.user.mention}\n"
        f"**Ends:** <t:{int(ends_at.timestamp())}:R>\n\n"
        "Press the button below to enter!"
    )

    message = await interaction.channel.send(
        embed=embed,
        view=GiveawayJoinView(giveaway_id)
    )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE giveaways SET message_id = ?
            WHERE id = ?
        """, (message.id, giveaway_id))
        await db.commit()

    await interaction.followup.send(
        f"Giveaway #{giveaway_id} started!",
        ephemeral=True
    )


@tree.command(name="endgiveaway", description="End a giveaway early")
@app_commands.checks.has_permissions(manage_guild=True)
async def endgiveaway(
    interaction,
    giveaway_id: int
):
    await interaction.response.defer(ephemeral=True)

    _, result = await finish_giveaway(giveaway_id)

    await interaction.followup.send(result, ephemeral=True)


@tree.command(name="reroll", description="Choose new giveaway winners")
@app_commands.checks.has_permissions(manage_guild=True)
async def reroll(
    interaction,
    giveaway_id: int
):
    await interaction.response.defer(ephemeral=True)

    winners, result = await finish_giveaway(
        giveaway_id,
        reroll=True
    )

    await interaction.followup.send(result, ephemeral=True)


@tasks.loop(seconds=15)
async def giveaway_checker():
    now = datetime.datetime.now(datetime.timezone.utc)

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT id FROM giveaways
            WHERE ended = 0 AND ends_at <= ?
        """, (now.isoformat(),)) as cursor:
            rows = await cursor.fetchall()

    for row in rows:
        await finish_giveaway(row[0])


# ==========================================
# PREMIUM MANAGEMENT
# ==========================================

@tree.command(name="premiumgrant", description="Enable Vexora premium")
@app_commands.checks.has_permissions(administrator=True)
async def premiumgrant(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR REPLACE INTO premium (guild_id, enabled)
            VALUES (?, 1)
        """, (interaction.guild.id,))
        await db.commit()

    await interaction.response.send_message(
        embed=vex_embed(
            "Premium Enabled",
            "Premium features are now enabled for this server."
        ),
        ephemeral=True
    )


@tree.command(name="premiumrevoke", description="Disable Vexora premium")
@app_commands.checks.has_permissions(administrator=True)
async def premiumrevoke(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE premium SET enabled = 0
            WHERE guild_id = ?
        """, (interaction.guild.id,))
        await db.commit()

    await interaction.response.send_message(
        "Premium disabled for this server.",
        ephemeral=True
    )


# ==========================================
# PING ON JOIN
# ==========================================

@tree.command(name="setpingonjoin", description="Configure join ping channel")
@app_commands.checks.has_permissions(administrator=True)
async def setpingonjoin(
    interaction,
    channel: discord.TextChannel
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR REPLACE INTO pingonjoin
            (guild_id, channel_id, enabled)
            VALUES (?, ?, 1)
        """, (interaction.guild.id, channel.id))
        await db.commit()

    await interaction.response.send_message(
        f"Join ping channel set to {channel.mention}."
    )


@tree.command(name="togglepingonjoin", description="Enable or disable join pings")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.choices(
    setting=[
        app_commands.Choice(name="Enable", value="on"),
        app_commands.Choice(name="Disable", value="off")
    ]
)
async def togglepingonjoin(
    interaction,
    setting: app_commands.Choice[str]
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE pingonjoin SET enabled = ?
            WHERE guild_id = ?
        """, (
            1 if setting.value == "on" else 0,
            interaction.guild.id
        ))
        await db.commit()

    await interaction.response.send_message(
        f"Ping on Join is now **{setting.value.upper()}**."
    )


@bot.listen("on_member_join")
async def vexora_ping_on_join(member):

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT channel_id, enabled FROM pingonjoin
            WHERE guild_id = ?
        """, (member.guild.id,)) as cursor:
            row = await cursor.fetchone()

    if not row or not row[1]:
        return

    channel = member.guild.get_channel(row[0])
    if not channel:
        return

    count = 3 if await is_premium(member.guild.id) else 1

    for _ in range(count):
        try:
            message = await channel.send(
                f"Welcome {member.mention}!",
                allowed_mentions=discord.AllowedMentions(
                    users=True,
                    roles=False,
                    everyone=False
                )
            )
            await asyncio.sleep(2)
            await message.delete()
        except discord.HTTPException:
            break


# ==========================================
# AUTOPINGER — PREMIUM ONLY
# ==========================================

@tree.command(name="autopinger-optin", description="Join the AutoPinger rotation")
async def autopinger_optin(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR IGNORE INTO autopinger_optins
            (guild_id, user_id) VALUES (?, ?)
        """, (interaction.guild.id, interaction.user.id))
        await db.commit()

    await interaction.response.send_message(
        "You joined the AutoPinger rotation.",
        ephemeral=True
    )


@tree.command(name="autopinger-optout", description="Leave the AutoPinger rotation")
async def autopinger_optout(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            DELETE FROM autopinger_optins
            WHERE guild_id = ? AND user_id = ?
        """, (interaction.guild.id, interaction.user.id))
        await db.commit()

    await interaction.response.send_message(
        "You left the AutoPinger rotation.",
        ephemeral=True
    )


@tree.command(name="autopinger-set", description="Assign an AutoPinger slot to a channel")
@app_commands.checks.has_permissions(administrator=True)
async def autopinger_set(
    interaction,
    slot: app_commands.Range[int, 1, 5],
    channel: discord.TextChannel
):

    if not await is_premium(interaction.guild.id):
        return await interaction.response.send_message(
            "AutoPinger is a premium feature.",
            ephemeral=True
        )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR REPLACE INTO autopinger
            (guild_id, slot, channel_id, last_user_id, enabled)
            VALUES (?, ?, ?, 0, 1)
        """, (interaction.guild.id, slot, channel.id))
        await db.commit()

    await interaction.response.send_message(
        f"AutoPinger slot **{slot}** assigned to {channel.mention}."
    )


@tree.command(name="autopinger-remove", description="Remove an AutoPinger slot")
@app_commands.checks.has_permissions(administrator=True)
async def autopinger_remove(
    interaction,
    slot: app_commands.Range[int, 1, 5]
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            DELETE FROM autopinger
            WHERE guild_id = ? AND slot = ?
        """, (interaction.guild.id, slot))
        await db.commit()

    await interaction.response.send_message(
        f"AutoPinger slot **{slot}** removed."
    )


@tree.command(name="autopinger-list", description="View AutoPinger channels")
async def autopinger_list(interaction):

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT slot, channel_id, enabled
            FROM autopinger
            WHERE guild_id = ?
            ORDER BY slot
        """, (interaction.guild.id,)) as cursor:
            rows = await cursor.fetchall()

    embed = vex_embed("AutoPinger Slots")

    if not rows:
        embed.description = "No AutoPinger channels configured."
    else:
        for slot, channel_id, enabled in rows:
            channel = interaction.guild.get_channel(channel_id)
            channel_text = channel.mention if channel else "Channel unavailable"

            embed.add_field(
                name=f"Slot {slot}",
                value=f"{channel_text} • {'ON' if enabled else 'OFF'}",
                inline=False
            )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )


@tree.command(name="autopinger-toggle", description="Enable or disable an AutoPinger slot")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.choices(
    setting=[
        app_commands.Choice(name="Enable", value="on"),
        app_commands.Choice(name="Disable", value="off")
    ]
)
async def autopinger_toggle(
    interaction,
    slot: app_commands.Range[int, 1, 5],
    setting: app_commands.Choice[str]
):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            UPDATE autopinger SET enabled = ?
            WHERE guild_id = ? AND slot = ?
        """, (
            1 if setting.value == "on" else 0,
            interaction.guild.id,
            slot
        ))
        await db.commit()

    await interaction.response.send_message(
        f"AutoPinger slot {slot} is now {setting.value.upper()}."
    )


@tasks.loop(minutes=1)
async def autopinger_worker():

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT guild_id, slot, channel_id, last_user_id
            FROM autopinger WHERE enabled = 1
        """) as cursor:
            slots = await cursor.fetchall()

    for guild_id, slot, channel_id, last_user_id in slots:

        if not await is_premium(guild_id):
            continue

        guild = bot.get_guild(guild_id)
        if not guild:
            continue

        channel = guild.get_channel(channel_id)
        if not channel:
            continue

        async with aiosqlite.connect(DB_NAME) as db:
            async with db.execute("""
                SELECT user_id FROM autopinger_optins
                WHERE guild_id = ?
                ORDER BY user_id
            """, (guild_id,)) as cursor:
                optins = await cursor.fetchall()

        eligible = [
            guild.get_member(row[0])
            for row in optins
        ]

        eligible = [
            member for member in eligible
            if member and not member.bot
        ]

        if not eligible:
            continue

        eligible.sort(key=lambda member: member.id)

        next_members = [
            member for member in eligible
            if member.id > last_user_id
        ]

        selected = (
            next_members[0]
            if next_members
            else eligible[0]
        )

        try:
            message = await channel.send(
                selected.mention,
                allowed_mentions=discord.AllowedMentions(
                    users=True,
                    roles=False,
                    everyone=False
                )
            )

            await asyncio.sleep(5)
            await message.delete()

            async with aiosqlite.connect(DB_NAME) as db:
                await db.execute("""
                    UPDATE autopinger SET last_user_id = ?
                    WHERE guild_id = ? AND slot = ?
                """, (selected.id, guild_id, slot))
                await db.commit()

        except discord.HTTPException:
            continue


# ==========================================
# REMINDERS
# ==========================================

@tree.command(name="remind", description="Set a reminder")
async def remind(
    interaction,
    minutes: app_commands.Range[int, 1, 10080],
    reminder: str
):

    remind_at = (
        datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(minutes=minutes)
    )

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT INTO reminders
            (user_id, channel_id, reminder, remind_at)
            VALUES (?, ?, ?, ?)
        """, (
            interaction.user.id,
            interaction.channel.id,
            reminder,
            remind_at.isoformat()
        ))
        await db.commit()

    await interaction.response.send_message(
        f"I'll remind you in **{minutes} minutes**.",
        ephemeral=True
    )


@tasks.loop(seconds=30)
async def reminder_worker():

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT id, user_id, channel_id, reminder
            FROM reminders WHERE remind_at <= ?
        """, (now,)) as cursor:
            rows = await cursor.fetchall()

        await db.executemany(
            "DELETE FROM reminders WHERE id = ?",
            [(row[0],) for row in rows]
        )
        await db.commit()

    for reminder_id, user_id, channel_id, reminder_text in rows:
        channel = bot.get_channel(channel_id)

        if channel:
            try:
                await channel.send(
                    f"<@{user_id}> ⏰ Reminder: **{reminder_text}**",
                    allowed_mentions=discord.AllowedMentions(
                        users=True
                    )
                )
            except discord.HTTPException:
                pass


# ==========================================
# AFK SYSTEM
# ==========================================

@tree.command(name="afk", description="Set your AFK status")
async def afk(interaction, reason: str = "AFK"):

    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            INSERT OR REPLACE INTO afk
            (guild_id, user_id, reason)
            VALUES (?, ?, ?)
        """, (
            interaction.guild.id,
            interaction.user.id,
            reason
        ))
        await db.commit()

    await interaction.response.send_message(
        f"Your AFK status is set: **{reason}**",
        ephemeral=True
    )


@bot.listen("on_message")
async def vexora_afk_listener(message):

    if not message.guild or message.author.bot:
        return

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT reason FROM afk
            WHERE guild_id = ? AND user_id = ?
        """, (message.guild.id, message.author.id)) as cursor:
            own_afk = await cursor.fetchone()

        if own_afk:
            await db.execute("""
                DELETE FROM afk
                WHERE guild_id = ? AND user_id = ?
            """, (message.guild.id, message.author.id))
            await db.commit()

            try:
                await message.channel.send(
                    f"Welcome back {message.author.mention}! AFK removed.",
                    delete_after=5
                )
            except discord.HTTPException:
                pass

        for mentioned in message.mentions:
            async with db.execute("""
                SELECT reason FROM afk
                WHERE guild_id = ? AND user_id = ?
            """, (message.guild.id, mentioned.id)) as cursor:
                row = await cursor.fetchone()

            if row:
                try:
                    await message.channel.send(
                        f"💤 {mentioned.display_name} is AFK: {row[0]}",
                        delete_after=8
                    )
                except discord.HTTPException:
                    pass


# ==========================================
# UTILITY COMMANDS
# ==========================================

@tree.command(name="avatar", description="View a member's avatar")
async def avatar(
    interaction,
    member: discord.Member = None
):

    member = member or interaction.user

    embed = vex_embed(f"{member.display_name}'s Avatar")
    embed.set_image(url=member.display_avatar.url)

    await interaction.response.send_message(embed=embed)


@tree.command(name="userinfo", description="View member information")
async def userinfo(
    interaction,
    member: discord.Member = None
):

    member = member or interaction.user

    embed = vex_embed(
        f"User Information — {member.display_name}"
    )

    embed.add_field(
        name="Username",
        value=str(member),
        inline=True
    )
    embed.add_field(
        name="User ID",
        value=str(member.id),
        inline=True
    )
    embed.add_field(
        name="Joined Server",
        value=discord.utils.format_dt(member.joined_at, style="R")
        if member.joined_at else "Unknown",
        inline=False
    )
    embed.add_field(
        name="Account Created",
        value=discord.utils.format_dt(member.created_at, style="R"),
        inline=False
    )

    embed.set_thumbnail(url=member.display_avatar.url)

    await interaction.response.send_message(embed=embed)


@tree.command(name="serverinfo", description="View server information")
async def serverinfo(interaction):

    guild = interaction.guild

    embed = vex_embed(f"{guild.name} Information")

    embed.add_field(
        name="Server ID",
        value=str(guild.id),
        inline=True
    )
    embed.add_field(
        name="Members",
        value=str(guild.member_count),
        inline=True
    )
    embed.add_field(
        name="Channels",
        value=str(len(guild.channels)),
        inline=True
    )
    embed.add_field(
        name="Roles",
        value=str(len(guild.roles)),
        inline=True
    )
    embed.add_field(
        name="Owner",
        value=f"<@{guild.owner_id}>",
        inline=True
    )
    embed.add_field(
        name="Created",
        value=discord.utils.format_dt(guild.created_at, style="D"),
        inline=False
    )

    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    await interaction.response.send_message(embed=embed)


@tree.command(name="announce", description="Send a server announcement")
@app_commands.checks.has_permissions(manage_guild=True)
async def announce(
    interaction,
    channel: discord.TextChannel,
    message: str
):

    await channel.send(
        embed=vex_embed("📢 Announcement", message)
    )

    await interaction.response.send_message(
        f"Announcement sent to {channel.mention}.",
        ephemeral=True
    )


@tree.command(name="vhelp", description="View Vexora commands")
async def vhelp(interaction):

    embed = vex_embed(
        "Vexora Command Center",
        "Here are the available command categories."
    )

    embed.add_field(
        name="🛡️ Moderation",
        value="/ban • /unban • /kick • /timeout • /warn • /warnings • /purge",
        inline=False
    )

    embed.add_field(
        name="🎫 Tickets",
        value="/ticketsetup • /ticketcategory • /ticketadd • /ticketremove",
        inline=False
    )

    embed.add_field(
        name="⚙️ Server",
        value="/setwelcome • /setgoodbye • /setlog • /setautorole",
        inline=False
    )

    embed.add_field(
        name="💰 Economy",
        value="/balance • /daily • /work • /transfer • /shop • /buy • /inventory",
        inline=False
    )

    embed.add_field(
        name="⭐ Levels",
        value="/level • /leaderboard",
        inline=False
    )

    embed.add_field(
        name="🎉 Giveaways",
        value="/giveaway • /endgiveaway • /reroll",
        inline=False
    )

    embed.add_field(
        name="🔔 AutoPinger",
        value="/autopinger-set • /autopinger-remove • /autopinger-list • /autopinger-optin • /autopinger-optout",
        inline=False
    )

    embed.add_field(
        name="🔧 Utility",
        value="/avatar • /userinfo • /serverinfo • /poll • /remind • /afk",
        inline=False
    )

    await interaction.response.send_message(embed=embed)


# ==========================================
# RESTORE PERSISTENT VIEWS AND TASKS
# ==========================================

@bot.listen("on_ready")
async def vexora_restore_systems():

    await setup_extra_database()

    # Restore persistent ticket buttons
    bot.add_view(TicketView())
    bot.add_view(TicketControlView())

    # Restore active giveaway buttons
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("""
            SELECT id FROM giveaways WHERE ended = 0
        """) as cursor:
            active_giveaways = await cursor.fetchall()

    for row in active_giveaways:
        bot.add_view(GiveawayJoinView(row[0]))

    # Start background tasks only once
    if not giveaway_checker.is_running():
        giveaway_checker.start()

    if not reminder_worker.is_running():
        reminder_worker.start()

    if not autopinger_worker.is_running():
        autopinger_worker.start()

    print("Vexora extra systems loaded!")


# ==========================================
# FINAL BOT STARTUP
# ==========================================

if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError(
            "DISCORD_TOKEN is missing. Add it in Railway Variables."
        )

    
# ==========================================
# VEXORA PROFILE + PREMIUM HELP
# ==========================================

OWNER_ID = 1495419933943922920


async def check_owner(interaction):
    if interaction.user.id != OWNER_ID:
        await interaction.response.send_message(
            "❌ Only the Vexora owner can use this command.",
            ephemeral=True
        )
        return False
    return True


async def get_bot_member(guild):
    return guild.get_member(bot.user.id)


# ==========================================
# SERVER-SPECIFIC PROFILE
# ADMIN ONLY
# ==========================================

@tree.command(name="serverpfp", description="Set Vexora's server avatar")
@app_commands.checks.has_permissions(administrator=True)
async def serverpfp(interaction, image: discord.Attachment):
    await interaction.response.defer(ephemeral=True)

    try:
        if image.content_type not in (
            "image/png", "image/jpeg",
            "image/webp", "image/gif"
        ):
            return await interaction.followup.send(
                "Upload PNG, JPG, WEBP or GIF.",
                ephemeral=True
            )

        if image.size > 10 * 1024 * 1024:
            return await interaction.followup.send(
                "Image must be under 10 MB.",
                ephemeral=True
            )

        member = await get_bot_member(interaction.guild)
        await member.edit(avatar=await image.read())

        await interaction.followup.send(
            "✅ Server avatar updated!"
        )

    except discord.HTTPException as error:
        await interaction.followup.send(
            f"Update failed: {error}",
            ephemeral=True
        )


@tree.command(name="serverbanner", description="Set Vexora's server banner")
@app_commands.checks.has_permissions(administrator=True)
async def serverbanner(interaction, image: discord.Attachment):
    await interaction.response.defer(ephemeral=True)

    try:
        if image.content_type not in (
            "image/png", "image/jpeg",
            "image/webp", "image/gif"
        ):
            return await interaction.followup.send(
                "Upload PNG, JPG, WEBP or GIF.",
                ephemeral=True
            )

        if image.size > 10 * 1024 * 1024:
            return await interaction.followup.send(
                "Image must be under 10 MB.",
                ephemeral=True
            )

        member = await get_bot_member(interaction.guild)
        await member.edit(banner=await image.read())

        await interaction.followup.send(
            "✅ Server banner updated!"
        )

    except discord.HTTPException as error:
        await interaction.followup.send(
            f"Update failed: {error}",
            ephemeral=True
        )


@tree.command(name="serverbio", description="Set Vexora's server bio")
@app_commands.checks.has_permissions(administrator=True)
async def serverbio(interaction, bio: str):

    if len(bio) > 190:
        return await interaction.response.send_message(
            "Bio must be under 190 characters.",
            ephemeral=True
        )

    try:
        member = await get_bot_member(interaction.guild)
        await member.edit(bio=bio)

        await interaction.response.send_message(
            "✅ Server bio updated!",
            ephemeral=True
        )

    except discord.HTTPException as error:
        await interaction.response.send_message(
            f"Update failed: {error}",
            ephemeral=True
        )


@tree.command(name="resetserverprofile", description="Reset server profile")
@app_commands.checks.has_permissions(administrator=True)
async def resetserverprofile(interaction):

    try:
        member = await get_bot_member(interaction.guild)

        await member.edit(
            avatar=None,
            banner=None,
            bio=None
        )

        await interaction.response.send_message(
            "✅ Server profile reset!",
            ephemeral=True
        )

    except discord.HTTPException as error:
        await interaction.response.send_message(
            f"Reset failed: {error}",
            ephemeral=True
        )


# ==========================================
# GLOBAL PROFILE
# OWNER ONLY
# ==========================================

@tree.command(name="globalpfp", description="Change global bot avatar")
async def globalpfp(interaction, image: discord.Attachment):

    if not await check_owner(interaction):
        return

    await interaction.response.defer(ephemeral=True)

    try:
        if image.content_type not in (
            "image/png", "image/jpeg",
            "image/webp", "image/gif"
        ):
            return await interaction.followup.send(
                "Upload PNG, JPG, WEBP or GIF.",
                ephemeral=True
            )

        if image.size > 10 * 1024 * 1024:
            return await interaction.followup.send(
                "Image must be under 10 MB.",
                ephemeral=True
            )

        await bot.user.edit(avatar=await image.read())

        await interaction.followup.send(
            "✅ Global avatar updated!"
        )

    except discord.HTTPException as error:
        await interaction.followup.send(
            f"Update failed: {error}",
            ephemeral=True
        )


@tree.command(name="globalbanner", description="Change global bot banner")
async def globalbanner(interaction, image: discord.Attachment):

    if not await check_owner(interaction):
        return

    await interaction.response.defer(ephemeral=True)

    try:
        if image.content_type not in (
            "image/png", "image/jpeg",
            "image/webp", "image/gif"
        ):
            return await interaction.followup.send(
                "Upload PNG, JPG, WEBP or GIF.",
                ephemeral=True
            )

        if image.size > 10 * 1024 * 1024:
            return await interaction.followup.send(
                "Image must be under 10 MB.",
                ephemeral=True
            )

        await bot.user.edit(banner=await image.read())

        await interaction.followup.send(
            "✅ Global banner updated!"
        )

    except discord.HTTPException as error:
        await interaction.followup.send(
            f"Update failed: {error}",
            ephemeral=True
        )


# ==========================================
# GLOBAL WATCHING / THINKING STATUS
# OWNER ONLY
# ==========================================

@tree.command(name="globalstatus", description="Change global bot status")
@app_commands.choices(
    activity_type=[
        app_commands.Choice(name="Watching", value="watching"),
        app_commands.Choice(name="Thinking", value="thinking"),
        app_commands.Choice(name="Playing", value="playing")
    ]
)
async def globalstatus(
    interaction,
    activity_type: app_commands.Choice[str],
    text: str
):

    if not await check_owner(interaction):
        return

    if len(text) > 128:
        return await interaction.response.send_message(
            "Status must be 128 characters or fewer.",
            ephemeral=True
        )

    if activity_type.value == "watching":
        activity = discord.Activity(
            type=discord.ActivityType.watching,
            name=text
        )
    elif activity_type.value == "thinking":
        activity = discord.Game(name=f"Thinking... {text}")
    else:
        activity = discord.Game(name=text)

    try:
        await bot.change_presence(activity=activity)

        await interaction.response.send_message(
            f"✅ Global status updated: **{activity_type.name}: {text}**",
            ephemeral=True
        )

    except discord.HTTPException as error:
        await interaction.response.send_message(
            f"Status update failed: {error}",
            ephemeral=True
        )


# ==========================================
# PREMIUM HELP
# ==========================================

@tree.command(name="premiumhelp", description="View Vexora premium features")
async def premiumhelp(interaction):

    embed = vex_embed(
        "💎 VEXORA PREMIUM",
        "Unlock additional features for your server!"
    )

    embed.add_field(
        name="🔔 Ping on Join",
        value="Normal: 1 ping\nPremium: Up to 3 pings",
        inline=False
    )

    embed.add_field(
        name="🔄 AutoPinger",
        value=(
            "Premium only\n"
            "• Up to 5 channel slots\n"
            "• Member rotation\n"
            "• Individual slot controls\n"
            "• Opt-in and opt-out"
        ),
        inline=False
    )

    embed.add_field(
        name="⭐ Premium Commands",
        value=(
            "`/premiumstatus` — Check server premium\n"
            "`/premiumhelp` — View premium features"
        ),
        inline=False
    )

    await interaction.response.send_message(embed=embed)


@tree.command(name="premiumstatus", description="Check server premium status")
async def premiumstatus(interaction):

    enabled = await is_premium(interaction.guild.id)

    if enabled:
        description = (
            "💎 **Premium Active!**\n"
            "This server has access to premium features."
        )
    else:
        description = (
            "Normal plan active.\n"
            "Use `/premiumhelp` to view premium features."
        )

    await interaction.response.send_message(
        embed=vex_embed("Premium Status", description),
        ephemeral=True
    )


    bot.run(TOKEN)
