import os
import pytest

import app as app_module
from sentiment_service import analyze_aspect_sentiments, summarize_product_aspects


@pytest.fixture()
def client():
    db_uri = app_module.app.config["SQLALCHEMY_DATABASE_URI"]
    assert "shop.db" not in db_uri or "pytest_shop.db" in db_uri, f"Refusing to run destructive test on {db_uri}"

    app_module.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    with app_module.app.app_context():
        app_module.db.drop_all()
        app_module.ensure_additive_schema()
        app_module.seed_data()
        with app_module.app.test_client() as test_client:
            yield test_client
        app_module.db.session.remove()


def _register_and_login(client, username="alice", email="alice@example.com", password="Password123!"):
    return client.post(
        "/register",
        data={"username": username, "email": email, "password": password},
        follow_redirects=True,
    )


def test_homepage_shelves_and_filters(client):
    res = client.get("/")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "Recommended For You" in html
    assert "Featured Products" in html
    assert "Deals &amp; Discounted Products" in html

    # Filter by category & discount
    res2 = client.get("/?category=Electronics&discount_only=1&sort=price-low")
    assert res2.status_code == 200
    html2 = res2.data.decode("utf-8")
    assert "Nova X Smartphone" in html2
    assert "Sonic Wireless Headphones" in html2


def test_product_detail_browsing_history_and_recommendations(client):
    with app_module.app.app_context():
        p1 = app_module.Product.query.filter_by(name="Nova X Smartphone").first()
        p2 = app_module.Product.query.filter_by(name="Sonic Wireless Headphones").first()
        assert p1 is not None and p2 is not None
        p1_id, p2_id = p1.id, p2.id

    res = client.get(f"/product/{p1_id}")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert "Frequently Bought Together" in html
    assert "Similar Products" in html
    assert "Automated Aspect Sentiment Summary" in html

    # Viewing p2 should surface p1 under Recently Viewed
    res2 = client.get(f"/product/{p2_id}")
    assert res2.status_code == 200
    assert "Recently Viewed" in res2.data.decode("utf-8")
    assert "Nova X Smartphone" in res2.data.decode("utf-8")


