"""Integration tests for order book, trades, quote, health, and OpenAPI endpoints."""

from fastapi.testclient import TestClient


class TestMarketDataApi:
    def test_health_and_openapi(self, client: TestClient) -> None:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ok",
            "database": "ok",
            "simulation_only": True,
        }

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        paths = openapi.json()["paths"]
        assert "/api/v1/orders" in paths
        assert "/api/v1/orders/{order_id}" in paths
        assert "/api/v1/orderbook/{symbol}" in paths
        assert "/api/v1/trades/{symbol}" in paths
        assert "/api/v1/market/quote/{symbol}" in paths
        assert "/api/v1/market/symbols" in paths

        ui_resp = client.get("/")
        assert ui_resp.status_code == 200
        assert "PyExchange" in ui_resp.text
        assert client.get("/static/styles.css").status_code == 200
        assert client.get("/static/app.js").status_code == 200

        symbols_resp = client.get("/api/v1/market/symbols")
        assert symbols_resp.status_code == 200
        assert [s["symbol"] for s in symbols_resp.json()] == ["ABC", "DEF", "XYZ"]

    def test_order_book_depth_aggregation_and_quote(self, client: TestClient) -> None:
        # Empty quote initially
        empty_quote = client.get("/api/v1/market/quote/ABC")
        assert empty_quote.status_code == 200
        assert empty_quote.json()["best_bid_ticks"] is None
        assert empty_quote.json()["best_ask_ticks"] is None
        assert empty_quote.json()["spread_ticks"] is None

        # Populate bids and asks
        for trader, side, qty, price in [
            ("b1", "BUY", 5, 10000),
            ("b2", "BUY", 7, 10000),
            ("b3", "BUY", 4, 10050),
            ("s1", "SELL", 6, 10100),
            ("s2", "SELL", 8, 10200),
        ]:
            client.post(
                "/api/v1/orders",
                headers={"X-Trader-ID": trader},
                json={
                    "symbol": "ABC",
                    "side": side,
                    "order_type": "LIMIT",
                    "quantity": qty,
                    "limit_price_ticks": price,
                },
            )

        book_resp = client.get("/api/v1/orderbook/ABC")
        assert book_resp.status_code == 200
        book = book_resp.json()
        assert [
            (lvl["price_ticks"], lvl["total_quantity"], lvl["order_count"]) for lvl in book["bids"]
        ] == [
            (10050, 4, 1),
            (10000, 12, 2),
        ]
        assert [
            (lvl["price_ticks"], lvl["total_quantity"], lvl["order_count"]) for lvl in book["asks"]
        ] == [
            (10100, 6, 1),
            (10200, 8, 1),
        ]

        depth1 = client.get("/api/v1/orderbook/ABC?depth=1").json()
        assert len(depth1["bids"]) == 1
        assert len(depth1["asks"]) == 1

        quote = client.get("/api/v1/market/quote/ABC").json()
        assert quote["best_bid_ticks"] == 10050
        assert quote["best_bid"] == "100.50"
        assert quote["best_ask_ticks"] == 10100
        assert quote["best_ask"] == "101.00"
        assert quote["spread_ticks"] == 50
        assert quote["spread"] == "0.50"

        assert client.get("/api/v1/orderbook/UNKNOWN").status_code == 422

    def test_trade_history_pagination_and_ordering(self, client: TestClient) -> None:
        client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "s1"},
            json={
                "symbol": "ABC",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 3,
                "limit_price_ticks": 10100,
            },
        )
        client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "s2"},
            json={
                "symbol": "ABC",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 4,
                "limit_price_ticks": 10200,
            },
        )
        client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "b1"},
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 7,
                "limit_price_ticks": 10200,
            },
        )

        trades_resp = client.get("/api/v1/trades/ABC?limit=10")
        assert trades_resp.status_code == 200
        data = trades_resp.json()
        assert data["count"] == 2
        assert [item["price_ticks"] for item in data["items"]] == [10200, 10100]

        page = client.get("/api/v1/trades/ABC?limit=1&offset=1").json()
        assert page["count"] == 1
        assert page["items"][0]["price_ticks"] == 10100
