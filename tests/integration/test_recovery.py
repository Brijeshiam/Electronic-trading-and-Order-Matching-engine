"""Integration tests for application restart and order-book recovery."""

from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import AppSettings


class TestStartupRecovery:
    def test_restart_rebuilds_active_book_fifo_and_preserves_trades(
        self,
        migrated_db_url: str,
    ) -> None:
        settings = AppSettings(DATABASE_URL=migrated_db_url)

        with TestClient(create_app(settings)) as client1:
            # 1. Place two sell orders at 10100 (FIFO: s1 before s2), plus one at 10200
            s1 = client1.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "seller-1"},
                json={
                    "symbol": "ABC",
                    "side": "SELL",
                    "order_type": "LIMIT",
                    "quantity": 10,
                    "limit_price_ticks": 10100,
                },
            ).json()["order"]

            s2 = client1.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "seller-2"},
                json={
                    "symbol": "ABC",
                    "side": "SELL",
                    "order_type": "LIMIT",
                    "quantity": 5,
                    "limit_price_ticks": 10100,
                },
            ).json()["order"]

            s3_to_cancel = client1.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "seller-3"},
                json={
                    "symbol": "ABC",
                    "side": "SELL",
                    "order_type": "LIMIT",
                    "quantity": 8,
                    "limit_price_ticks": 10200,
                },
            ).json()["order"]

            # 2. Partially fill s1 by 4 (s1 has 6 remaining, PARTIALLY_FILLED)
            b1 = client1.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "buyer-1"},
                json={
                    "symbol": "ABC",
                    "side": "BUY",
                    "order_type": "LIMIT",
                    "quantity": 4,
                    "limit_price_ticks": 10100,
                },
            ).json()["order"]
            assert b1["status"] == "FILLED"

            # 3. Cancel s3 so it must NOT come back as active after restart
            cancel_res = client1.delete(
                f"/api/v1/orders/{s3_to_cancel['order_id']}",
                headers={"X-Trader-ID": "seller-3"},
            )
            assert cancel_res.status_code == 200

            # 4. Also submit a resting bid
            b2 = client1.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "buyer-2"},
                json={
                    "symbol": "ABC",
                    "side": "BUY",
                    "order_type": "LIMIT",
                    "quantity": 7,
                    "limit_price_ticks": 10000,
                },
            ).json()["order"]

        # Simulate process restart with a brand-new FastAPI + MatchingEngine instance
        with TestClient(create_app(settings)) as client2:
            # Verify active book matches pre-shutdown active orders only
            book = client2.get("/api/v1/orderbook/ABC").json()
            assert [
                (lvl["price_ticks"], lvl["total_quantity"], lvl["order_count"])
                for lvl in book["bids"]
            ] == [(10000, 7, 1)]
            assert [
                (lvl["price_ticks"], lvl["total_quantity"], lvl["order_count"])
                for lvl in book["asks"]
            ] == [(10100, 11, 2)]

            # Historical trades are served from database
            trades = client2.get("/api/v1/trades/ABC").json()
            assert trades["count"] == 1
            assert trades["items"][0]["sell_order_id"] == s1["order_id"]

            # Pre-restart FILLED and CANCELLED orders are still queryable and cannot be cancelled
            assert (
                client2.get(
                    f"/api/v1/orders/{b1['order_id']}",
                    headers={"X-Trader-ID": "buyer-1"},
                ).json()["status"]
                == "FILLED"
            )
            assert (
                client2.delete(
                    f"/api/v1/orders/{s3_to_cancel['order_id']}",
                    headers={"X-Trader-ID": "seller-3"},
                ).status_code
                == 409
            )

            # A new crossing buy must match s1 (remaining 6) BEFORE s2 (5) due to preserved FIFO!
            b3_resp = client2.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "buyer-3"},
                json={
                    "symbol": "ABC",
                    "side": "BUY",
                    "order_type": "LIMIT",
                    "quantity": 8,
                    "limit_price_ticks": 10100,
                },
            )
            assert b3_resp.status_code == 201
            b3_data = b3_resp.json()
            assert b3_data["order"]["sequence_number"] > b2["sequence_number"]
            assert [(t["sell_order_id"], t["quantity"]) for t in b3_data["trades"]] == [
                (s1["order_id"], 6),
                (s2["order_id"], 2),
            ]
            assert (
                client2.get(
                    f"/api/v1/orders/{s2['order_id']}",
                    headers={"X-Trader-ID": "seller-2"},
                ).json()["remaining_quantity"]
                == 3
            )