def test_review_uniqueness_verified_purchase_and_helpful_vote(client):
    with app_module.app.app_context():
        p = app_module.Product.query.first()
        pid = p.id
        initial_stock = p.stock

    # Buyer 1 registers, buys the product, and reviews it (should get Verified Purchase badge)
    _register_and_login(client, username="buyer1", email="buyer1@example.com")
    client.post(f"/cart/add/{pid}", data={"quantity": 1}, follow_redirects=True)
    checkout_res = client.post("/checkout", follow_redirects=True)
    assert checkout_res.status_code == 200

    with app_module.app.app_context():
        p_after = app_module.db.session.get(app_module.Product, pid)
        assert p_after.stock == initial_stock - 1

    r1 = client.post(
        f"/product/{pid}",
        data={"rating": 5, "body": "Great build quality and fast performance!"},
        follow_redirects=True,
    )
    assert r1.status_code == 200
    assert "Verified Purchase" in r1.data.decode("utf-8")

    # Submitting a second review updates instead of creating duplicate
    r1_edit = client.post(
        f"/product/{pid}",
        data={"rating": 4, "body": "Great quality overall, though delivery was slightly late."},
        follow_redirects=True,
    )
    assert r1_edit.status_code == 200
    with app_module.app.app_context():
        assert app_module.Review.query.filter_by(product_id=pid).count() == 1
        rev_id = app_module.Review.query.filter_by(product_id=pid).first().id

    # Buyer 2 registers, does NOT buy, votes Buyer 1's review helpful, and writes non-verified review
    client.get("/logout", follow_redirects=True)
    _register_and_login(client, username="viewer2", email="viewer2@example.com")

    vote_res = client.post(
        f"/review/{rev_id}/helpful",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert vote_res.status_code == 200
    assert vote_res.get_json()["helpful_count"] == 1
    assert vote_res.get_json()["voted"] is True

    r2 = client.post(
        f"/product/{pid}",
        data={"rating": 2, "body": "Battery drains quickly and feels overpriced."},
        follow_redirects=True,
    )
    assert r2.status_code == 200
    with app_module.app.app_context():
        assert app_module.Review.query.filter_by(product_id=pid).count() == 2

    # Filter reviews by sentiment & sort by helpful
    filt = client.get(f"/product/{pid}?sentiment=Negative&review_sort=helpful")
    assert filt.status_code == 200
    assert "Battery drains quickly" in filt.data.decode("utf-8")


def test_aspect_sentiment_summary_grounded():
    class DummyReview:
        def __init__(self, body, sentiment):
            self.body = body
            self.sentiment = sentiment
            self.aspects = ""

    asp = analyze_aspect_sentiments("Excellent build quality, but delivery was very late.")
    assert asp["quality"]["label"] == "Positive"
    assert asp["delivery"]["label"] == "Negative"

    summary = summarize_product_aspects([
        DummyReview("Great quality and durable material.", "Positive"),
        DummyReview("Awesome quality for everyday use.", "Positive"),
        DummyReview("Delivery was late and packaging damaged.", "Negative"),
        DummyReview("Terrible delivery delay.", "Negative"),
    ])
    texts = " ".join(i["text"] for i in summary["insights"])
    assert "product quality" in texts.lower()
    assert "delivery" in texts.lower()


def test_product_comparison_and_bundle_cart(client):
    with app_module.app.app_context():
        prods = app_module.Product.query.limit(2).all()
        p1, p2 = prods[0], prods[1]
        p1_id, p2_id = p1.id, p2.id
        p1_name, p2_name = p1.name, p2.name

    client.post(f"/compare/toggle/{p1_id}", follow_redirects=True)
    client.post(f"/compare/toggle/{p2_id}", follow_redirects=True)
    res = client.get("/compare")
    assert res.status_code == 200
    html = res.data.decode("utf-8")
    assert p1_name in html
    assert p2_name in html
    assert "Positive Sentiment" in html
    assert "Product Specifications" in html

    client.post("/compare/clear", follow_redirects=True)
    res2 = client.get("/compare")
    assert "No products selected for comparison" in res2.data.decode("utf-8")

    # Add bundle to cart
    bundle_res = client.post(
        "/cart/add-bundle",
        data={"product_ids": [str(p1_id), str(p2_id)]},
        follow_redirects=True,
    )
    assert bundle_res.status_code == 200
    b_html = bundle_res.data.decode("utf-8")
    assert p1_name in b_html and p2_name in b_html


def test_admin_permissions_product_update_and_real_revenue_analytics(client):
    _register_and_login(client, username="normaluser", email="normal@example.com")
    assert client.get("/admin").status_code == 403

    with app_module.app.app_context():
        p = app_module.Product.query.first()
        pid, price = p.id, p.price
    client.post(f"/cart/add/{pid}", data={"quantity": 1}, follow_redirects=True)
    client.post("/checkout", follow_redirects=True)
    client.get("/logout", follow_redirects=True)

    login_res = client.post(
        "/login",
        data={"identity": "admin@shopdemo.local", "password": os.environ.get("ADMIN_PASSWORD", "Admin123!")},
        follow_redirects=True,
    )
    assert login_res.status_code == 200
    admin_res = client.get("/admin")
    assert admin_res.status_code == 200
    html = admin_res.data.decode("utf-8")
    assert "Executive Store &amp; Sentiment Dashboard" in html
    assert f"₹{price:,.0f}" in html
    assert "Sentiment Trends Over Time" in html
    assert "Customer Review Activity" in html

    # Admin updates product stock & discount MRP
    upd = client.post(
        f"/admin/product/{pid}/update",
        data={"price": 19999, "original_price": 24999, "stock": 42, "is_featured": "1"},
        follow_redirects=True,
    )
    assert upd.status_code == 200
    with app_module.app.app_context():
        p_upd = app_module.db.session.get(app_module.Product, pid)
        assert p_upd.price == 19999
        assert p_upd.original_price == 24999
        assert p_upd.stock == 42
        assert p_upd.is_featured is True


def test_csrf_protection_enforced_when_enabled(client):
    app_module.app.config["WTF_CSRF_ENABLED"] = True
    res = client.post("/cart/add/1")
    assert res.status_code == 400
    app_module.app.config["WTF_CSRF_ENABLED"] = False
