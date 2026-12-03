# NexaMart — Intelligent E-Commerce Platform with Customer Review Sentiment Analysis

An upgraded Flask e-commerce platform combining an Amazon-inspired shopping experience, data-driven product recommendations, side-by-side product comparison, verified purchase & helpful review workflows, aspect-level customer sentiment analysis, and an interactive Chart.js admin analytics dashboard.

## Features
- **Modern Storefront & Discovery:** Curated homepage shelves (Featured, Trending, Best-Selling, Top-Rated, New Arrivals, Deals & Discounts, Recently Viewed), category strip, and multi-criteria filtering (keyword search, category, price range, minimum rating, stock availability, deals only, and sorting).
- **Intelligent Recommendations:** `Recommended For You` (browsing & order history with cold-start fallback), `Frequently Bought Together` (with 1-click bundle add-to-cart), `Customers Also Viewed`, `Similar Products`, and `Top Picks For You`.
- **Product Comparison:** Compare up to 4 products side by side across price, discount, average rating, review count, availability, positive/negative sentiment %, and product specifications.
- **Advanced Reviews & Aspect Sentiment:** 1–5 star distribution bars, Verified Purchase badges (derived from real orders), helpful voting, review sorting/filtering/pagination, one review per user per product (create & edit), and automated aspect sentiment insights (`Product Quality`, `Price`, `Delivery`, `Performance`, `Battery`, `Design`, `Comfort`) using VADER with a lexicon fallback.
- **Admin Analytics Dashboard:** Live KPIs (products, registered customers, orders, actual revenue, reviews, positive sentiment %) and interactive Chart.js visualizations (sentiment doughnut, rating distribution, category performance, sentiment trends over time, customer review activity, per-product breakdown), plus paginated Review Explorer, bulk re-analysis, and inventory/pricing controls.
- **Security:** Werkzeug password hashing, role-based admin access control, and CSRF protection via `Flask-WTF`.

## Windows setup (VS Code terminal)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000`

## Testing
Run automated tests from `ecommerce_sentiment_analyzer/`:
```powershell
python -m pytest -v
```
Tests automatically use an isolated temporary SQLite database via `tests/conftest.py` and do not modify `shop.db`.

## Demo administrator
- Email: `admin@shopdemo.local`
- Username: `admin`
- Password: `Admin123!`

Set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `SECRET_KEY` environment variables before any non-local deployment.
