from app.gbp import MockGbpClient
from app.gbp.mock import METRIC_DAYS, MOCK_LOCATIONS, MOCK_METRICS, MOCK_REVIEWS


def test_mock_gbp_client_has_required_fixture_sizes() -> None:
    client = MockGbpClient()
    locations = client.list_locations()
    reviews = client.list_reviews()
    metrics = client.list_daily_metrics(days=30)

    assert len(locations) == 3
    assert len(reviews) == 20
    assert len({location["google_name"] for location in locations}) == 3
    assert {location["level"] for location in locations} == {"brand", "region", "store"}
    assert len({metric["date"] for metric in metrics}) == METRIC_DAYS
    assert len(MOCK_LOCATIONS) == 3
    assert len(MOCK_REVIEWS) == 20
    assert len({metric["date"] for metric in MOCK_METRICS}) == 30


def test_mock_gbp_client_filters_reviews_and_metrics_by_location() -> None:
    client = MockGbpClient()
    store = "accounts/100/locations/store-pike"
    reviews = client.list_reviews(store)
    metrics = client.list_daily_metrics(store, days=30)

    assert reviews
    assert all(review["location_google_name"] == store for review in reviews)
    assert metrics
    assert all(metric["location_google_name"] == store for metric in metrics)
    assert len({metric["date"] for metric in metrics}) == 30
