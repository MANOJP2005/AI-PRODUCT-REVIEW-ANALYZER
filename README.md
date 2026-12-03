# NexaMart — AI-Assisted E-Commerce Website for Customer Review Sentiment Analysis

**NexaMart** is a full-stack, AI-assisted e-commerce web application built with **Python**, **Flask**, **Flask-SQLAlchemy**, and **SQLite** that integrates automated customer review sentiment analysis and multi-attribute aspect detection directly into a transactional shopping workflow[cite: 13].

Instead of relying on heavyweight transformer models or external GPU-dependent APIs, NexaMart uses a decoupled, dual-path hybrid sentiment engine combining **VADER** (*Valence Aware Dictionary and Sentiment Reasoner*) with a deterministic offline lexicon-and-negation fallback and 7-aspect keyword tagging, persisting derived insights at write time for zero-latency **Chart.js** administrative analytics.

---

## Key Features

* **E-Commerce Storefront & Cart:** Product catalogue with keyword search, category filtering, price/rating sorting, session-based shopping bag, and simulated order checkout (`Order` and `OrderItem` records).
* **Authentication & Role-Based Access Control:** Secure user registration, login, and session management powered by **Flask-Login** and **Werkzeug** password hashing, with protected administrative routes (`is_admin`).
* **Fault-Tolerant Hybrid Sentiment Classification:**
  * **Primary Engine (VADER):** Categorizes review text into **Positive** ($c \ge +0.05$), **Neutral** ($-0.05 < c < +0.05$), or **Negative** ($c \le -0.05$) using compound polarity scores[cite: 13].
  * **Offline Fallback Engine:** Deterministic local lexicon analyzer with 2-token negation-window inversion ($S_{fb} = \frac{n_{pos} - n_{neg}}{\max(n_{pos} + n_{neg}, 1)}$, threshold $\pm 0.20$) ensuring uninterrupted classification without external corpora.
* **7-Aspect Product Keyword Tagging:** Multi-label aspect extraction across **Quality**, **Price/Value**, **Delivery**, **Battery**, **Performance**, **Design**, and **Comfort**[cite: 13].
* **Transactional Review Integrity:** Enforces a composite database uniqueness constraint on `(user_id, product_id)` (one review per user per product) with automatic re-analysis upon review edits and admin batch re-analysis support.
* **Administrator Insight Studio Dashboard:** Displays KPI summary cards, overall sentiment doughnut charts, stacked product comparison bar charts, "Products to Watch" negative-share rankings, and aspect mention summaries powered by **Chart.js**.

---

## System Architecture

NexaMart follows a modular four-tier architecture[cite: 13]:

1. **Presentation Layer:** Jinja2 HTML templates, responsive CSS, client-side JavaScript, and Chart.js visualizations.
2. **Application & Authentication Layer:** Python/Flask routes (`app.py`), input validation (review length 5–1,200 characters, 1–5 star rating), Flask-Login sessions, and Werkzeug password hashing[cite: 13].
3. **Review Intelligence Service (`sentiment_service.py`):** Standalone NLP service returning polarity label, numerical score, active engine identifier, and detected aspect list[cite: 13].
4. **Relational Database Layer:** SQLite via Flask-SQLAlchemy with five core models: `User`, `Product`, `Review`, `Order`, and `OrderItem`.

---

## Tech Stack

* **Backend:** Python 3.10, Flask, Flask-SQLAlchemy, Flask-Login, Werkzeug
* **Frontend:** HTML5, CSS3, JavaScript, Jinja2, Chart.js
* **Database:** SQLite
* **NLP & Testing:** VADER (`vaderSentiment` / NLTK), Custom Lexicon Fallback, Pytest

---

## Local Installation & Setup

> **Note:** This project is configured for local execution (not cloud-hosted).

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/](https://github.com/)<your-username>/<your-repo-name>.git
   cd <your-repo-name>

```

2. **Create and activate a virtual environment:**
```bash
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

```


3. **Install dependencies:**
```bash
pip install -r requirements.txt

```


4. **Run the application:**
```bash
python app.py

```


Open `http://127.0.0.1:5000` in your browser.
5. **Run automated unit tests:**
```bash
pytest

```



---

## Evaluation & Benchmark Results

* **Functional Verification:** 4 automated Pytest cases (positive, negative, neutral boundary, and multi-aspect battery/delivery extraction) pass in **0.14 seconds**.


* **Quantitative Benchmark ($N = 1,500$ stratified public Amazon product reviews):**

| Task / Model | Accuracy (%) | Precision | Recall | Macro-F1 | Avg. CPU Latency |
| --- | --- | --- | --- | --- | --- |
| Sentiment: Local Lexicon Fallback | 71.40% | 0.72 | 0.71 | 0.71 | 0.4 ms |
| **Sentiment: NexaMart VADER Engine** | **79.80%** | **0.80** | **0.80** | **0.79** | **1.8 ms** |
| Sentiment: TF-IDF + Logistic Reg. (Ref.) | 83.60% | 0.84 | 0.84 | 0.84 | 3.2 ms |
| **Aspect Extraction: 7-Aspect Matcher** | **88.20%** | **0.89** | **0.85** | **0.87** | **0.3 ms** |

---

## Current Scope & Limitations

* **Simulated Checkout:** Order placement records transactional `Order` and `OrderItem` entries for demonstration without integrating a live payment gateway.


* **Lexicon & Rule-Based Boundaries:** Sarcasm, implicit sentiment without explicit polarity words, and conflicting multi-aspect sentiments within a single sentence (e.g., *"great screen, terrible battery"*) require span-level transformer models planned for future work.



---

## Authors

* **Manoj P** (`20231CSE0339`) — Department of CSE, Presidency University, Bengaluru


* **Nitin Kamat** (`20231CSE0335`) — Department of CSE, Presidency University, Bengaluru


* **Yash Vardhan** (`20231CSE0344`) — Department of CSE, Presidency University, Bengaluru


* **Dr. Nagaraja S.R** — Professor & Head, Department of CSE, Presidency University, Bengaluru



```

```
