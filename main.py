import discord
from discord.ext import tasks
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import asyncio
import signal
import time
import logging
import pytz
from datetime import datetime, timedelta
import shutil
import os
import zipfile
import io
import json
import aiohttp
from typing import Optional

from lib.bot.event_handlers import *
from lib.features.on_message_functions import *
from lib.bot.setup_commands import define_commands
from config import *
import config
from lib.features.summary import initialize_summary_data, update_summary_data, post_summary
from lib.economy.prediction_system import Prediction, _load as load_predictions, _save as save_predictions
from lib.economy.economy_manager import add_bb, get_all_balances as load_ukpence_data
from lib.economy.economy_stats_html import create_economy_stats_image
from database import init_db
from lib import chronicle
from lib.core.americanisms import correct_americanisms
from lib.core.webhook_utils import send_as_webhook
from lib.core.file_operations import load_webhook_deletions, save_webhook_deletions

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_PART_SIZE = 8 * 1024 * 1024


from lib.bot.backup_manager import (
    DatabaseRecoveryError,
    JSONRecoveryError,
    restore_database_if_missing,
    restore_json_if_missing,
)


class AClient(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.guilds = True
        # No send from Vic may ever ping @everyone/@here; a per-send AllowedMentions only overrides what it sets.
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions(everyone=False))
        self.synced = False
        self.maintenance_mode = False  # set True during graceful shutdown to refuse new coin-deducting actions
        self._shutting_down = False    # re-entrancy guard for graceful_shutdown
        self._prediction_backfill_done = False  # on_ready button-backfill runs once per process
        self._ready_initialisation_state = "pending"
        self._scheduler_jobs_registered = False
        # APScheduler's default grace is 1 second, so any job due while the event loop was busy for longer was silently
        # skipped (the booster bonus and the winter rank colours at midnight on 25 Dec 2026). Late runs still happen now,
        # and several missed runs of one job become a single run.
        self.scheduler = AsyncIOScheduler(job_defaults={"misfire_grace_time": 300, "coalesce": True})
        self.image_cache = {}
        self.stage_events=set()
        self.stage_join_times={}
        self.reply_chains = {} # (channel_id, user_id) -> consecutive reply count
        self.last_reply_user = {} # channel_id -> user_id of the last reply in that channel
        self.message_repliers = {} # message_id -> set(user_ids)
        self.predictions={int(k):Prediction.from_dict(v) for k,v in load_predictions().items()}
        self._pending_uploads = {}  # For custom emoji/sticker uploads
        self.session: Optional[aiohttp.ClientSession] = None

    def reload_recovered_json_state(self):
        """Refresh constructor-loaded state after disaster recovery, before login."""
        self.predictions = {
            int(key): Prediction.from_dict(value)
            for key, value in load_predictions().items()
        }

    async def setup_hook(self):
        self.session = aiohttp.ClientSession()
        import config
        # Where the chronicle's gap starts: read now, before the gateway connects,
        # because the first live write after READY overwrites it.
        from lib.chronicle.catchup import read_last_alive
        self._chronicle_gap_start = read_last_alive()
        self._chronicle_disconnected_at = None
        self._chronicle_first_ready = True
        # A member may share their card from an older Wrapped DM after a restart.
        try:
            from commands.social.wrapped import ShareCard, run_wrapped_queue
            self.add_dynamic_items(ShareCard)
            self._wrapped_queue = asyncio.create_task(run_wrapped_queue(self))
        except Exception:
            logger.exception("Could not start Wrapped delivery and card sharing")
        # Persistent 'Ask a follow-up' buttons on moderation analysis reports.
        try:
            from commands.moderation.user_analysis import FollowupButton
            self.add_dynamic_items(FollowupButton)
        except Exception as e:
            logger.warning(f"Could not register Analyse User follow-up button: {e}")
        # 'Turn Vic on' buttons on persona bot passes, which sit in DMs until used.
        try:
            from lib.features.persona_control import PassButton
            self.add_dynamic_items(PassButton)
        except Exception as e:
            logger.warning(f"Could not register persona pass button: {e}")
        # Approve / Reject / Reply on the watcher skill's task board in #bot-workshop. The
        # board is posted over REST by the session, so only these handlers see the presses.
        try:
            from lib.bot.cabinet_board import BUTTONS as BOARD_BUTTONS
            self.add_dynamic_items(*BOARD_BUTTONS)
        except Exception as e:
            logger.warning(f"Could not register task board buttons: {e}")
        # Buttons on Vic's control panel thread under #bot-workshop (news feed, bank, flags,
        # overnight mute, UKP handouts, titles). The custom_id carries the card and action.
        try:
            from lib.bot.control_panel import BUTTONS as CONTROL_PANEL_BUTTONS
            self.add_dynamic_items(*CONTROL_PANEL_BUTTONS)
        except Exception as e:
            logger.warning(f"Could not register control panel buttons: {e}")
        # Remove / Keep on the news forum's tag dispute cards (Jev disagrees with a member's tag).
        try:
            from lib.features.news_tag_disputes import BUTTONS as TAG_DISPUTE_BUTTONS
            self.add_dynamic_items(*TAG_DISPUTE_BUTTONS)
            from lib.features.news_subscriptions import BUTTONS as NEWS_SUBSCRIBE_BUTTONS
            self.add_dynamic_items(*NEWS_SUBSCRIBE_BUTTONS)
        except Exception as e:
            logger.warning(f"Could not register tag dispute buttons: {e}")
        # Persistent 'Remove timeout' buttons on join-watch police station reports.
        try:
            from commands.moderation.join_watch import UntimeoutButton
            self.add_dynamic_items(UntimeoutButton)
            from commands.moderation.join_clusters import (
                AppealAcceptButton, AppealButton, AppealRejectButton,
                BanClusterButton, DismissButton, MassBanButton,
                QuarantineClusterButton, WatchAllButton,
            )
            from lib.core.behaviour_watch import (
                CoordBanButton, CoordDismissButton, CoordTimeoutButton,
                TakeoverDismissButton, TakeoverTimeoutButton,
            )
            self.add_dynamic_items(CoordTimeoutButton, CoordBanButton, CoordDismissButton,
                                   TakeoverTimeoutButton, TakeoverDismissButton)
            # Ban / time out / analyse / ignore on automated reports. One set for every
            # detector - the report kind rides in the custom_id.
            from lib.core.mod_actions import BUTTONS as MOD_ACTION_BUTTONS
            self.add_dynamic_items(*MOD_ACTION_BUTTONS)
            # "Transcribe this voice note" - the id is in the custom_id, so a button posted
            # before the last restart still works.
            from lib.features.voice_notes import ToggleButton, TranscribeButton
            self.add_dynamic_items(TranscribeButton, ToggleButton)
            # Pardon on the police station's Spayed cards.
            from lib.features.ball_spay import PardonButton
            self.add_dynamic_items(PardonButton)
            self.add_dynamic_items(MassBanButton, BanClusterButton,
                                   QuarantineClusterButton, WatchAllButton, DismissButton,
                                   # Appeal buttons live in DMs indefinitely, so they must
                                   # be re-registered on every boot or an old DM goes dead.
                                   AppealButton, AppealAcceptButton, AppealRejectButton)
        except Exception as e:
            logger.warning(f"Could not register join-watch untimeout button: {e}")
        from lib.economy.prediction_system import BetButtons, build_prediction_layout
        for p in self.predictions.values():
            if not p.locked:
                if getattr(config, "PREDICTION_CV2_ENABLED", False):
                    view, _ = build_prediction_layout(p, self, interactive=True)
                    self.add_view(view, message_id=p.msg_id)
                else:
                    self.add_view(BetButtons(p), message_id=p.msg_id)
        
        # Load persistent iceberg approval views
        from database import DatabaseManager
        from lib.economy.shop_items import IcebergApprovalView
        try:
            rows = DatabaseManager.fetch_all("SELECT id FROM pending_iceberg_submissions WHERE status = 'pending'")
            for row in rows:
                self.add_view(IcebergApprovalView(row[0]))
            logger.info(f"Registered {len(rows)} persistent iceberg approval views.")
        except Exception as e:
            logger.warning(f"Could not load persistent iceberg views: {e}")

        # Load persistent custom rank-background approval views
        from lib.economy.shop_items import RankBgApprovalView
        try:
            bg_rows = DatabaseManager.fetch_all("SELECT id FROM pending_rank_background_submissions WHERE status = 'pending'")
            for row in bg_rows:
                self.add_view(RankBgApprovalView(row[0]))
            logger.info(f"Registered {len(bg_rows)} persistent rank-background approval views.")
        except Exception as e:
            logger.warning(f"Could not load persistent rank-background views: {e}")

        # Load persistent scheduled-prediction cancel views
        from lib.economy.prediction_system import CancelScheduledPredView
        try:
            sched_rows = DatabaseManager.fetch_all(
                "SELECT id, cm_message_id FROM scheduled_predictions WHERE status = 'pending' AND cm_message_id IS NOT NULL"
            )
            for sched_id, cm_msg_id in sched_rows:
                self.add_view(CancelScheduledPredView(sched_id), message_id=int(cm_msg_id))
            logger.info(f"Registered {len(sched_rows)} persistent scheduled-pred cancel views.")
        except Exception as e:
            logger.warning(f"Could not load persistent scheduled-pred views: {e}")

        # Global persistent casino lobby view so /casino menu buttons survive restarts.
        try:
            from commands.economy.casino import build_casino_menu, CasinoLeaderboardView
            self.add_view(build_casino_menu())
            self.add_view(CasinoLeaderboardView())  # leaderboard dropdown (public, persistent)
            logger.info("Registered persistent casino lobby + leaderboard views.")
        except Exception as e:
            logger.warning(f"Could not register casino lobby view: {e}")

        # Register persistent server verification button
        try:
            from commands.moderation.verification import ServerVerificationView
            self.add_view(ServerVerificationView())
            logger.info("Registered persistent server verification view.")
        except Exception as e:
            logger.warning(f"Could not register server verification view: {e}")

        # One-off persistent re-attachment for Shuto's pending Lucky Dip spin
        try:
            from lib.economy.shop_items import SHOP_ITEMS, LuckyDipCaseItem
            from lib.economy.shop_ui import LuckyDipCaseSpinView
            item = next((i for i in SHOP_ITEMS if isinstance(i, LuckyDipCaseItem)), None)
            if item:
                self.add_view(
                    LuckyDipCaseSpinView(item.outcomes, item.price, custom_id="9fc5f0ebf88706481ecfec9cccba0917"),
                    message_id=1541458702060757043
                )
                logger.info("Registered persistent view for pending Lucky Dip message 1541458702060757043.")
        except Exception as e:
            logger.warning(f"Could not register pending Lucky Dip view: {e}")

        # Persistent view for Vic Live Chatbot Dashboard in #bot-workshop
        try:
            from lib.features.chat_responder import ChatbotDashboardView
            self.add_view(ChatbotDashboardView())
            logger.info("Registered persistent view for ChatbotDashboardView.")
        except Exception as e:
            logger.warning(f"Could not register ChatbotDashboardView: {e}")

        # Big Brother (temporary event): control panel buttons + public vote buttons.
        if getattr(config, "BIG_BROTHER_ENABLED", False):
            try:
                from lib.features.big_brother import (AckButton, BigBrotherControlView, HousePanelView,
                                                      MyVoteButton, RoundupReviewView, VoteButton,
                                                      PublicVoteControlView, PublicSaveButton, PublicEvictButton, PublicWinButton)
                from lib.features.big_brother_shop import ShopBrowseButton
                self.add_view(BigBrotherControlView())
                self.add_view(HousePanelView())
                self.add_view(RoundupReviewView())
                self.add_view(PublicVoteControlView())
                self.add_dynamic_items(VoteButton, MyVoteButton, AckButton, ShopBrowseButton, PublicSaveButton, PublicEvictButton, PublicWinButton)
                logger.info("Registered Big Brother control panel + vote buttons.")
            except Exception as e:
                logger.warning(f"Could not register Big Brother views: {e}")

        # Secret Santa (one-off event): the coordinators' control panel buttons.
        if getattr(config, "SECRET_SANTA_ENABLED", False):
            try:
                from lib.features.secret_santa import (ControlButton, DetailsButton, DetailsReviewButton,
                                                       ReceivedButton, SentButton)
                self.add_dynamic_items(ControlButton, DetailsButton, DetailsReviewButton, SentButton, ReceivedButton)
                logger.info("Registered Secret Santa buttons.")
            except Exception as e:
                logger.warning(f"Could not register Secret Santa buttons: {e}")

        # Advent calendar: the 25 window buttons and the test panel. The custom_id carries the window.
        if getattr(config, "ADVENT_ENABLED", False):
            try:
                from lib.features.advent import BUTTONS as ADVENT_BUTTONS
                self.add_dynamic_items(*ADVENT_BUTTONS)
                logger.info("Registered advent calendar buttons.")
            except Exception as e:
                logger.warning(f"Could not register advent calendar buttons: {e}")

        logger.info("Persistent prediction views registered in setup_hook.")

        # The ukplace activities API (Wordle as a Discord Activity). Inside this process on
        # purpose: it pays through the same database lock and state files as /wordle.
        try:
            from lib.activities.server import start as start_activities
            await start_activities(self)
        except Exception:
            logger.exception("could not start the ukplace activities API")

    async def on_ready(self):
        # Open chronicle.db up front so a disk or permissions problem shows in the boot
        # log rather than silently, inside the writer thread, hours later. A one-row
        # probe, off the loop: anything that counts rows here scans millions of them
        # and stalls the gateway heartbeat.
        try:
            from lib.chronicle.db import ChronicleDB
            version = await asyncio.to_thread(
                ChronicleDB.fetch_one, "SELECT value FROM meta WHERE key = 'schema_version'")
            logger.info("Chronicle ready (schema %s)", version[0] if version else "?")
        except Exception:
            logger.exception("could not open the chronicle database")

        # Every fresh gateway session (a restart, or a reconnect that couldn't RESUME)
        # missed whatever happened while we weren't listening. Ask Discord for it.
        # A RESUME replays the missed events itself and never reaches on_ready.
        try:
            from lib.chronicle.catchup import catch_up
            boundary = datetime.now(pytz.utc)
            if self._chronicle_first_ready:
                reason, gap_start = "restart", self._chronicle_gap_start
            else:
                reason, gap_start = "reconnect", self._chronicle_disconnected_at
            self._chronicle_first_ready = False
            self._chronicle_disconnected_at = None
            asyncio.create_task(catch_up(self, GUILD_ID, gap_start, boundary, reason))
        except Exception:
            logger.exception("could not start the chronicle catch-up")

        # Ensure chatbot controller dashboard is active in its dedicated thread
        try:
            from lib.features.chat_responder import ensure_chatbot_dashboard_message
            asyncio.create_task(ensure_chatbot_dashboard_message(self))
        except Exception:
            logger.exception("could not ensure chatbot controller dashboard message")

        # Persona bot card in the same thread: start/stop the full Vic and set its channel modes
        try:
            from lib.features.persona_control import ensure_persona_card
            asyncio.create_task(ensure_persona_card(self))
        except Exception:
            logger.exception("could not ensure the persona bot card")

        # Vic's server avatar follows which Vic is on: green T1, blue T2, red T3 (Owen, 18 Dec 2026).
        try:
            from lib.features import vic_avatar
            vic_avatar.start(self)
        except Exception:
            logger.exception("could not start the tier avatar loop")

        # Vic's control panel thread: create it and its message if missing, redraw it, keep it fresh.
        try:
            from lib.bot.control_panel import ensure_panel
            asyncio.create_task(ensure_panel(self))
        except Exception:
            logger.exception("could not ensure the control panel")

        # Tree payout lines whose 10-minute self-delete was lost to a restart.
        from lib.features.ukp_rewards import clear_stale_tree_payouts
        asyncio.create_task(clear_stale_tree_payouts(self))

        if getattr(config, "BIG_BROTHER_ENABLED", False):
            try:
                from lib.features.big_brother import ensure_panels
                asyncio.create_task(ensure_panels(self))
            except Exception:
                logger.exception("could not ensure Big Brother control panel")

        if getattr(config, "ADVENT_ENABLED", False):
            try:
                from lib.features.advent import ensure_calendar
                asyncio.create_task(ensure_calendar(self))
            except Exception:
                logger.exception("could not ensure the advent calendar")

        if getattr(config, "SECRET_SANTA_ENABLED", False):
            try:
                from lib.features.secret_santa import ensure_panel as ensure_secret_santa_panel
                asyncio.create_task(ensure_secret_santa_panel(self))
            except Exception:
                logger.exception("could not ensure the Secret Santa panel")

        # Registered before anything else can trip a detector. The money rules hang off
        # economy_manager, which has no route to a client of its own, so without this an
        # alert raised during startup would be dropped rather than posted.
        try:
            from lib.core import detection
            detection.set_client(self)
        except Exception:
            logger.exception("could not register the detection client")

        ready_initialised = await on_ready(self, tree, self.scheduler)
        if not ready_initialised:
            return

        # The two loops below are a one-off cosmetic backfill of buttons onto
        # already-posted prediction / scheduled-pred messages. on_ready fires on
        # every gateway reconnect, so gate it to run once per process (mirrors the
        # self.synced convention) - otherwise every reconnect re-edits every card.
        # Flag is set BEFORE the loops so a reconnect mid-sleep can't start a 2nd pass.
        if self._prediction_backfill_done:
            return
        self._prediction_backfill_done = True
        # Proactively update existing predictions to show the new button
        from lib.economy.prediction_system import _edit_prediction_message
        for p in list(self.predictions.values()):
            if not p.locked:
                try:
                    channel = None
                    if p.channel_id:
                        channel = self.get_channel(p.channel_id) or await self.fetch_channel(p.channel_id)
                    else:
                        # Fallback: try to find it in the Polls channel or other likely places
                        # For now, let's just try CHANNELS.POLLS if it exists in config
                        if hasattr(CHANNELS, 'POLLS'):
                            channel = self.get_channel(CHANNELS.POLLS) or await self.fetch_channel(CHANNELS.POLLS)
                    
                    if not channel:
                        continue

                    msg = await channel.fetch_message(p.msg_id)
                    # Update channel_id if it was missing
                    if not p.channel_id:
                        p.channel_id = msg.channel.id
                        from lib.economy.prediction_system import _save as _save_preds
                        _save_preds({k: v.to_dict() for k, v in self.predictions.items()})

                    await _edit_prediction_message(msg, p, self, interactive=True)
                    logger.info(f"Updated live prediction {p.msg_id} with new view.")
                    await asyncio.sleep(1) # Small delay to be polite to the API
                except Exception as e:
                    logger.warning(f"Could not update prediction {p.msg_id}: {e}")

        # Proactively update existing pending iceberg submissions to show the new edit/amend buttons
        try:
            from lib.economy.shop_items import IcebergApprovalView
            cm_channel = self.get_channel(CHANNELS.COMMUNITY_MANAGEMENT) or await self.fetch_channel(CHANNELS.COMMUNITY_MANAGEMENT)
            if cm_channel:
                rows = DatabaseManager.fetch_all("SELECT id, message_id FROM pending_iceberg_submissions WHERE status = 'pending'")
                for r in rows:
                    sub_id, msg_id = r[0], (r[1] if len(r) > 1 and r[1] else None)
                    if msg_id:
                        try:
                            msg = await cm_channel.fetch_message(int(msg_id))
                            if msg and msg.embeds:
                                await msg.edit(view=IcebergApprovalView(sub_id))
                                logger.info(f"Updated pending iceberg submission message {msg_id} with new view.")
                                await asyncio.sleep(0.5)
                        except Exception as me:
                            logger.debug(f"Could not update iceberg message {msg_id}: {me}")
        except Exception as e:
            logger.warning(f"Could not backfill iceberg submission views: {e}")

        # (Removed the on-ready scheduled-prediction button backfill: it re-edited every
        # pending CM announcement on each restart, 429-storming the API and stalling the
        # event loop. The cancel buttons already work via the persistent views registered
        # in __init__, so the backfill was redundant.)


    async def on_message(self, message):
        # Permanent history first: every early return below (bots, Ballsdex, DISBOARD)
        # would otherwise punch a hole in the year-in-review stats.
        chronicle.record_message(message)

        # Vic's own chat answers are remembered so a reply-ping to one carries the chat on.
        if self.user and message.author.id == self.user.id:
            from lib.features.chat_responder import note_own_message
            note_own_message(message)
            # The persona bot shares this account, so its replies show up here too.
            from lib.features import persona_control
            persona_control.note_own_message(message)

        if message.author.id == USERS.COUNTRYBALL_BOT:
            # Gather all text from content, embeds, and component labels
            full_text = message.content or ""
            if message.embeds:
                for e in message.embeds:
                    if e.title:
                        full_text += " " + e.title
                    if e.description:
                        full_text += " " + e.description
                    for f in e.fields:
                        full_text += f" {f.name} {f.value}"
            if message.components:
                for row in message.components:
                    for comp in getattr(row, "children", []):
                        if getattr(comp, "label", None):
                            full_text += " " + comp.label

            text_clean = " ".join(full_text.lower().split())
            logger.info("Ballsdex message received in channel %s: %r", message.channel.id, text_clean[:200])
            # A catch: Spayed straight away if it takes the catcher over the line.
            from lib.features.ball_spay import on_catch
            asyncio.create_task(on_catch(self, message))
            
            # Check for spawn message trigger or image attachment / button spawn
            if ("countryball" in text_clean or "catch me" in text_clean) and ("appeared" in text_clean or "spawned" in text_clean or "wild" in text_clean or message.components):
                target_channel = message.channel
                await target_channel.send(
                    f"<@&{ROLES.BALL_INSPECTOR}> A wild countryball appeared!"
                )
                return

        if message.author.id == 557628352828014614 and message.embeds:
            handle_ticket_closed_message(self, message)
            return

        # Grow-a-Tree watering reward (the tree bot is a bot, so handle before the filter).
        if message.channel.id == TREE_CHANNEL_ID and message.author.id == GROW_A_TREE_BOT_ID:
            from lib.features.ukp_rewards import handle_tree_watering
            asyncio.create_task(handle_tree_watering(self, message))
            return

        # DISBOARD bump reward (DISBOARD is a bot, so handle before the filter).
        if message.author.id == DISBOARD_BOT_ID:
            from lib.features.ukp_rewards import handle_bump_reward
            asyncio.create_task(handle_bump_reward(self, message))
            return

        if message.author.bot:
            return

        # Rolling archive so bulk deletes (ban purges / mod sweeps) can be logged later.
        from lib.features.message_archive import archive_message
        archive_message(message)

        # Quotes thread: only boosters and thread moderators type in there.
        from commands.social.quote import guard_quotes_thread
        if await guard_quotes_thread(message):
            return

        # County Balls: chat activity fills the spawn bar (config-gated inside).
        from lib.features.counties import county_on_message
        asyncio.create_task(county_on_message(self, message))

        # Big Brother house channel: activity tracking + auto-judged challenges.
        if getattr(config, "BIG_BROTHER_ENABLED", False):
            from lib.features.big_brother import on_house_message
            from lib.features.big_brother_teams import is_room
            if getattr(config, "BIG_BROTHER_HOUSE_CHANNEL", 0) in (
                    message.channel.id, getattr(message.channel, "parent_id", None)) or is_room(message.channel.id):
                asyncio.create_task(on_house_message(self, message))
        # Big Brother control channel: the host pastes a shop catalogue after pressing Add items.
        if getattr(config, "BIG_BROTHER_ENABLED", False) and \
                message.channel.id == getattr(config, "BIG_BROTHER_CONTROL_CHANNEL", 0):
            from lib.features.big_brother_shop import maybe_capture
            asyncio.create_task(maybe_capture(self, message))

        if message.type == discord.MessageType.auto_moderation_action:
            target_user_id_str = None
            if message.embeds:
                embed = message.embeds[0]
                for field in embed.fields:
                    if field.name.lower() == "user":
                        import re
                        match = re.search(r"<@!?(\d+)>", field.value)
                        if match:
                            target_user_id_str = match.group(1)
                        break

            target_user = None
            if target_user_id_str:
                try:
                    target_user = await self.fetch_user(int(target_user_id_str))
                except (discord.NotFound, ValueError):
                    logger.warning(f"Could not find user for automod DM: {target_user_id_str}")

            if target_user:
                member = message.guild.get_member(target_user.id)
                if member and any(role.id == ROLES.DONT_DM_WHEN_MESSAGE_BLOCKED for role in member.roles):
                    return

                rule_name = embed.fields[0].value
                channel_mention = embed.fields[1].value
                bad_word = embed.fields[4].value

                button = discord.ui.Button(
                        custom_id = f"role_{ROLES.DONT_DM_WHEN_MESSAGE_BLOCKED}",
                        label = "Toggle DMs when a message is blocked",
                        style = discord.ButtonStyle.primary
                    )

                view = discord.ui.View(timeout=None)
                view.add_item(button)

                try:
                    await target_user.send(
                        f"Your message in {channel_mention} was blocked due to it triggering **{rule_name}** filter. The flagged word/phrase was ||{bad_word}||.",
                        view=view
                    )
                except discord.Forbidden:
                    logger.warning(f"Cannot DM user {target_user.id} (automod notification).")
            return

        if await handle_hate_speech_message(self, message):
            return

        from lib.core.blocked_media import check_blocked_media
        if await check_blocked_media(self, message):
            return

        from lib.core.whitespace_moderation import check_whitespace_spam
        if await check_whitespace_spam(self, message):
            return

        initialize_summary_data()
        update_summary_data("messages", channel_id=message.channel.id)
        update_summary_data("active_members", user_id=message.author.id)

        # Holiday badges
        now = datetime.now()
        from lib.bot.event_handlers import award_badge_with_notify
        if now.month == 12 and now.day == 25:
            await award_badge_with_notify(self, message.author.id, 'christmas')
        elif now.month == 10 and now.day == 31:
            await award_badge_with_notify(self, message.author.id, 'halloween')

        # Reply logic (Chain and Popular)
        ch_id = message.channel.id
        if message.reference and message.reference.message_id:
            try:
                referenced_msg = message.reference.cached_message or await message.channel.fetch_message(message.reference.message_id)
                if referenced_msg and referenced_msg.author.id != message.author.id:
                    # 1. Reply Chain (A -> B -> A -> B), tracked PER CHANNEL so
                    #    interleaved replies in unrelated channels can't spuriously
                    #    advance or reset someone's chain.
                    chain_key = (ch_id, message.author.id)
                    if self.last_reply_user.get(ch_id) == referenced_msg.author.id:
                        self.reply_chains[chain_key] = self.reply_chains.get(chain_key, 0) + 1
                        if self.reply_chains[chain_key] >= 3:
                            await award_badge_with_notify(self, message.author.id, 'reply_chain')
                            # Reset chain for this user after awarding to prevent spam
                            self.reply_chains[chain_key] = 0
                    else:
                        self.reply_chains[chain_key] = 1
                    self.last_reply_user[ch_id] = message.author.id

                    # 2. Popular Badge (3 people reply to one message)
                    ref_id = referenced_msg.id
                    if ref_id not in self.message_repliers:
                        self.message_repliers[ref_id] = set()
                    self.message_repliers[ref_id].add(message.author.id)
                    # Bots don't collect badges (or the UKPence that comes with them): an app's
                    # activity invite drew three replies and paid UK Place Activities 100 UKP.
                    if len(self.message_repliers[ref_id]) >= 3 and not referenced_msg.author.bot:
                        await award_badge_with_notify(self, referenced_msg.author.id, 'triple_reply')
                        # Clean up to prevent multi-award
                        del self.message_repliers[ref_id]
            except Exception:
                pass
        else:
            # Not a reply, so break the active chain in THIS channel only
            self.last_reply_user.pop(ch_id, None)
        
        # Cleanup old reply tracking dictionaries to prevent memory leaks
        if len(self.message_repliers) > 1000:
            # Simple LRU-ish cleanup: remove oldest 200 items
            keys_to_del = list(self.message_repliers.keys())[:200]
            for k in keys_to_del:
                del self.message_repliers[k]
                
        if len(self.reply_chains) > 1000:
            keys_to_del = list(self.reply_chains.keys())[:200]
            for k in keys_to_del:
                del self.reply_chains[k]

        await on_message(self, message)

    async def on_automod_action(self, payload: discord.AutoModAction):
        """
        Handles automod actions, specifically for Americanism correction.
        """
        guild = self.get_guild(payload.guild_id)
        if not guild:
            return

        # A blocked message never reaches on_message, so join-watch reads it here.
        try:
            from commands.moderation.join_watch import join_watch_enabled, maybe_watch_automod
            if join_watch_enabled():
                asyncio.create_task(maybe_watch_automod(self, payload))
        except Exception:
            logger.debug("join-watch automod hook failed", exc_info=True)

        # Specifically target the Americanism Block rule by ID
        if payload.rule_id == 1465347564978311242:
            # Only respond to the block_message action to avoid duplicates if 
            # there are multiple actions (e.g. block and alert)
            if payload.action.type != discord.AutoModRuleActionType.block_message:
                return

            channel = guild.get_channel(payload.channel_id)
            if not isinstance(channel, discord.TextChannel):
                return
            
            member = guild.get_member(payload.user_id)
            if not member:
                try:
                    member = await guild.fetch_member(payload.user_id)
                except discord.HTTPException:
                    return

            if not payload.content:
                return

            # Check if the user is timed out to prevent bypass
            if member.is_timed_out():
                return

            corrected_content = correct_americanisms(payload.content)
            
            # If nothing changed, don't send anything (shouldn't happen if rule triggered correctly)
            if corrected_content == payload.content:
                return

            from lib.bot.event_handlers import award_badge_with_notify
            await award_badge_with_notify(self, member.id, 'americanism_victim')

            # Security: Prevent server invites from being sent via webhook
            invite_patterns = [r"discord\.gg/\S+", r"discord\.com/invite/\S+"]
            import re
            if any(re.search(pattern, corrected_content.lower()) for pattern in invite_patterns):
                logger.info(f"Blocked invite link in corrected Americanism from {member.display_name}")
                return

            webhook_msg = await send_as_webhook(channel, member, corrected_content)
            if webhook_msg:
                # Add a reaction so the user can delete it
                await webhook_msg.add_reaction("❌")
                
                # Store the deletion mapping
                deletions = load_webhook_deletions()
                deletions[str(webhook_msg.id)] = {
                    "user_id": payload.user_id,
                    "channel_id": payload.channel_id,
                    "timestamp": discord.utils.utcnow().timestamp()
                }
                save_webhook_deletions(deletions)

            logger.info(f"[PID {os.getpid()}] Corrected Americanism for {member.display_name} in {channel.name}")

    async def on_interaction(self, interaction):
        chronicle.record_interaction(interaction)
        await on_interaction(interaction)

    async def on_member_update(self, before, after):
        chronicle.record_member_update(before, after)
        from lib.bot.event_handlers import on_member_update
        await on_member_update(before, after)

    async def on_member_join(self, member):
        chronicle.record_member_event(member.id, "join", member.guild.id if member.guild else None,
                                      {"created_at": member.created_at.isoformat()})
        initialize_summary_data()
        update_summary_data("members_joined")
        await on_member_join(member)

    async def on_member_remove(self, member):
        chronicle.record_member_event(member.id, "leave", member.guild.id if member.guild else None)
        initialize_summary_data()
        update_summary_data("members_left")
        await on_member_remove(member)

    async def on_member_ban(self, guild, user):
        chronicle.record_member_event(user.id, "ban", guild.id if guild else None)
        initialize_summary_data()
        update_summary_data("members_banned")
        await on_member_ban(guild, user)

    async def on_message_delete(self, message):
        chronicle.record_delete([message.id])
        if message.author.bot:
            # Bots get their own path: only logged when somebody else did it, and kept out
            # of the deleted_messages count, which is there to measure human chat.
            await on_bot_message_delete(self, message)
            return
        initialize_summary_data()
        update_summary_data("deleted_messages")
        await on_message_delete(self, message)

    async def on_raw_bulk_message_delete(self, payload):
        chronicle.record_delete(payload.message_ids)
        # Bulk deletes (ban purges, mod/bot sweeps) never reach on_message_delete and the
        # cache rarely still holds them - recover content from the message archive instead.
        try:
            initialize_summary_data()
            for _ in payload.message_ids:
                update_summary_data("deleted_messages")
        except Exception:
            pass
        try:
            from lib.features.voice_notes import handle_notes_deleted
            await handle_notes_deleted(self, payload.message_ids)
        except Exception:
            logger.debug("voice note reply cleanup failed", exc_info=True)
        try:
            from lib.features.message_archive import handle_raw_bulk_delete
            await handle_raw_bulk_delete(self, payload)
        except Exception:
            logger.error("bulk delete logging failed", exc_info=True)
        # The news forum gets its own full log in the bot delete-log thread.
        from lib.features.news_delete_log import handle_raw_bulk_delete as news_bulk_delete
        asyncio.create_task(news_bulk_delete(self, payload))

    async def on_raw_message_delete(self, payload):
        if payload.cached_message is None:   # the cached path already marked it deleted
            chronicle.record_delete([payload.message_id])
        try:
            from lib.features.voice_notes import handle_notes_deleted
            await handle_notes_deleted(self, [payload.message_id])
        except Exception:
            logger.debug("voice note reply cleanup failed", exc_info=True)
        # Uncached single deletes (the cached path is handled by on_message_delete).
        try:
            from lib.features.message_archive import handle_raw_single_delete
            await handle_raw_single_delete(self, payload)
        except Exception:
            logger.debug("raw single delete logging failed", exc_info=True)
        # Cached or not, a delete in the news forum is logged in full (the audit lookup waits, so off the handler).
        from lib.features.news_delete_log import handle_raw_message_delete as news_message_delete
        asyncio.create_task(news_message_delete(self, payload))

    async def on_raw_thread_delete(self, payload):
        # A whole news post deleted: logged with its opening message and replies.
        from lib.features.news_delete_log import handle_raw_thread_delete
        asyncio.create_task(handle_raw_thread_delete(self, payload))

    async def on_message_edit(self, before, after):
        chronicle.record_edit(before, after)
        from lib.core.whitespace_moderation import check_whitespace_spam
        if await check_whitespace_spam(self, after):
            return
        # A new joiner fixing a typo can turn a borderline EE ask into a clear one, so edits get the same check.
        if before.content != after.content:
            from lib.features.ee_codes import handle_ee_code_ask
            asyncio.create_task(handle_ee_code_ask(after))
        await on_message_edit(self, before, after)

    async def on_raw_message_edit(self, payload):
        if payload.cached_message is None:   # the cached path already logged this edit
            chronicle.record_raw_edit(payload)
        # BallsDex posts each catch reply as a blank "thinking" message and edits the catch
        # text in a moment later, so on_message only ever sees it empty: the catch is here.
        if getattr(payload.message.author, "id", None) == USERS.COUNTRYBALL_BOT:
            from lib.features.ball_spay import on_catch
            asyncio.create_task(on_catch(self, payload.message))
        # Grow-a-Tree usually EDITS the tree message in place when someone waters (instead of
        # posting a new one), and that old message is often out of the cache - so use the RAW
        # edit event (fires regardless of cache). The edit carries the whole message, so the
        # payout doesn't wait on a fetch unless the card is missing. Dedup is on the
        # "come back" timestamp inside the handler, so this can't double-pay vs on_message.
        try:
            if payload.channel_id != TREE_CHANNEL_ID:
                return
            author = ((payload.data or {}).get("author") or {}).get("id")
            if str(author) != str(GROW_A_TREE_BOT_ID):
                return
            msg = getattr(payload, "message", None)
            if msg is None or not (msg.embeds or msg.components):
                channel = self.get_channel(TREE_CHANNEL_ID) or await self.fetch_channel(TREE_CHANNEL_ID)
                msg = await channel.fetch_message(payload.message_id)
            from lib.features.ukp_rewards import handle_tree_watering
            asyncio.create_task(handle_tree_watering(self, msg))
        except Exception:
            logger.debug("tree raw-edit handler failed", exc_info=True)

    async def on_reaction_add(self, reaction, user):
        if user.bot:
            return
        initialize_summary_data()
        update_summary_data("reactions_added")
        update_summary_data("reacting_members", user_id=user.id)
        await on_reaction_add(reaction, user)

    async def on_raw_reaction_add(self, payload):
        chronicle.record_raw_reaction(payload, "add")
        if payload.member and payload.member.bot:
            return
        await on_raw_reaction_add(self, payload)

    async def on_raw_reaction_remove(self, payload):
        # No feature listens to this one; it exists so the chronicle sees removals on
        # uncached messages, which the cached on_reaction_remove never gets.
        chronicle.record_raw_reaction(payload, "remove")

    async def on_reaction_remove(self, reaction, user):
        if user.bot:
            return
        initialize_summary_data()
        update_summary_data("reactions_removed")
        update_summary_data("reacting_members", user_id=user.id, remove=True)
        await on_reaction_remove(reaction, user)

    async def on_audit_log_entry_create(self, entry):
        # Nothing else listens to this: it exists so the chronicle keeps the server's
        # administrative history, which Discord itself throws away after 45 days.
        chronicle.record_audit_entry(entry)

    async def on_raw_poll_vote_add(self, payload):
        chronicle.record_poll_vote(payload, "add")

    async def on_raw_poll_vote_remove(self, payload):
        chronicle.record_poll_vote(payload, "remove")

    async def on_disconnect(self):
        # First drop only: discord.py retries in a loop, and the gap starts at the
        # first one, not the last.
        if getattr(self, "_chronicle_disconnected_at", None) is None:
            self._chronicle_disconnected_at = int(time.time())

    async def on_resumed(self):
        # A RESUME replays everything missed, so there is no gap to fill.
        self._chronicle_disconnected_at = None

    async def on_voice_state_update(self, member, before, after):
        chronicle.record_voice(member, before, after)
        await on_voice_state_update(member, before, after)

    async def on_stage_instance_create(self, stage_instance):
        await on_stage_instance_create(stage_instance)

    async def on_stage_instance_delete(self, stage_instance):
        await on_stage_instance_delete(stage_instance)

    async def on_raw_thread_update(self, payload):
        from lib.features.persona_control import on_controller_thread_update
        await on_controller_thread_update(self, payload)

    async def on_thread_create(self, thread):
        from lib.features.news_link_posts import replace_link_post
        from lib.features.newsfeed import tag_member_post
        repost, author_id = await replace_link_post(self, thread)
        await tag_member_post(self, repost or thread, author_id=author_id)

    async def on_guild_channel_create(self, channel):
        await add_extra_ticket_roles(channel)

    async def clear_image_cache(self):
        self.image_cache.clear()
        logger.info("Image cache cleared.")


