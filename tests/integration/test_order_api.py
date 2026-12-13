"""Integration tests for FastAPI order endpoints."""

from fastapi.testclient import TestClient


class TestOrderApi:
    def test_requires_simulated_trader_header(self, client: TestClient) -> None:
        resp = client.post(
            "/api/v1/orders",
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 5,
                "limit_price_ticks": 10000,
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "HTTPException"

        list_resp = client.get("/api/v1/orders")
        assert list_resp.status_code == 401

    def test_submit_resting_and_crossing_orders_plan_example(self, client: TestClient) -> None:
        sell_resp = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "trader-1"},
            json={
                "symbol": "ABC",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 10,
                "limit_price_ticks": 10100,
                "time_in_force": "GTC",
            },
        )
        assert sell_resp.status_code == 201
        sell_data = sell_resp.json()
        assert sell_data["trades"] == []
        assert sell_data["order"]["status"] == "OPEN"
        assert sell_data["order"]["remaining_quantity"] == 10
        assert sell_data["order"]["limit_price"] == "101.00"
        sell_order_id = sell_data["order"]["order_id"]

        buy_resp = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "trader-2"},
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 4,
                "limit_price_ticks": 10200,
                "time_in_force": "GTC",
            },
        )
        assert buy_resp.status_code == 201
        buy_data = buy_resp.json()
        assert buy_data["order"]["status"] == "FILLED"
        assert buy_data["order"]["remaining_quantity"] == 0
        assert buy_data["order"]["executed_quantity"] == 4
        assert len(buy_data["trades"]) == 1
        trade = buy_data["trades"][0]
        assert trade["price_ticks"] == 10100
        assert trade["price"] == "101.00"
        assert trade["quantity"] == 4
        assert trade["sell_order_id"] == sell_order_id
        assert trade["buy_order_id"] == buy_data["order"]["order_id"]

        # Query resting sell order status
        sell_status = client.get(
            f"/api/v1/orders/{sell_order_id}",
            headers={"X-Trader-ID": "trader-1"},
        )
        assert sell_status.status_code == 200
        assert sell_status.json()["status"] == "PARTIALLY_FILLED"
        assert sell_status.json()["remaining_quantity"] == 6
        assert sell_status.json()["executed_quantity"] == 4

    def test_validation_rejects_invalid_inputs(self, client: TestClient) -> None:
        headers = {"X-Trader-ID": "trader-1"}

        invalid_payloads = [
            # Unknown symbol
            {
                "symbol": "UNKNOWN",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 5,
                "limit_price_ticks": 10000,
            },
            # Invalid side
            {
                "symbol": "ABC",
                "side": "HOLD",
                "order_type": "LIMIT",
                "quantity": 5,
                "limit_price_ticks": 10000,
            },
            # Invalid order_type
            {
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "STOP",
                "quantity": 5,
                "limit_price_ticks": 10000,
            },
            # Float price rejected (StrictInt)
            {
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 5,
                "limit_price_ticks": 100.5,
            },
            # Misaligned tick size for XYZ (tick_size=5)
            {
                "symbol": "XYZ",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 5,
                "limit_price_ticks": 10002,
            },
            # Non-positive quantity
            {
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 0,
                "limit_price_ticks": 10000,
            },
            # LIMIT missing limit_price_ticks
            {
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 5,
            },
            # MARKET with limit_price_ticks
            {
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "MARKET",
                "quantity": 5,
                "limit_price_ticks": 10000,
            },
        ]

        for payload in invalid_payloads:
            resp = client.post("/api/v1/orders", headers=headers, json=payload)
            assert resp.status_code == 422, f"Expected 422 for {payload}, got {resp.status_code}"

    def test_cancel_ownership_and_lifecycle_rules(self, client: TestClient) -> None:
        place = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "owner-1"},
            json={
                "symbol": "ABC",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 10,
                "limit_price_ticks": 10500,
            },
        )
        order_id = place.json()["order"]["order_id"]

        # Partial fill of 3
        client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "buyer-1"},
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "MARKET",
                "quantity": 3,
            },
        )

        # Another trader cannot cancel
        forbidden = client.delete(
            f"/api/v1/orders/{order_id}",
            headers={"X-Trader-ID": "intruder"},
        )
        assert forbidden.status_code == 403

        # Owner can cancel remaining 7
        cancelled = client.delete(
            f"/api/v1/orders/{order_id}",
            headers={"X-Trader-ID": "owner-1"},
        )
        assert cancelled.status_code == 200
        cancel_data = cancelled.json()
        assert cancel_data["cancelled"] is True
        assert cancel_data["cancelled_quantity"] == 7
        assert cancel_data["order"]["status"] == "CANCELLED"
        assert cancel_data["order"]["remaining_quantity"] == 0
        assert cancel_data["order"]["executed_quantity"] == 3

        # Cannot cancel again
        second = client.delete(
            f"/api/v1/orders/{order_id}",
            headers={"X-Trader-ID": "owner-1"},
        )
        assert second.status_code == 409

        # Unknown order lookup & cancellation return 404
        assert (
            client.get("/api/v1/orders/nonexistent", headers={"X-Trader-ID": "owner-1"}).status_code
            == 404
        )
        assert (
            client.delete(
                "/api/v1/orders/nonexistent",
                headers={"X-Trader-ID": "owner-1"},
            ).status_code
            == 404
        )

    def test_list_orders_filtered_by_trader_and_pagination(self, client: TestClient) -> None:
        for price in (10000, 10010, 10020):
            client.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": "trader-a"},
                json={
                    "symbol": "ABC",
                    "side": "BUY",
                    "order_type": "LIMIT",
                    "quantity": 2,
                    "limit_price_ticks": price,
                },
            )
        client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "trader-b"},
            json={
                "symbol": "XYZ",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 5,
                "limit_price_ticks": 10505,
            },
        )

        page1 = client.get(
            "/api/v1/orders?limit=2&offset=0",
            headers={"X-Trader-ID": "trader-a"},
        )
        assert page1.status_code == 200
        assert page1.json()["count"] == 2
        assert all(item["trader_id"] == "trader-a" for item in page1.json()["items"])

        page2 = client.get(
            "/api/v1/orders?limit=2&offset=2",
            headers={"X-Trader-ID": "trader-a"},
        )
        assert page2.status_code == 200
        assert page2.json()["count"] == 1

    def test_idempotency_key_replays_response_and_rejects_mismatch(
        self,
        client: TestClient,
    ) -> None:
        client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "seller-1"},
            json={
                "symbol": "ABC",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 10,
                "limit_price_ticks": 10100,
            },
        )

        payload = {
            "symbol": "ABC",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 4,
            "limit_price_ticks": 10100,
        }
        first = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "buyer-1", "Idempotency-Key": "req-123"},
            json=payload,
        )
        assert first.status_code == 201

        retry = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "buyer-1", "Idempotency-Key": "req-123"},
            json=payload,
        )
        assert retry.status_code == 201
        assert retry.json()["order"]["order_id"] == first.json()["order"]["order_id"]
        assert retry.json()["trades"] == first.json()["trades"]

        # Book must still have 6 remaining, not 2
        book = client.get("/api/v1/orderbook/ABC").json()
        assert book["asks"][0]["total_quantity"] == 6

        # Reusing key with different payload returns 409
        conflict = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "buyer-1", "Idempotency-Key": "req-123"},
            json={**payload, "quantity": 5},
        )
        assert conflict.status_code == 409

    def test_header_length_bounds_and_multi_symbol_ticks(self, client: TestClient) -> None:
        too_long_trader = "t" * 65
        resp_trader = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": too_long_trader},
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 1,
                "limit_price_ticks": 10000,
            },
        )
        assert resp_trader.status_code == 422

        too_long_idem = "k" * 129
        resp_idem = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "trader-1", "Idempotency-Key": too_long_idem},
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 1,
                "limit_price_ticks": 10000,
            },
        )
        assert resp_idem.status_code == 422

        xyz_ok = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "trader-1"},
            json={
                "symbol": "XYZ",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 3,
                "limit_price_ticks": 10505,
            },
        )
        assert xyz_ok.status_code == 201
        assert xyz_ok.json()["order"]["limit_price"] == "105.05"

        def_ok = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "trader-1"},
            json={
                "symbol": "DEF",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 2,
                "limit_price_ticks": 105000,
            },
        )
        assert def_ok.status_code == 201
        assert def_ok.json()["order"]["limit_price"] == "105.000"
