"""Admin analytics aggregation service connected strictly to live database tables."""
from sqlalchemy import func, case


def build_admin_analytics(db, User, Product, Review, Order, OrderItem, ProductView, stats_map):
    """Compute all 12 KPI & Chart.js datasets directly from SQLite records."""
    products = Product.query.order_by(Product.name).all()
    product_count = len(products)
    total_users = User.query.count()
    customer_count = User.query.filter_by(is_admin=False).count()
    order_count = Order.query.count()
    total_revenue = round(float(db.session.query(func.coalesce(func.sum(Order.total), 0.0)).scalar() or 0.0), 2)

    # Global sentiment counts & percentages
    sent_rows = (
        db.session.query(Review.sentiment, func.count(Review.id))
        .group_by(Review.sentiment)
        .all()
    )
    counts = {"Positive": 0, "Neutral": 0, "Negative": 0}
    for s, cnt in sent_rows:
        if s in counts:
            counts[s] = int(cnt)
    total_reviews = sum(counts.values())
    percentages = {
        k: round(v * 100.0 / total_reviews, 1) if total_reviews else 0.0
        for k, v in counts.items()
    }

    # Global rating distribution (1 to 5 stars)
    rating_rows = (
        db.session.query(Review.rating, func.count(Review.id))
        .group_by(Review.rating)
        .all()
    )
    rating_dist = {5: 0, 4: 0, 3: 0, 2: 0, 1: 0}
    for rating_val, cnt in rating_rows:
        if rating_val in rating_dist:
            rating_dist[rating_val] = int(cnt)
    avg_store_rating = round(
        sum(star * cnt for star, cnt in rating_dist.items()) / total_reviews, 2
    ) if total_reviews else 0.0

    # Per-product sentiment chart data (stacked bar)
    chart_labels = [p.name for p in products]
    chart_values = [
        {
            "Positive": stats_map.get(p.id, {}).get("positive_count", 0),
            "Neutral": stats_map.get(p.id, {}).get("neutral_count", 0),
            "Negative": stats_map.get(p.id, {}).get("negative_count", 0),
        }
        for p in products
    ]

    # Products to watch (highest negative % among reviewed products)
    negative_products = []
    for p in products:
        st = stats_map.get(p.id, {})
        n = st.get("review_count", 0)
        if n > 0:
            negative_products.append({
                "product": p,
                "negative": st["negative_count"],
                "total": n,
                "percent": st["negative_pct"],
            })
    negative_products.sort(key=lambda x: (x["percent"], x["total"]), reverse=True)

    # 5. Most popular products (units sold + views + reviews)
    most_popular = sorted(
        products,
        key=lambda p: (
            stats_map.get(p.id, {}).get("units_sold", 0),
            stats_map.get(p.id, {}).get("view_count", 0),
            stats_map.get(p.id, {}).get("review_count", 0),
        ),
        reverse=True,
    )[:6]

    # 6. Best-rated products (Bayesian rating + average rating + positive %)
    best_rated = sorted(
        [p for p in products if stats_map.get(p.id, {}).get("review_count", 0) > 0],
        key=lambda p: (
            stats_map.get(p.id, {}).get("bayesian_rating", 0),
            stats_map.get(p.id, {}).get("avg_rating", 0),
            stats_map.get(p.id, {}).get("positive_pct", 0),
        ),
        reverse=True,
    )[:6]

    # 11. Top-performing products (actual revenue + units sold + rating + positive sentiment)
    rev_by_product_rows = (
        db.session.query(
            OrderItem.product_id,
            func.coalesce(func.sum(OrderItem.quantity * OrderItem.unit_price), 0.0),
            func.coalesce(func.sum(OrderItem.quantity), 0),
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    prod_revenue_map = {r[0]: (round(float(r[1] or 0.0), 2), int(r[2] or 0)) for r in rev_by_product_rows}

    top_performing = []
    for p in products:
        st = stats_map.get(p.id, {})
        rev_amt, units = prod_revenue_map.get(p.id, (0.0, 0))
        top_performing.append({
            "product": p,
            "revenue": rev_amt,
            "units_sold": units,
            "views": st.get("view_count", 0),
            "avg_rating": st.get("avg_rating", 0.0),
            "review_count": st.get("review_count", 0),
            "positive_pct": st.get("positive_pct", 0.0),
            "quality_score": st.get("quality_score", 0.0),
        })
    top_performing.sort(
        key=lambda x: (x["revenue"], x["units_sold"], x["quality_score"]),
        reverse=True,
    )

    # 9. Sentiment trends over time & 12. Customer review activity over time
    trend_rows = (
        db.session.query(
            func.date(Review.created_at).label("day"),
            func.count(Review.id),
            func.sum(case((Review.sentiment == "Positive", 1), else_=0)),
            func.sum(case((Review.sentiment == "Neutral", 1), else_=0)),
            func.sum(case((Review.sentiment == "Negative", 1), else_=0)),
            func.avg(Review.rating),
        )
        .group_by(func.date(Review.created_at))
        .order_by(func.date(Review.created_at))
        .all()
    )
    trend_dates = []
    trend_positive = []
    trend_neutral = []
    trend_negative = []
    activity_counts = []
    activity_avg_ratings = []
    for day, cnt, pos, neu, neg, avg_r in trend_rows:
        if not day:
            continue
        trend_dates.append(str(day))
        activity_counts.append(int(cnt or 0))
        trend_positive.append(int(pos or 0))
        trend_neutral.append(int(neu or 0))
        trend_negative.append(int(neg or 0))
        activity_avg_ratings.append(round(float(avg_r or 0.0), 2))

    # 10. Product category performance
    cat_map = {}
    for p in products:
        st = stats_map.get(p.id, {})
        rev_amt, units = prod_revenue_map.get(p.id, (0.0, 0))
        entry = cat_map.setdefault(
            p.category,
            {
                "category": p.category,
                "product_count": 0,
                "review_count": 0,
                "positive_count": 0,
                "rating_weighted_sum": 0.0,
                "units_sold": 0,
                "revenue": 0.0,
                "views": 0,
            },
        )
        entry["product_count"] += 1
        entry["review_count"] += st.get("review_count", 0)
        entry["positive_count"] += st.get("positive_count", 0)
        entry["rating_weighted_sum"] += st.get("avg_rating", 0.0) * st.get("review_count", 0)
        entry["units_sold"] += units
        entry["revenue"] = round(entry["revenue"] + rev_amt, 2)
        entry["views"] += st.get("view_count", 0)

    category_performance = []
    for cat, entry in sorted(cat_map.items()):
        rc = entry["review_count"]
        avg_r = round(entry["rating_weighted_sum"] / rc, 2) if rc else 0.0
        pos_pct = round(entry["positive_count"] * 100.0 / rc, 1) if rc else 0.0
        category_performance.append({
            "category": cat,
            "product_count": entry["product_count"],
            "review_count": rc,
            "avg_rating": avg_r,
            "positive_pct": pos_pct,
            "units_sold": entry["units_sold"],
            "revenue": entry["revenue"],
            "views": entry["views"],
        })

    # Aspect counts across all stored reviews (using SQL / light iteration)
    aspect_counts = {}
    for (aspects_str,) in db.session.query(Review.aspects).filter(Review.aspects != "").all():
        for raw in (aspects_str or "").split(","):
            a = raw.strip()
            if a:
                aspect_counts[a] = aspect_counts.get(a, 0) + 1

    return {
        "product_count": product_count,
        "user_count": total_users,
        "customer_count": customer_count,
        "order_count": order_count,
        "total_revenue": total_revenue,
        "total_reviews": total_reviews,
        "avg_store_rating": avg_store_rating,
        "counts": counts,
        "percentages": percentages,
        "rating_dist": rating_dist,
        "chart_labels": chart_labels,
        "chart_values": chart_values,
        "negative_products": negative_products[:5],
        "most_popular": most_popular,
        "best_rated": best_rated,
        "top_performing": top_performing[:6],
        "trend_dates": trend_dates,
        "trend_positive": trend_positive,
        "trend_neutral": trend_neutral,
        "trend_negative": trend_negative,
        "activity_counts": activity_counts,
        "activity_avg_ratings": activity_avg_ratings,
        "category_performance": category_performance,
        "aspect_counts": dict(sorted(aspect_counts.items(), key=lambda kv: kv[1], reverse=True)),
    }