client = AClient()
tree = discord.app_commands.CommandTree(client)

define_commands(tree, client)

async def graceful_shutdown(client, sig_name):
    """Drain cleanly on SIGTERM/SIGINT (systemctl restart, ./update_bot.sh, Ctrl-C).

    In-flight games already survive restarts via persistent_views.json (predictions,
    accepted wagers, in-play blackjack hands all reattach on boot), so this sequence
    is about a *tidy* exit: stop scheduled work, close our HTTP session, flush the
    SQLite WAL into the .db file, then log the bot out of the gateway so it shows
    offline immediately instead of timing out.
    """
    if client._shutting_down:
        return
    client._shutting_down = True
    logger.info(f"Received {sig_name}; starting graceful shutdown.")

    # 1. Maintenance mode: refuse new coin-deducting commands during the drain.
    client.maintenance_mode = True

    # 2. In-memory games (poker sessions, roulette rounds) do NOT reattach on boot, so a
    #    restart would silently destroy them. Resolve them cleanly up front: spin any open
    #    roulette betting round now so its already-debited bets pay out instead of vanishing.
    try:
        from commands.economy.roulette import drain_for_shutdown as _drain_roulette
        await _drain_roulette()
    except Exception as e:
        logger.error(f"Roulette shutdown drain failed: {e}", exc_info=True)

    # Wait (up to 2 min) for active games to wind down before we tear down. We only count
    # things a restart would actually harm:
    #   - in-memory poker/roulette tables (lost entirely on restart unless drained)
    #   - single-player casino clicks/deals mid-render (the action/deal in-flight counter)
    # We deliberately do NOT count at-rest persistent-view hands (blackjack/HL/video poker/
    # red dog/TCP sitting in persistent_views.json): they reattach cleanly on boot, so
    # waiting for them is pointless - and an abandoned hand (dealt, walked away) would
    # otherwise pin the drain at the full max-wait cap on every single restart. The brief
    # dangerous windows for those games (a click mid-redraw, a deal mid-send) are already
    # covered by the in-flight counter below. Connect 4 / Battleship ARE counted, though:
    # they void + refund on restart (not a clean reattach), so an in-progress PvP match
    # should be given the chance to finish before we stop.
    def _count_active_games():
        n = 0
        try:  # poker tables mid-hand or between hands (a live session still winding down)
            from commands.economy.poker import _TABLES as _pt
            n += sum(1 for t in _pt.values()
                     if getattr(t, "status", None) in ("playing", "between")
                     and not getattr(t, "closed", False))
        except Exception:
            pass
        try:  # roulette tables with a live round (betting or spinning)
            from commands.economy.roulette import _TABLES as _rt
            n += sum(1 for t in _rt.values() if getattr(t, "status", None) in ("betting", "spinning"))
        except Exception:
            pass
        try:  # Bank Jobs under way: their clocks pause over a restart, but a crew mid-vault would rather finish
            from lib.activities import heist as _heist
            n += _heist.active()
        except Exception:
            pass
        try:  # single-player casino clicks mid-redraw — wait so the result lands
            from lib.economy.casino_drain import in_flight_actions
            n += in_flight_actions()
        except Exception:
            pass
        try:  # live PvP matches (Connect 4 / Battleship): two humans, and they void + refund on
              # a restart, so wait for the WHOLE match to finish rather than interrupt it. vs-AI
              # Connect 4 is single-player (it just refunds on restart), so it's NOT counted -
              # an abandoned AI game can't hold the deploy for its 10-min human clock.
            from lib.core.file_operations import load_persistent_views
            _views = load_persistent_views() or {}
            n += sum(1 for v in _views.values()
                     if isinstance(v, dict) and (
                         v.get("type") == "battleship"
                         or (v.get("type") == "connect4" and not v.get("ai"))
                         or v.get("type") == "rps"))
        except Exception:
            pass
        return n

    try:
        wait_seconds, max_wait = 0, 600  # up to 10 minutes - long enough for a whole PvP match
        while wait_seconds < max_wait:
            active = _count_active_games()
            if active == 0:
                logger.info("All active games finished; proceeding with shutdown.")
                break
            logger.info(f"Waiting for {active} active game(s) to finish... ({wait_seconds}/{max_wait}s)")
            await asyncio.sleep(2)
            wait_seconds += 2
        else:
            logger.warning(f"Reached max wait ({max_wait}s) for active games; proceeding with shutdown.")
    except Exception as e:
        logger.error(f"Error waiting for active games: {e}")

    # 3. Final sweep: cash out any poker table still open (a lobby holding a lone winner's
    #    stack, or a session that ran past the wait cap) so a restart never strands chips.
    try:
        from commands.economy.poker import drain_for_shutdown as _drain_poker
        await _drain_poker(max_wait=0)
    except Exception as e:
        logger.error(f"Poker shutdown drain failed: {e}", exc_info=True)

    # Roulette again too: a round opened or extended during the wait above (e.g. via a
    # button path that slipped past maintenance) would otherwise die holding live bets -
    # exactly the failure the step-2 sweep exists to prevent.
    try:
        from commands.economy.roulette import drain_for_shutdown as _drain_roulette_final
        await _drain_roulette_final()
    except Exception as e:
        logger.error(f"Roulette final shutdown drain failed: {e}", exc_info=True)

    # 2. Stop scheduled jobs so nothing new writes to the DB while we checkpoint.
    #    wait=False: never block the event loop waiting on a job that needs it.
    try:
        if getattr(client, "scheduler", None) and client.scheduler.running:
            client.scheduler.shutdown(wait=False)
            logger.info("APScheduler stopped.")
    except Exception as e:
        logger.error(f"Scheduler shutdown error: {e}")

    # 3. Close our aiohttp session (avoids 'Unclosed client session' warnings).
    try:
        try:
            from lib.activities.server import stop as stop_activities
            await stop_activities()
        except Exception:
            logger.exception("could not stop the ukplace activities API")
        if client.session and not client.session.closed:
            await client.session.close()
            logger.info("aiohttp session closed.")
    except Exception as e:
        logger.error(f"Session close error: {e}")

    # 4. Flush the WAL into database.db so the file is self-contained for backups.
    try:
        from database import DatabaseManager
        DatabaseManager.shutdown_checkpoint()
    except Exception as e:
        logger.error(f"WAL checkpoint error: {e}")

    # 4b. Drain the chronicle's write queue before the process dies, so the last
    #     second or so of history isn't lost on every restart. Stamping last-alive
    #     first means the next boot's catch-up labels the gap from this exact moment.
    try:
        from lib.chronicle.catchup import mark_alive
        mark_alive()
        if not chronicle.flush(timeout=15):
            logger.warning("Chronicle queue did not drain in time: %s", chronicle.stats())
        chronicle.ChronicleDB.checkpoint()
        chronicle.ChronicleDB.close()
    except Exception as e:
        logger.error(f"Chronicle flush error: {e}")

    # 5. Log out of the Discord gateway (returns from client.start()).
    try:
        await client.close()
        logger.info("Discord gateway closed cleanly.")
    except Exception as e:
        logger.error(f"Gateway close error: {e}")


async def main():
    async with client:
        # Intercept systemd's SIGTERM and a terminal's SIGINT so we drain via
        # graceful_shutdown instead of being killed mid-write. add_signal_handler
        # is the asyncio-safe path (works on Linux/macOS; absent on Windows).
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(
                    sig,
                    lambda s=sig: asyncio.create_task(graceful_shutdown(client, s.name)),
                )
            except (NotImplementedError, RuntimeError):
                pass  # platform without add_signal_handler support

        try:
            await restore_database_if_missing()
        except DatabaseRecoveryError:
            logger.critical(
                "database.db recovery failed; stopping before schema initialisation "
                "or Discord startup."
            )
            raise
        try:
            json_restored = await restore_json_if_missing()
        except JSONRecoveryError:
            logger.critical(
                "JSON state recovery failed; stopping before schema initialisation "
                "or Discord startup."
            )
            raise
        if json_restored:
            # AClient is constructed at module import time, before asynchronous
            # recovery can run. Refresh prediction state now so setup_hook builds
            # persistent views from the restored files rather than the pre-restore
            # empty snapshot.
            client.reload_recovered_json_state()
        init_db()
        await client.start(os.getenv("DISCORD_TOKEN"))
