"""Cancel on "buy another" (VIP Role Case, Lucky Dip) goes back to the shop."""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("OPENAI_TOKEN", "mock-token")

import database
from lib.economy import shop_ui


@pytest.fixture
def shop_db(tmp_path, monkeypatch):
    if database.DatabaseManager._connection is not None:
        database.DatabaseManager._connection.close()
    monkeypatch.setattr(database.DatabaseManager, "_connection", None)
    monkeypatch.setattr(database, "DB_FILE", str(tmp_path / "shop.db"))
    database.init_db()
    monkeypatch.setattr(shop_ui, "get_bb", lambda uid: 50_000)
    yield
    if database.DatabaseManager._connection is not None:
        database.DatabaseManager._connection.close()


def interaction(uid=7):
    return SimpleNamespace(
        user=SimpleNamespace(id=uid), guild=MagicMock(),
        response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()))


@pytest.mark.parametrize("spin_view", [shop_ui.VIPCaseSpinView, shop_ui.LuckyDipCaseSpinView])
def test_cancel_after_try_again_returns_to_the_shop(shop_db, spin_view):
    async def go():
        spin = SimpleNamespace(user=SimpleNamespace(id=7), price=100)
        again = interaction()
        await spin_view.try_again_callback(spin, again)
        confirm = again.response.send_message.await_args.kwargs["view"]
        assert isinstance(confirm, shop_ui.PurchaseConfirmationView)

        cancel = interaction()
        await confirm.return_to_shop.callback(cancel)
        shop = cancel.response.edit_message.await_args.kwargs["view"]
        assert isinstance(shop, shop_ui.ShopOverviewView)
        assert [type(c) for c in shop.children] == [shop_ui.ShopItemSelect]   # one dropdown, not two
        assert shop.guild is again.guild
    asyncio.run(go())
