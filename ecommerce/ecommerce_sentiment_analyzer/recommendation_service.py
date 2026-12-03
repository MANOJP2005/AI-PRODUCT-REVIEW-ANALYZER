"""Data-driven product recommendation & catalog ranking service.

All recommendations and shelves are derived deterministically from stored
products, reviews, sentiment scores, browsing history, and order history.
Cold-start fallbacks use real ratings, positive sentiment, and popularity.
"""
import math
from sqlalchemy import func, case

COMPLEMENTARY_CATEGORIES = {
    "Electronics": ["Accessories", "Wearables", "Home"],
    "Wearables": ["Accessories", "Electronics", "Footwear"],
    "Accessories": ["Electronics", "Wearables", "Home"],
    "Home": ["Accessories", "Electronics", "Beauty"],
    "Footwear": ["Wearables", "Accessories"],
    "Beauty": ["Home", "Accessories"],
}


def build_product_stats_map(db, Product, Review, OrderItem, ProductView):
    """Compute per-product rating, sentiment, sales, and view aggregates in bulk."""
    products = Product.query.all()

    review_rows = (
        db.session.query(
            Review.product_id,
            func.count(Review.id),
            func.avg(Review.rating),
            func.avg(Review.sentiment_score),
            func.sum(case((Review.sentiment == "Positive", 1), else_=0)),
            func.sum(case((Review.sentiment == "Neutral", 1), else_=0)),
            func.sum(case((Review.sentiment == "Negative", 1), else_=0)),
        )
        .group_by(Review.product_id)
        .all()
    )
    rev_map = {r[0]: r for r in review_rows}

    sales_rows = (
        db.session.query(
            OrderItem.product_id,
            func.coalesce(func.sum(OrderItem.quantity), 0),
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    sales_map = {r[0]: int(r[1] or 0) for r in sales_rows}

    view_rows = (
        db.session.query(
            ProductView.product_id,
            func.count(ProductView.id),
        )
        .group_by(ProductView.product_id)
        .all()
    )
    view_map = {r[0]: int(r[1] or 0) for r in view_rows}

    # Global mean rating for Bayesian smoothing
    total_ratings_sum = sum((r[2] or 0) * r[1] for r in review_rows)
    total_reviews_cnt = sum(r[1] for r in review_rows)
    global_mean = (total_ratings_sum / total_reviews_cnt) if total_reviews_cnt else 3.5
    prior_weight = 5.0

    stats = {}
    for p in products:
        row = rev_map.get(p.id)
        if row and row[1] > 0:
            rev_count = int(row[1])
            avg_rating = round(float(row[2] or 0.0), 1)
            raw_avg = float(row[2] or 0.0)
            avg_sent = round(float(row[3] or 0.0), 3)
            pos = int(row[4] or 0)
            neu = int(row[5] or 0)
            neg = int(row[6] or 0)
            pos_pct = round(pos * 100.0 / rev_count, 1)
            neu_pct = round(neu * 100.0 / rev_count, 1)
            neg_pct = round(neg * 100.0 / rev_count, 1)
        else:
            rev_count = 0
            avg_rating = 0.0
            raw_avg = 0.0
            avg_sent = 0.0
            pos = neu = neg = 0
            pos_pct = neu_pct = neg_pct = 0.0

        units_sold = sales_map.get(p.id, 0)
        views = view_map.get(p.id, 0)

        discount_pct = 0
        if p.original_price and p.original_price > p.price:
            discount_pct = round((p.original_price - p.price) * 100.0 / p.original_price)

        bayesian = (prior_weight * global_mean + raw_avg * rev_count) / (prior_weight + rev_count)
        popularity_signal = math.log1p(units_sold * 3 + views + rev_count * 0.25)
        sentiment_signal = (pos_pct - neg_pct) / 100.0  # [-1, +1]
        quality_score = round(bayesian * 1.4 + sentiment_signal * 1.5 + popularity_signal * 0.4, 4)

        stats[p.id] = {
            "product_id": p.id,
            "avg_rating": avg_rating,
            "bayesian_rating": round(bayesian, 3),
            "review_count": rev_count,
            "positive_count": pos,
            "neutral_count": neu,
            "negative_count": neg,
            "positive_pct": pos_pct,
            "neutral_pct": neu_pct,
            "negative_pct": neg_pct,
            "avg_sentiment_score": avg_sent,
            "units_sold": units_sold,
            "view_count": views,
            "discount_percent": discount_pct,
            "quality_score": quality_score,
        }
    return stats


def get_recently_viewed(db, Product, ProductView, user_id, session_key, exclude_product_id=None, limit=6):
    """Return deduplicated recently viewed products for current user or session."""
    filters = []
    if user_id:
        filters.append(ProductView.user_id == user_id)
    if session_key:
        filters.append(ProductView.session_key == session_key)
    if not filters:
        return []

    from sqlalchemy import or_
    rows = (
        ProductView.query.filter(or_(*filters))
        .order_by(ProductView.viewed_at.desc())
        .limit(limit * 4)
        .all()
    )
    seen = set()
    product_ids = []
    for row in rows:
        if exclude_product_id and row.product_id == exclude_product_id:
            continue
        if row.product_id not in seen:
            seen.add(row.product_id)
            product_ids.append(row.product_id)
        if len(product_ids) >= limit:
            break

    if not product_ids:
        return []
    prods = {p.id: p for p in Product.query.filter(Product.id.in_(product_ids)).all()}
    return [prods[pid] for pid in product_ids if pid in prods]


def get_recommended_for_you(db, Product, Order, OrderItem, ProductView, all_products, stats_map, user_id, session_key, limit=4):
    """Recommend products from user purchase/browsing history, with cold-start fallback."""
    purchased_ids = set()
    viewed_ids = []

    if user_id:
        order_rows = (
            db.session.query(OrderItem.product_id)
            .join(Order, Order.id == OrderItem.order_id)
            .filter(Order.user_id == user_id)
            .all()
        )
        purchased_ids = {r[0] for r in order_rows}

    from sqlalchemy import or_
    view_filters = []
    if user_id:
        view_filters.append(ProductView.user_id == user_id)
    if session_key:
        view_filters.append(ProductView.session_key == session_key)
    if view_filters:
        v_rows = (
            ProductView.query.filter(or_(*view_filters))
            .order_by(ProductView.viewed_at.desc())
            .limit(20)
            .all()
        )
        viewed_ids = [r.product_id for r in v_rows]

    by_id = {p.id: p for p in all_products}
    interacted_ids = purchased_ids | set(viewed_ids)

    # Cold-start fallback when user has no browsing or purchase history
    if not interacted_ids:
        candidates = [p for p in all_products if p.stock > 0] or list(all_products)
        candidates.sort(
            key=lambda p: (
                stats_map.get(p.id, {}).get("quality_score", 0),
                stats_map.get(p.id, {}).get("avg_rating", 0),
            ),
            reverse=True,
        )
        return candidates[:limit], "Popular & top-rated picks to get you started", False

    # Build category & price preference profile from real history
    cat_weights = {}
    ref_prices = []
    for pid in purchased_ids:
        p = by_id.get(pid)
        if p:
            cat_weights[p.category] = cat_weights.get(p.category, 0.0) + 3.0
            ref_prices.append(p.price)
    for idx, pid in enumerate(viewed_ids):
        p = by_id.get(pid)
        if p:
            recency_weight = max(0.5, 1.5 - idx * 0.08)
            cat_weights[p.category] = cat_weights.get(p.category, 0.0) + recency_weight
            ref_prices.append(p.price)

    avg_pref_price = sum(ref_prices) / len(ref_prices) if ref_prices else 0.0

    # Score candidate products (prefer unpurchased in-stock items)
    candidates = [p for p in all_products if p.id not in purchased_ids and p.stock > 0]
    if len(candidates) < limit:
        candidates = [p for p in all_products if p.stock > 0] or list(all_products)

    def score_candidate(p):
        st = stats_map.get(p.id, {})
        cat_score = cat_weights.get(p.category, 0.0)
        # Boost complementary categories lightly if primary category exhausted
        if cat_score == 0:
            for pref_cat, w in cat_weights.items():
                if p.category in COMPLEMENTARY_CATEGORIES.get(pref_cat, []):
                    cat_score += w * 0.35
        price_bonus = 0.0
        if avg_pref_price > 0:
            ratio = abs(p.price - avg_pref_price) / max(avg_pref_price, 1.0)
            price_bonus = max(0.0, 1.0 - min(ratio, 1.0)) * 0.8
        # Slight penalty for the exact most recently viewed item so we suggest fresh options
        viewed_penalty = -0.6 if viewed_ids and p.id == viewed_ids[0] else 0.0
        return cat_score * 1.5 + st.get("quality_score", 0.0) + price_bonus + viewed_penalty

    candidates.sort(key=score_candidate, reverse=True)
    return candidates[:limit], "Tailored from your browsing and order history", True


def get_similar_products(product, all_products, stats_map, limit=4):
    """Find similar products prioritizing same category, price proximity, and rating/sentiment."""
    others = [p for p in all_products if p.id != product.id]

    def sim_score(p):
        st = stats_map.get(p.id, {})
        same_cat = 5.0 if p.category == product.category else 0.0
        comp_cat = 1.5 if p.category in COMPLEMENTARY_CATEGORIES.get(product.category, []) else 0.0
        price_diff = abs(p.price - product.price) / max(product.price, 1.0)
        price_sim = max(0.0, 1.0 - min(price_diff, 1.0)) * 2.0
        stock_bonus = 0.5 if p.stock > 0 else -3.0
        return same_cat + comp_cat + price_sim + st.get("quality_score", 0.0) * 0.4 + stock_bonus

    others.sort(key=sim_score, reverse=True)
    return others[:limit]


def get_customers_also_viewed(db, ProductView, product, all_products, stats_map, limit=4):
    """Find products co-viewed by the same users/sessions, with deterministic fallback."""
    viewers = ProductView.query.filter_by(product_id=product.id).all()
    user_ids = {v.user_id for v in viewers if v.user_id}
    sess_keys = {v.session_key for v in viewers if v.session_key}

    co_counts = {}
    if user_ids or sess_keys:
        from sqlalchemy import or_
        clauses = []
        if user_ids:
            clauses.append(ProductView.user_id.in_(user_ids))
        if sess_keys:
            clauses.append(ProductView.session_key.in_(sess_keys))
        co_rows = (
            db.session.query(ProductView.product_id, func.count(ProductView.id))
            .filter(or_(*clauses), ProductView.product_id != product.id)
            .group_by(ProductView.product_id)
            .all()
        )
        co_counts = {r[0]: int(r[1]) for r in co_rows}

    by_id = {p.id: p for p in all_products if p.id != product.id}
    if co_counts:
        ranked = sorted(
            by_id.values(),
            key=lambda p: (
                co_counts.get(p.id, 0),
                stats_map.get(p.id, {}).get("quality_score", 0.0),
            ),
            reverse=True,
        )
        # Keep items with actual co-views first, fill remaining deterministically
        return ranked[:limit], True

    # Deterministic fallback when co-view data is not yet accumulated for this product
    fallback = sorted(
        by_id.values(),
        key=lambda p: (
            1 if p.category == product.category else 0,
            stats_map.get(p.id, {}).get("view_count", 0),
            stats_map.get(p.id, {}).get("quality_score", 0.0),
        ),
        reverse=True,
    )
    return fallback[:limit], False


def get_frequently_bought_together(db, OrderItem, product, all_products, stats_map, limit=2):
    """Find products frequently ordered in the same order, or best-rated complementary items."""
    order_ids = [
        r[0] for r in db.session.query(OrderItem.order_id).filter_by(product_id=product.id).all()
    ]
    co_counts = {}
    if order_ids:
        co_rows = (
            db.session.query(OrderItem.product_id, func.sum(OrderItem.quantity))
            .filter(OrderItem.order_id.in_(order_ids), OrderItem.product_id != product.id)
            .group_by(OrderItem.product_id)
            .all()
        )
        co_counts = {r[0]: int(r[1] or 0) for r in co_rows}

    candidates = [p for p in all_products if p.id != product.id and p.stock > 0]
    if co_counts:
        candidates.sort(
            key=lambda p: (
                co_counts.get(p.id, 0),
                stats_map.get(p.id, {}).get("quality_score", 0.0),
            ),
            reverse=True,
        )
        return candidates[:limit], True

    comp_cats = COMPLEMENTARY_CATEGORIES.get(product.category, [])
    candidates.sort(
        key=lambda p: (
            2 if p.category in comp_cats else (1 if p.category == product.category else 0),
            stats_map.get(p.id, {}).get("quality_score", 0.0),
        ),
        reverse=True,
    )
    return candidates[:limit], False


def get_top_picks(all_products, stats_map, limit=4):
    """Top Picks combining high ratings, strong positive sentiment, and stock availability."""
    candidates = [p for p in all_products if p.stock > 0] or list(all_products)
    candidates.sort(
        key=lambda p: (
            stats_map.get(p.id, {}).get("positive_pct", 0.0) * 0.4
            + stats_map.get(p.id, {}).get("avg_rating", 0.0) * 15.0
            + stats_map.get(p.id, {}).get("quality_score", 0.0) * 5.0
        ),
        reverse=True,
    )
    return candidates[:limit]
