import json
import os
import uuid
from datetime import datetime, timedelta
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func, text
from werkzeug.security import check_password_hash, generate_password_hash

from analytics_service import build_admin_analytics
from recommendation_service import (
    build_product_stats_map,
    get_customers_also_viewed,
    get_frequently_bought_together,
    get_recently_viewed,
    get_recommended_for_you,
    get_similar_products,
    get_top_picks,
)
from sentiment_service import (
    analyze_aspect_sentiments,
    analyze_aspects,
    analyze_sentiment,
    format_aspect_label,
    summarize_product_aspects,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-this-key")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL",
    "sqlite:///" + os.path.join(app.root_path, "shop.db"),
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
csrf = CSRFProtect(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "warning"


# ---------------------------------------------------------------------------
# Database Models
# ---------------------------------------------------------------------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    reviews = db.relationship("Review", backref="author", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Float, nullable=False)
    original_price = db.Column(db.Float, nullable=True)
    image_url = db.Column(db.String(500), nullable=False)
    stock = db.Column(db.Integer, default=20, nullable=False)
    is_featured = db.Column(db.Boolean, default=False, nullable=False)
    specifications = db.Column(db.Text, default="{}", nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    reviews = db.relationship("Review", backref="product", cascade="all, delete-orphan", lazy=True)

    @property
    def average_rating(self):
        values = [r.rating for r in self.reviews]
        return round(sum(values) / len(values), 1) if values else 0

    @property
    def discount_percent(self):
        if self.original_price and self.original_price > self.price:
            return round((self.original_price - self.price) * 100.0 / self.original_price)
        return 0

    @property
    def has_discount(self):
        return bool(self.original_price and self.original_price > self.price)

    @property
    def specs_dict(self):
        if not self.specifications:
            return {}
        try:
            parsed = json.loads(self.specifications)
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            return {}


class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    body = db.Column(db.Text, nullable=False)
    sentiment = db.Column(db.String(20), nullable=False)
    sentiment_score = db.Column(db.Float, nullable=False, default=0)
    aspects = db.Column(db.Text, default="")
    helpful_count = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=True)
    __table_args__ = (db.UniqueConstraint("product_id", "user_id", name="one_review_per_user_product"),)


class ReviewVote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    review_id = db.Column(db.Integer, db.ForeignKey("review.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("review_id", "user_id", name="one_helpful_vote_per_user_review"),)


class ProductView(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True)
    session_key = db.Column(db.String(64), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id", ondelete="CASCADE"), nullable=False, index=True)
    viewed_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    total = db.Column(db.Float, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    items = db.relationship("OrderItem", backref="order", cascade="all, delete-orphan", lazy=True)


class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("order.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    product_name = db.Column(db.String(140), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)


# ---------------------------------------------------------------------------
# Auth & Helpers
# ---------------------------------------------------------------------------
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return fn(*args, **kwargs)
    return wrapped


def sentiment_counts(reviews):
    counts = {"Positive": 0, "Neutral": 0, "Negative": 0}
    for r in reviews:
        counts[r.sentiment] = counts.get(r.sentiment, 0) + 1
    return counts


def _get_visitor_key():
    key = session.get("visitor_id")
    if not key:
        key = uuid.uuid4().hex
        session["visitor_id"] = key
    return key


def _record_product_view(product_id):
    visitor_key = _get_visitor_key()
    uid = current_user.id if current_user.is_authenticated else None
    cutoff = datetime.utcnow() - timedelta(minutes=5)
    existing = (
        ProductView.query.filter(
            ProductView.product_id == product_id,
            ProductView.session_key == visitor_key,
            ProductView.viewed_at >= cutoff,
        )
        .first()
    )
    if existing:
        existing.viewed_at = datetime.utcnow()
        if uid and not existing.user_id:
            existing.user_id = uid
    else:
        db.session.add(ProductView(user_id=uid, session_key=visitor_key, product_id=product_id))
    db.session.commit()


@app.template_filter("aspect_label")
def aspect_label_filter(value):
    return format_aspect_label(value)


@app.context_processor
def inject_globals():
    cart = session.get("cart", {})
    compare_ids = [int(i) for i in session.get("compare", []) if str(i).isdigit()]
    compare_products = []
    if compare_ids:
        found = {p.id: p for p in Product.query.filter(Product.id.in_(compare_ids)).all()}
        compare_products = [found[pid] for pid in compare_ids if pid in found]
    nav_categories = [
        c[0] for c in db.session.query(Product.category).distinct().order_by(Product.category).all()
    ]
    return {
        "cart_count": sum(int(q) for q in cart.values()),
        "compare_ids": compare_ids,
        "compare_count": len(compare_products),
        "compare_products": compare_products,
        "nav_categories": nav_categories,
    }


# ---------------------------------------------------------------------------
# Storefront & Catalog Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    sort = request.args.get("sort", "featured").strip()
    min_price = request.args.get("min_price", type=float)
    max_price = request.args.get("max_price", type=float)
    min_rating = request.args.get("min_rating", type=float)
    in_stock = request.args.get("in_stock") == "1"
    discount_only = request.args.get("discount_only") == "1"

    all_products = Product.query.all()
    stats_map = build_product_stats_map(db, Product, Review, OrderItem, ProductView)

    filtered = list(all_products)
    if q:
        ql = q.lower()
        filtered = [
            p for p in filtered
            if ql in p.name.lower() or ql in p.category.lower() or ql in p.description.lower()
        ]
    if category:
        filtered = [p for p in filtered if p.category == category]
    if min_price is not None:
        filtered = [p for p in filtered if p.price >= min_price]
    if max_price is not None:
        filtered = [p for p in filtered if p.price <= max_price]
    if min_rating is not None:
        filtered = [p for p in filtered if stats_map.get(p.id, {}).get("avg_rating", 0) >= min_rating]
    if in_stock:
        filtered = [p for p in filtered if p.stock > 0]
    if discount_only:
        filtered = [p for p in filtered if p.discount_percent > 0]

    if sort == "price-low":
        filtered.sort(key=lambda p: p.price)
    elif sort == "price-high":
        filtered.sort(key=lambda p: p.price, reverse=True)
    elif sort == "rating":
        filtered.sort(
            key=lambda p: (
                stats_map.get(p.id, {}).get("bayesian_rating", 0),
                stats_map.get(p.id, {}).get("avg_rating", 0),
            ),
            reverse=True,
        )
    elif sort == "newest":
        filtered.sort(key=lambda p: p.created_at or datetime.min, reverse=True)
    elif sort == "discount":
        filtered.sort(key=lambda p: p.discount_percent, reverse=True)
    elif sort == "bestselling":
        filtered.sort(
            key=lambda p: (
                stats_map.get(p.id, {}).get("units_sold", 0),
                stats_map.get(p.id, {}).get("quality_score", 0),
            ),
            reverse=True,
        )
    else:  # featured
        filtered.sort(
            key=lambda p: (
                1 if p.is_featured else 0,
                stats_map.get(p.id, {}).get("quality_score", 0),
            ),
            reverse=True,
        )

    is_filtering = any([q, category, min_price is not None, max_price is not None, min_rating is not None, in_stock, discount_only]) or sort != "featured"

    # Curated homepage sections (strictly driven by real DB attributes/metrics)
    featured_products = sorted(
        [p for p in all_products if p.is_featured],
        key=lambda p: stats_map.get(p.id, {}).get("quality_score", 0),
        reverse=True,
    )[:4]
    if not featured_products:
        featured_products = sorted(
            all_products,
            key=lambda p: stats_map.get(p.id, {}).get("quality_score", 0),
            reverse=True,
        )[:4]

    trending_products = sorted(
        all_products,
        key=lambda p: (
            stats_map.get(p.id, {}).get("view_count", 0) * 2
            + stats_map.get(p.id, {}).get("units_sold", 0) * 5
            + stats_map.get(p.id, {}).get("positive_pct", 0) * 0.1
        ),
        reverse=True,
    )[:4]

    bestselling_products = sorted(
        all_products,
        key=lambda p: (
            stats_map.get(p.id, {}).get("units_sold", 0),
            stats_map.get(p.id, {}).get("review_count", 0),
            stats_map.get(p.id, {}).get("avg_rating", 0),
        ),
        reverse=True,
    )[:4]

    top_rated_products = sorted(
        [p for p in all_products if stats_map.get(p.id, {}).get("review_count", 0) > 0],
        key=lambda p: (
            stats_map.get(p.id, {}).get("bayesian_rating", 0),
            stats_map.get(p.id, {}).get("avg_rating", 0),
        ),
        reverse=True,
    )[:4]

    new_arrivals = sorted(
        all_products,
        key=lambda p: (p.created_at or datetime.min, p.id),
        reverse=True,
    )[:4]

    discounted_products = sorted(
        [p for p in all_products if p.discount_percent > 0],
        key=lambda p: p.discount_percent,
        reverse=True,
    )[:4]

    visitor_key = session.get("visitor_id")
    uid = current_user.id if current_user.is_authenticated else None
    recently_viewed = get_recently_viewed(db, Product, ProductView, uid, visitor_key, limit=4)
    recommended_products, rec_reason, rec_personalized = get_recommended_for_you(
        db, Product, Order, OrderItem, ProductView, all_products, stats_map, uid, visitor_key, limit=4
    )
    top_picks = get_top_picks(all_products, stats_map, limit=4)

    categories = sorted({p.category for p in all_products})

    return render_template(
        "index.html",
        products=filtered,
        categories=categories,
        stats_map=stats_map,
        q=q,
        category=category,
        sort=sort,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        in_stock=in_stock,
        discount_only=discount_only,
        is_filtering=is_filtering,
        featured_products=featured_products,
        trending_products=trending_products,
        bestselling_products=bestselling_products,
        top_rated_products=top_rated_products,
        new_arrivals=new_arrivals,
        discounted_products=discounted_products,
        recently_viewed=recently_viewed,
        recommended_products=recommended_products,
        rec_reason=rec_reason,
        rec_personalized=rec_personalized,
        top_picks=top_picks,
    )


# ---------------------------------------------------------------------------
# Product Detail, Reviews & Recommendations
# ---------------------------------------------------------------------------
@app.route("/product/<int:product_id>", methods=["GET", "POST"])
def product_detail(product_id):
    product = Product.query.get_or_404(product_id)

    if request.method == "POST":
        if not current_user.is_authenticated:
            flash("Please sign in before submitting a review.", "warning")
            return redirect(url_for("login"))
        body = request.form.get("body", "").strip()
        rating = request.form.get("rating", type=int)
        if not body or len(body) < 5 or len(body) > 1200:
            flash("Review must be between 5 and 1,200 characters.", "danger")
        elif rating not in [1, 2, 3, 4, 5]:
            flash("Please select a rating from 1 to 5.", "danger")
        else:
            review = Review.query.filter_by(product_id=product.id, user_id=current_user.id).first()
            label, score = analyze_sentiment(body)
            aspects = ", ".join(analyze_aspects(body))
            if review:
                review.rating = rating
                review.body = body
                review.sentiment = label
                review.sentiment_score = score
                review.aspects = aspects
                review.updated_at = datetime.utcnow()
                message = f"Your review was updated and reclassified as {label}."
            else:
                review = Review(
                    product_id=product.id,
                    user_id=current_user.id,
                    rating=rating,
                    body=body,
                    sentiment=label,
                    sentiment_score=score,
                    aspects=aspects,
                )
                db.session.add(review)
                message = f"Review submitted and classified as {label}."
            db.session.commit()
            flash(message, "success")
            return redirect(url_for("product_detail", product_id=product.id) + "#reviews")
    else:
        _record_product_view(product.id)

    # All genuine stored reviews for this product
    all_reviews = Review.query.filter_by(product_id=product.id).all()
    total_reviews = len(all_reviews)
    counts = sentiment_counts(all_reviews)
    sentiment_pct = {
        k: round(counts[k] * 100.0 / total_reviews, 1) if total_reviews else 0.0
        for k in ("Positive", "Neutral", "Negative")
    }

    # 1-5 star rating breakdown
    star_counts = {5: 0, 4: 0, 3: 0, 2: 0, 1: 0}
    for r in all_reviews:
        if r.rating in star_counts:
            star_counts[r.rating] += 1
    star_distribution = [
        {
            "star": s,
            "count": star_counts[s],
            "pct": round(star_counts[s] * 100.0 / total_reviews, 1) if total_reviews else 0.0,
        }
        for s in (5, 4, 3, 2, 1)
    ]

    # Aspect-level sentiment insights (explicitly separated from raw reviews)
    aspect_summary = summarize_product_aspects(all_reviews)

    # Verified purchasers for this product (from real Order + OrderItem)
    verified_user_ids = {
        row[0]
        for row in db.session.query(Order.user_id)
        .join(OrderItem, Order.id == OrderItem.order_id)
        .filter(OrderItem.product_id == product.id)
        .all()
    }

    # Review filtering, sorting, and pagination
    review_sort = request.args.get("review_sort", "recent")
    review_sentiment = request.args.get("sentiment", "").strip()
    review_rating = request.args.get("rating", type=int)
    verified_only = request.args.get("verified") == "1"
    page = max(1, request.args.get("page", 1, type=int))
    per_page = 10

    filtered_reviews = list(all_reviews)
    if review_sentiment in ("Positive", "Neutral", "Negative"):
        filtered_reviews = [r for r in filtered_reviews if r.sentiment == review_sentiment]
    if review_rating in (1, 2, 3, 4, 5):
        filtered_reviews = [r for r in filtered_reviews if r.rating == review_rating]
    if verified_only:
        filtered_reviews = [r for r in filtered_reviews if r.user_id in verified_user_ids]

    if review_sort == "helpful":
        filtered_reviews.sort(
            key=lambda r: (r.helpful_count, r.updated_at or r.created_at),
            reverse=True,
        )
    elif review_sort == "highest":
        filtered_reviews.sort(
            key=lambda r: (r.rating, r.helpful_count, r.created_at),
            reverse=True,
        )
    elif review_sort == "lowest":
        filtered_reviews.sort(
            key=lambda r: (r.rating, -(r.helpful_count)),
        )
    else:  # recent
        filtered_reviews.sort(key=lambda r: r.updated_at or r.created_at, reverse=True)

    filtered_total = len(filtered_reviews)
    total_pages = max(1, (filtered_total + per_page - 1) // per_page)
    page = min(page, total_pages)
    paged_reviews = filtered_reviews[(page - 1) * per_page : page * per_page]

    # Per-review aspect sentiment pills + user vote lookup
    review_aspect_tags = {
        r.id: analyze_aspect_sentiments(r.body)
        for r in paged_reviews
    }

    user_voted_ids = set()
    existing_review = None
    user_verified_buyer = False
    if current_user.is_authenticated:
        user_verified_buyer = current_user.id in verified_user_ids
        if not current_user.is_admin:
            existing_review = Review.query.filter_by(
                product_id=product.id, user_id=current_user.id
            ).first()
        if paged_reviews:
            paged_ids = [r.id for r in paged_reviews]
            user_voted_ids = {
                v.review_id
                for v in ReviewVote.query.filter(
                    ReviewVote.user_id == current_user.id,
                    ReviewVote.review_id.in_(paged_ids),
                ).all()
            }

    # Recommendations for product detail page
    all_products = Product.query.all()
    stats_map = build_product_stats_map(db, Product, Review, OrderItem, ProductView)
    similar_products = get_similar_products(product, all_products, stats_map, limit=4)
    also_viewed, is_coview_based = get_customers_also_viewed(
        db, ProductView, product, all_products, stats_map, limit=4
    )
    fbt_products, is_order_backed = get_frequently_bought_together(
        db, OrderItem, product, all_products, stats_map, limit=2
    )
    fbt_total = round(product.price + sum(p.price for p in fbt_products), 2)

    visitor_key = session.get("visitor_id")
    uid = current_user.id if current_user.is_authenticated else None
    recently_viewed = get_recently_viewed(
        db, Product, ProductView, uid, visitor_key, exclude_product_id=product.id, limit=4
    )

    return render_template(
        "product.html",
        product=product,
        product_stats=stats_map.get(product.id, {}),
        stats_map=stats_map,
        counts=counts,
        sentiment_pct=sentiment_pct,
        star_distribution=star_distribution,
        aspect_summary=aspect_summary,
        existing_review=existing_review,
        user_verified_buyer=user_verified_buyer,
        verified_user_ids=verified_user_ids,
        user_voted_ids=user_voted_ids,
        reviews=paged_reviews,
        review_aspect_tags=review_aspect_tags,
        filtered_total=filtered_total,
        total_reviews=total_reviews,
        page=page,
        total_pages=total_pages,
        review_sort=review_sort,
        review_sentiment=review_sentiment,
        review_rating=review_rating,
        verified_only=verified_only,
        similar_products=similar_products,
        also_viewed=also_viewed,
        is_coview_based=is_coview_based,
        fbt_products=fbt_products,
        is_order_backed=is_order_backed,
        fbt_total=fbt_total,
        recently_viewed=recently_viewed,
    )


@app.route("/review/<int:review_id>/helpful", methods=["POST"])
@login_required
def toggle_helpful_vote(review_id):
    review = Review.query.get_or_404(review_id)
    if review.user_id == current_user.id:
        msg = "You cannot mark your own review as helpful."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"ok": False, "message": msg, "helpful_count": review.helpful_count}), 400
        flash(msg, "info")
        return redirect(url_for("product_detail", product_id=review.product_id) + "#reviews")

    existing = ReviewVote.query.filter_by(review_id=review.id, user_id=current_user.id).first()
    if existing:
        db.session.delete(existing)
        voted = False
    else:
        db.session.add(ReviewVote(review_id=review.id, user_id=current_user.id))
        voted = True
    db.session.flush()
    review.helpful_count = ReviewVote.query.filter_by(review_id=review.id).count()
    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify({"ok": True, "voted": voted, "helpful_count": review.helpful_count})

    flash("Updated helpful vote.", "success")
    return redirect(request.referrer or (url_for("product_detail", product_id=review.product_id) + "#reviews"))


# ---------------------------------------------------------------------------
# Product Comparison
# ---------------------------------------------------------------------------
@app.route("/compare")
def compare_products():
    ids_param = request.args.get("ids", "").strip()
    if ids_param:
        compare_ids = [int(x) for x in ids_param.split(",") if x.strip().isdigit()][:4]
    else:
        compare_ids = [int(i) for i in session.get("compare", []) if str(i).isdigit()][:4]

    found = {p.id: p for p in Product.query.filter(Product.id.in_(compare_ids)).all()} if compare_ids else {}
    products = [found[pid] for pid in compare_ids if pid in found]
    stats_map = build_product_stats_map(db, Product, Review, OrderItem, ProductView)

    all_spec_keys = []
    for p in products:
        for k in p.specs_dict.keys():
            if k not in all_spec_keys:
                all_spec_keys.append(k)

    all_products = Product.query.order_by(Product.name).all()
    return render_template(
        "compare.html",
        products=products,
        stats_map=stats_map,
        spec_keys=all_spec_keys,
        all_products=all_products,
    )


@app.route("/compare/toggle/<int:product_id>", methods=["POST"])
def toggle_compare(product_id):
    product = Product.query.get_or_404(product_id)
    compare_list = [int(i) for i in session.get("compare", []) if str(i).isdigit()]
    if product.id in compare_list:
        compare_list.remove(product.id)
        added = False
        msg = f"Removed {product.name} from comparison."
    else:
        if len(compare_list) >= 4:
            added = False
            msg = "You can compare up to 4 products at a time."
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return jsonify({"ok": False, "message": msg, "count": len(compare_list)}), 400
            flash(msg, "warning")
            return redirect(request.referrer or url_for("compare_products"))
        compare_list.append(product.id)
        added = True
        msg = f"Added {product.name} to comparison."

    session["compare"] = compare_list
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "added": added, "count": len(compare_list), "message": msg})
    flash(msg, "success")
    return redirect(request.referrer or url_for("compare_products"))


@app.route("/compare/clear", methods=["POST"])
def clear_compare():
    session["compare"] = []
    flash("Comparison list cleared.", "info")
    return redirect(request.referrer or url_for("compare_products"))


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if len(username) < 3 or len(password) < 8 or "@" not in email:
            flash("Use a username of at least 3 characters, a valid email, and password of at least 8 characters.", "danger")
        elif User.query.filter(func.lower(User.username) == username.lower()).first() or User.query.filter_by(email=email).first():
            flash("Username or email already exists.", "danger")
        else:
            user = User(username=username, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash("Welcome to NexaMart! Your account is ready.", "success")
            return redirect(url_for("index"))
    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    if request.method == "POST":
        identity = request.form.get("identity", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter(func.lower(User.username) == identity.lower()).first()
        if not user:
            user = User.query.filter_by(email=identity.lower()).first()
        if user and user.check_password(password):
            login_user(user)
            flash("Signed in successfully.", "success")
            next_url = request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(url_for("admin_dashboard") if user.is_admin else url_for("index"))
        flash("Invalid username/email or password.", "danger")
    return render_template("auth.html", mode="login")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Shopping Cart, Bundles & Checkout
# ---------------------------------------------------------------------------
@app.route("/cart")
def cart():
    cart_data = session.get("cart", {})
    items, total, savings = [], 0.0, 0.0
    for pid, qty in cart_data.items():
        product = db.session.get(Product, int(pid))
        if product and int(qty) > 0:
            qty_int = min(int(qty), max(product.stock, 0))
            if qty_int <= 0:
                continue
            subtotal = product.price * qty_int
            items.append({"product": product, "quantity": qty_int, "subtotal": subtotal})
            total += subtotal
            if product.original_price and product.original_price > product.price:
                savings += (product.original_price - product.price) * qty_int
    return render_template("cart.html", items=items, total=round(total, 2), savings=round(savings, 2))


@app.route("/cart/add/<int:product_id>", methods=["POST"])
def add_to_cart(product_id):
    product = Product.query.get_or_404(product_id)
    if product.stock <= 0:
        flash(f"Sorry, {product.name} is currently out of stock.", "warning")
        return redirect(request.referrer or url_for("product_detail", product_id=product.id))

    add_qty = max(1, request.form.get("quantity", 1, type=int))
    cart_data = session.get("cart", {})
    key = str(product.id)
    new_qty = int(cart_data.get(key, 0)) + add_qty
    if new_qty > product.stock:
        flash(f"Only {product.stock} unit(s) of {product.name} available in stock.", "warning")
    else:
        cart_data[key] = new_qty
        session["cart"] = cart_data
        flash(f"{product.name} added to your cart.", "success")
    return redirect(request.referrer or url_for("index"))


@app.route("/cart/add-bundle", methods=["POST"])
def add_bundle_to_cart():
    raw_ids = request.form.getlist("product_ids")
    cart_data = session.get("cart", {})
    added_names = []
    skipped_names = []

    for raw_id in raw_ids:
        if not str(raw_id).isdigit():
            continue
        product = db.session.get(Product, int(raw_id))
        if not product or product.stock <= 0:
            continue
        key = str(product.id)
        next_qty = int(cart_data.get(key, 0)) + 1
        if next_qty <= product.stock:
            cart_data[key] = next_qty
            added_names.append(product.name)
        else:
            skipped_names.append(product.name)

    session["cart"] = cart_data
    if added_names:
        flash(f"Added bundle items to cart: {', '.join(added_names)}.", "success")
    if skipped_names:
        flash(f"Stock limit reached for: {', '.join(skipped_names)}.", "warning")
    return redirect(url_for("cart") if added_names else (request.referrer or url_for("index")))


@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart_data = session.get("cart", {})
    for pid in list(cart_data):
        product = db.session.get(Product, int(pid))
        qty = request.form.get(f"qty_{pid}", type=int)
        if not product or qty is None or qty <= 0 or product.stock <= 0:
            cart_data.pop(pid, None)
        else:
            cart_data[pid] = min(qty, product.stock)
    session["cart"] = cart_data
    flash("Cart updated.", "success")
    return redirect(url_for("cart"))


@app.route("/cart/remove/<int:product_id>", methods=["POST"])
def remove_from_cart(product_id):
    cart_data = session.get("cart", {})
    cart_data.pop(str(product_id), None)
    session["cart"] = cart_data
    flash("Item removed from cart.", "success")
    return redirect(url_for("cart"))


@app.route("/checkout", methods=["POST"])
@login_required
def checkout():
    cart_data = session.get("cart", {})
    if not cart_data:
        flash("Your cart is empty.", "warning")
        return redirect(url_for("cart"))
    order = Order(user_id=current_user.id, total=0)
    db.session.add(order)
    total = 0.0
    for pid, qty in cart_data.items():
        product = db.session.get(Product, int(pid))
        qty = int(qty)
        if not product or qty <= 0 or qty > product.stock:
            db.session.rollback()
            flash("One or more cart items are unavailable. Please review your cart.", "danger")
            return redirect(url_for("cart"))
        order.items.append(
            OrderItem(
                product_id=product.id,
                product_name=product.name,
                quantity=qty,
                unit_price=product.price,
            )
        )
        product.stock -= qty
        total += product.price * qty
    order.total = round(total, 2)
    db.session.commit()
    session["cart"] = {}
    flash(f"Demo order #{order.id} placed successfully. No payment was processed.", "success")
    return redirect(url_for("orders"))


@app.route("/orders")
@login_required
def orders():
    user_orders = Order.query.filter_by(user_id=current_user.id).order_by(Order.created_at.desc()).all()
    return render_template("orders.html", orders=user_orders)


# ---------------------------------------------------------------------------
# Admin Analytics & Operations
# ---------------------------------------------------------------------------
@app.route("/admin")
@admin_required
def admin_dashboard():
    stats_map = build_product_stats_map(db, Product, Review, OrderItem, ProductView)
    analytics = build_admin_analytics(db, User, Product, Review, Order, OrderItem, ProductView, stats_map)
    products = Product.query.order_by(Product.name).all()

    sentiment_filter = request.args.get("sentiment", "")
    product_filter = request.args.get("product", type=int)
    rating_filter = request.args.get("rating", type=int)
    page = max(1, request.args.get("page", 1, type=int))
    per_page = 20

    review_query = Review.query.order_by(Review.created_at.desc())
    if sentiment_filter in ("Positive", "Neutral", "Negative"):
        review_query = review_query.filter(Review.sentiment == sentiment_filter)
    if product_filter:
        review_query = review_query.filter(Review.product_id == product_filter)
    if rating_filter in (1, 2, 3, 4, 5):
        review_query = review_query.filter(Review.rating == rating_filter)

    pagination = review_query.paginate(page=page, per_page=per_page, error_out=False)

    return render_template(
        "admin.html",
        products=products,
        stats_map=stats_map,
        reviews=pagination.items,
        pagination=pagination,
        sentiment_filter=sentiment_filter,
        product_filter=product_filter,
        rating_filter=rating_filter,
        total=analytics["total_reviews"],
        **{k: v for k, v in analytics.items() if k != "total_reviews"},
    )


@app.route("/admin/reanalyze", methods=["POST"])
@admin_required
def reanalyze_reviews():
    for review in Review.query.all():
        review.sentiment, review.sentiment_score = analyze_sentiment(review.body)
        review.aspects = ", ".join(analyze_aspects(review.body))
    db.session.commit()
    flash("All reviews have been re-analyzed.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/product/<int:product_id>/update", methods=["POST"])
@admin_required
def admin_update_product(product_id):
    product = Product.query.get_or_404(product_id)
    price = request.form.get("price", type=float)
    original_price = request.form.get("original_price", type=float)
    stock = request.form.get("stock", type=int)
    is_featured = request.form.get("is_featured") == "1"

    if price is None or price <= 0:
        flash("Price must be greater than zero.", "danger")
        return redirect(url_for("admin_dashboard") + "#catalog")
    if stock is None or stock < 0:
        flash("Stock cannot be negative.", "danger")
        return redirect(url_for("admin_dashboard") + "#catalog")
    if original_price is not None and original_price > 0 and original_price <= price:
        original_price = None

    product.price = round(price, 2)
    product.original_price = round(original_price, 2) if (original_price and original_price > price) else None
    product.stock = stock
    product.is_featured = is_featured
    db.session.commit()
    flash(f"Updated {product.name} inventory and pricing.", "success")
    return redirect(url_for("admin_dashboard") + "#catalog")


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------
@app.errorhandler(403)
def forbidden(_):
    return render_template("error.html", code=403, message="You do not have permission to access this page."), 403


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", code=404, message="The page you requested could not be found."), 404


# ---------------------------------------------------------------------------
# Additive Schema Migration & Safe Seed Data
# ---------------------------------------------------------------------------
DEFAULT_PRODUCT_METADATA = {
    "Nova X Smartphone": {
        "image_url": "/static/img/products/smartphone.png",
        "original_price": 29999.0,
        "is_featured": True,
        "days_ago": 18,
        "specs": {
            "Display": "6.5\" FHD+ AMOLED 120Hz",
            "Processor": "Octa-Core 5G SoC",
            "Storage": "128 GB / 8 GB RAM",
            "Battery": "5000 mAh Fast Charge",
            "Camera": "50 MP Dual AI Camera",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "Sonic Wireless Headphones": {
        "image_url": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?auto=format&fit=crop&w=900&q=80",
        "original_price": 4499.0,
        "is_featured": True,
        "days_ago": 24,
        "specs": {
            "Driver": "40 mm Dynamic Neodymium",
            "Connectivity": "Bluetooth 5.3 + AUX",
            "Battery Life": "Up to 35 Hours",
            "Weight": "225 g Over-Ear",
            "Microphones": "Dual ENC Call Mic",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "Pulse Smart Watch": {
        "image_url": "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=900&q=80",
        "original_price": None,
        "is_featured": True,
        "days_ago": 15,
        "specs": {
            "Display": "1.43\" Always-On AMOLED",
            "Water Resistance": "5 ATM Swim-Ready",
            "Battery Life": "Up to 10 Days",
            "Sensors": "Heart Rate, SpO2, Sleep",
            "Compatibility": "Android & iOS",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "Everyday Backpack": {
        "image_url": "/static/img/products/backpack.jpg",
        "original_price": None,
        "is_featured": False,
        "days_ago": 30,
        "specs": {
            "Capacity": "24 Liters",
            "Laptop Sleeve": "Padded up to 15.6\"",
            "Material": "Water-Resistant Polyester",
            "Weight": "680 g",
            "Compartments": "3 Main + Side Bottle",
            "Warranty": "1 Year Stitch & Zip",
        },
    },
    "Mechanical Keyboard": {
        "image_url": "https://images.unsplash.com/photo-1587829741301-dc798b83add3?auto=format&fit=crop&w=900&q=80",
        "original_price": None,
        "is_featured": False,
        "days_ago": 12,
        "specs": {
            "Layout": "75% Compact (84 Keys)",
            "Switches": "Tactile Mechanical",
            "Backlight": "Adjustable White LED",
            "Connection": "Detachable USB-C",
            "Keycaps": "Double-Shot ABS",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "Brew Mini Coffee Maker": {
        "image_url": "https://www.wonderchef.com/cdn/shop/files/6809756.jpg?v=1757415602",
        "original_price": None,
        "is_featured": False,
        "days_ago": 28,
        "specs": {
            "Capacity": "600 ml (4–5 Cups)",
            "Power": "650 W Rapid Brew",
            "Filter": "Reusable Mesh Basket",
            "Anti-Drip": "Yes, Pause & Pour",
            "Dimensions": "Compact Countertop",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "AirFlow Desk Fan": {
        "image_url": "/static/img/products/fan.jpg",
        "original_price": None,
        "is_featured": False,
        "days_ago": 8,
        "specs": {
            "Speed Modes": "3 Whisper-Quiet Levels",
            "Tilt": "360° Adjustable Head",
            "Noise Level": "< 32 dB",
            "Power": "USB-C / AC Adapter",
            "Timer": "2h / 4h Auto-Off",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "ProLite Laptop Stand": {
        "image_url": "/static/img/products/laptop_stand.jpg",
        "original_price": None,
        "is_featured": False,
        "days_ago": 6,
        "specs": {
            "Material": "Anodized Aluminium Alloy",
            "Adjustments": "6 Ergonomic Angles",
            "Compatibility": "10\" to 17\" Laptops",
            "Max Load": "10 kg",
            "Foldable": "Flat-Pack Portable",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "FitBand Pro Fitness Tracker": {
        "image_url": "https://images.unsplash.com/photo-1575311373937-040b8e1fd5b6?auto=format&fit=crop&w=900&q=80",
        "original_price": 2999.0,
        "is_featured": True,
        "days_ago": 4,
        "specs": {
            "Display": "1.1\" Color Touch OLED",
            "Tracking": "Steps, HR, Sleep, 14 Modes",
            "Waterproof": "IP68 / 50m",
            "Battery Life": "Up to 14 Days",
            "Weight": "24 g Ultra-Light",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "ClearView Portable Projector": {
        "image_url": "/static/img/products/projector.jpg",
        "original_price": 11499.0,
        "is_featured": False,
        "days_ago": 3,
        "specs": {
            "Resolution": "Native 720p (1080p Input)",
            "Brightness": "280 ANSI Lumens",
            "Inputs": "HDMI, USB, 3.5mm Audio",
            "Speakers": "Built-in Dual 5W",
            "Throw Size": "40\" to 120\"",
            "Warranty": "1 Year Manufacturer",
        },
    },
    "Zenith Running Shoes": {
        "image_url": "https://images.unsplash.com/photo-1542291026-7eec264c27ff?auto=format&fit=crop&w=900&q=80",
        "original_price": None,
        "is_featured": False,
        "days_ago": 2,
        "specs": {
            "Upper": "Breathable Engineered Mesh",
            "Insole": "Memory-Foam Cushion",
            "Outsole": "High-Grip Non-Slip Rubber",
            "Weight": "265 g (per shoe)",
            "Use Case": "Road Running & Training",
            "Warranty": "6 Months Sole & Stitch",
        },
    },
    "GlowSkin LED Face Mask": {
        "image_url": "/static/img/products/led_face_mask.jpg",
        "original_price": None,
        "is_featured": False,
        "days_ago": 1,
        "specs": {
            "Light Modes": "Red (630nm) & Blue (415nm)",
            "Session Timer": "10 / 15 / 20 Min Auto",
            "Battery": "Rechargeable Cordless",
            "Material": "Medical-Grade Silicone",
            "Eye Shield": "Built-in Comfort Pads",
            "Warranty": "1 Year Manufacturer",
        },
    },
}

BROKEN_IMAGE_MARKERS = (
    "photo-1505740420928?",
    "photo-1523275335684?",
    "photo-1587829741301?",
    "photo-1511707171634-5f897ff02aa9?",
    "photo-1553062407?",
    "photo-1495474472287?",
)


def ensure_additive_schema():
    """Safely add new columns to existing SQLite tables without dropping data."""
    db.create_all()

    prod_cols = {
        row[1]
        for row in db.session.execute(text('PRAGMA table_info("product")')).fetchall()
    }
    if "original_price" not in prod_cols:
        db.session.execute(text("ALTER TABLE product ADD COLUMN original_price FLOAT"))
    if "is_featured" not in prod_cols:
        db.session.execute(text("ALTER TABLE product ADD COLUMN is_featured BOOLEAN NOT NULL DEFAULT 0"))
    if "specifications" not in prod_cols:
        db.session.execute(text("ALTER TABLE product ADD COLUMN specifications TEXT NOT NULL DEFAULT '{}'"))
    if "created_at" not in prod_cols:
        db.session.execute(text("ALTER TABLE product ADD COLUMN created_at DATETIME"))

    rev_cols = {
        row[1]
        for row in db.session.execute(text('PRAGMA table_info("review")')).fetchall()
    }
    if "helpful_count" not in rev_cols:
        db.session.execute(text("ALTER TABLE review ADD COLUMN helpful_count INTEGER NOT NULL DEFAULT 0"))
    if "updated_at" not in rev_cols:
        db.session.execute(text("ALTER TABLE review ADD COLUMN updated_at DATETIME"))

    db.session.commit()


def seed_data():
    if Product.query.count() == 0:
        samples = [
            ("Nova X Smartphone", "Electronics", "A versatile smartphone with a bright display, dependable camera and all-day performance.", 24999, "/static/img/products/smartphone.png", 18),
            ("Sonic Wireless Headphones", "Electronics", "Comfortable wireless headphones with rich sound and long battery life.", 3499, "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?auto=format&fit=crop&w=900&q=80", 35),
            ("Pulse Smart Watch", "Wearables", "Track everyday activity, notifications and workouts with a lightweight smartwatch.", 4999, "https://images.unsplash.com/photo-1523275335684-37898b6baf30?auto=format&fit=crop&w=900&q=80", 22),
            ("Everyday Backpack", "Accessories", "A practical water-resistant backpack with a laptop compartment and multiple pockets.", 1799, "/static/img/products/backpack.jpg", 30),
            ("Mechanical Keyboard", "Accessories", "A compact mechanical keyboard designed for typing and productivity.", 2899, "https://images.unsplash.com/photo-1587829741301-dc798b83add3?auto=format&fit=crop&w=900&q=80", 16),
            ("Brew Mini Coffee Maker", "Home", "A compact coffee maker for quick coffee at home or in a small office.", 2299, "https://www.wonderchef.com/cdn/shop/files/6809756.jpg?v=1757415602", 12),
        ]
        for name, category, description, price, url, stock in samples:
            db.session.add(
                Product(name=name, category=category, description=description, price=price, image_url=url, stock=stock)
            )
        db.session.commit()

    # Non-destructive enrichment of missing specs, broken URLs, and initial deals
    has_any_discount = Product.query.filter(Product.original_price.isnot(None)).count() > 0
    has_any_featured = Product.query.filter_by(is_featured=True).count() > 0
    now = datetime.utcnow()

    for p in Product.query.all():
        meta = DEFAULT_PRODUCT_METADATA.get(p.name)
        if not meta:
            if p.created_at is None:
                p.created_at = now
            continue
        if any(marker in (p.image_url or "") for marker in BROKEN_IMAGE_MARKERS):
            p.image_url = meta["image_url"]
        if not p.specifications or p.specifications.strip() in ("", "{}"):
            p.specifications = json.dumps(meta["specs"])
        if p.created_at is None:
            p.created_at = now - timedelta(days=meta["days_ago"])
        if not has_any_discount and meta["original_price"]:
            p.original_price = meta["original_price"]
        if not has_any_featured and meta["is_featured"]:
            p.is_featured = True

    db.session.commit()

    admin_email = os.environ.get("ADMIN_EMAIL", "admin@shopdemo.local")
    admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")
    if not User.query.filter_by(email=admin_email).first():
        admin = User(username="admin", email=admin_email, is_admin=True)
        admin.set_password(admin_password)
        db.session.add(admin)
        db.session.commit()


with app.app_context():
    ensure_additive_schema()
    seed_data()


if __name__ == "__main__":
    app.run(debug=True)
