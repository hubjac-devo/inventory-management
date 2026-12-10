"""
Tests for the restocking endpoints (recommendations and submitted orders).
"""
import pytest
import main


@pytest.fixture(autouse=True)
def clear_orders():
    """Submitted orders are in-memory module state; reset around each test."""
    main.restock_orders.clear()
    yield
    main.restock_orders.clear()


class TestRecommendations:
    def test_zero_budget_recommends_nothing(self, client):
        data = client.get("/api/restocking/recommendations?budget=0").json()
        assert data["items"] == []
        assert data["total_cost"] == 0

    def test_negative_budget_rejected(self, client):
        assert client.get("/api/restocking/recommendations?budget=-1").status_code == 400

    def test_total_never_exceeds_budget(self, client):
        for budget in (500, 5000, 25000, 100000):
            data = client.get(f"/api/restocking/recommendations?budget={budget}").json()
            assert data["total_cost"] <= budget
            assert data["remaining_budget"] == pytest.approx(budget - data["total_cost"], abs=0.01)

    def test_ranked_by_shortfall_and_quantity_capped(self, client):
        data = client.get("/api/restocking/recommendations?budget=100000").json()
        shortfalls = [i["shortfall"] for i in data["items"]]
        assert shortfalls == sorted(shortfalls, reverse=True)
        assert all(0 < i["quantity"] <= i["shortfall"] for i in data["items"])

    def test_no_shortfall_items_excluded(self, client):
        # MTR-304 (demand decreasing) and PSU-501 (well stocked) have no shortfall
        skus = {i["sku"] for i in client.get("/api/restocking/recommendations?budget=100000").json()["items"]}
        assert "MTR-304" not in skus
        assert "PSU-501" not in skus


class TestOrders:
    def _first_line(self, client, budget=20000):
        rec = client.get(f"/api/restocking/recommendations?budget={budget}").json()
        return [{"sku": i["sku"], "quantity": i["quantity"]} for i in rec["items"]]

    def test_place_order_and_list(self, client):
        items = self._first_line(client)
        response = client.post("/api/restocking/orders", json={"budget": 20000, "items": items})
        assert response.status_code == 201
        order = response.json()
        assert order["status"] == "Submitted"
        assert order["lead_time_days"] == max(l["lead_time_days"] for l in order["items"])

        listed = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in listed] == [order["id"]]

    def test_over_budget_rejected(self, client):
        items = self._first_line(client)
        assert client.post("/api/restocking/orders", json={"budget": 1, "items": items}).status_code == 400

    def test_unknown_sku_and_empty_rejected(self, client):
        assert client.post("/api/restocking/orders", json={"budget": 100, "items": []}).status_code == 400
        bad = {"budget": 1e9, "items": [{"sku": "NOPE", "quantity": 1}]}
        assert client.post("/api/restocking/orders", json=bad).status_code == 400
