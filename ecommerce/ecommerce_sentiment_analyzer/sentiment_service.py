"""Local review sentiment and aspect-level insight service.

Uses VADER when installed. A transparent lexicon fallback keeps the app usable
without external downloads. Aspect insights are strictly derived from stored
customer review text.
"""
import re

POSITIVE = {
    "amazing", "awesome", "excellent", "great", "good", "love", "loved", "perfect",
    "best", "fast", "comfortable", "useful", "worth", "recommend", "beautiful",
    "reliable", "smooth", "fantastic", "happy", "impressed", "durable", "easy",
    "clear", "bright", "efficient", "nice", "superb", "works", "wonderful", "value",
    "sturdy", "solid", "neat", "safely", "balanced", "pleased", "satisfied", "stylish",
    "responsive", "convenient", "premium", "quiet", "crisp", "lightweight",
}
NEGATIVE = {
    "bad", "terrible", "awful", "poor", "worst", "hate", "hated", "broken", "slow",
    "disappointed", "disappointing", "waste", "cheap", "cheaper", "defective", "damaged",
    "overpriced", "uncomfortable", "issue", "issues", "problem", "problems", "fail",
    "failed", "failure", "noisy", "weak", "drains", "drain", "late", "delay", "delayed",
    "delays", "useless", "return", "refund", "fragile", "annoying", "cracked",
    "underwhelming", "frustrating", "inconsistent", "basic", "unsatisfied", "lag",
}
NEGATIONS = {
    "not", "never", "no", "isn't", "wasn't", "doesn't", "don't", "didn't", "hardly", "aren't",
}

ASPECTS = {
    "quality": {
        "quality", "build", "durable", "durability", "material", "materials", "broken",
        "fragile", "finish", "sturdy", "solid", "craftsmanship", "defective",
    },
    "price/value": {
        "price", "cost", "expensive", "cheap", "cheaper", "overpriced", "value",
        "worth", "money", "budget", "affordable", "deal", "priced",
    },
    "delivery": {
        "delivery", "shipping", "arrived", "late", "delay", "delayed", "delays",
        "packaging", "package", "courier", "dispatch", "shipped", "safely",
    },
    "battery": {
        "battery", "charge", "charging", "charger", "drains", "drain", "backup",
        "power", "mah", "standby",
    },
    "performance": {
        "performance", "performs", "speed", "fast", "slow", "lag", "works",
        "responsive", "smooth", "reliable", "consistent", "inconsistent", "efficient",
    },
    "design": {
        "design", "look", "looks", "beautiful", "color", "colour", "size",
        "stylish", "attractive", "appearance", "compact", "sleek", "display", "screen",
    },
    "comfort": {
        "comfort", "comfortable", "fit", "uncomfortable", "weight", "light",
        "lightweight", "ergonomic", "soft", "breathable", "grip", "strain",
    },
}

ASPECT_LABELS = {
    "quality": "Product Quality",
    "price/value": "Price",
    "delivery": "Delivery",
    "battery": "Battery",
    "performance": "Performance",
    "design": "Design",
    "comfort": "Comfort",
}

# Ordered consistently for UI display
ASPECT_ORDER = [
    "quality",
    "price/value",
    "delivery",
    "performance",
    "battery",
    "design",
    "comfort",
]

_VADER_ANALYZER = None
_VADER_CHECKED = False


def _get_vader():
    global _VADER_ANALYZER, _VADER_CHECKED
    if not _VADER_CHECKED:
        _VADER_CHECKED = True
        try:
            from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
            _VADER_ANALYZER = SentimentIntensityAnalyzer()
        except ImportError:
            _VADER_ANALYZER = None
    return _VADER_ANALYZER


def _lexicon_score(text):
    tokens = re.findall(r"[a-z']+", (text or "").lower())
    pos = neg = 0
    for i, token in enumerate(tokens):
        prev = tokens[i - 1] if i else ""
        if token in POSITIVE:
            if prev in NEGATIONS:
                neg += 1
            else:
                pos += 1
        elif token in NEGATIVE:
            if prev in NEGATIONS:
                pos += 1
            else:
                neg += 1
    total = pos + neg
    score = (pos - neg) / max(total, 1)
    return total, round(score, 3)


def analyze_sentiment(text):
    """Return (label, compound_score). Uses VADER when installed, else local lexicon."""
    text = text or ""
    vader = _get_vader()
    if vader is not None:
        scores = vader.polarity_scores(text)
        compound = float(scores["compound"])
        if compound >= 0.05:
            label = "Positive"
        elif compound <= -0.05:
            label = "Negative"
        else:
            label = "Neutral"
        return label, round(compound, 4)

    total, score = _lexicon_score(text)
    if total == 0 or abs(score) < 0.20:
        return "Neutral", score
    return ("Positive" if score > 0 else "Negative"), score


def analyze_aspects(text):
    """Return list of matched aspect keys present in review text."""
    tokens = set(re.findall(r"[a-z']+", (text or "").lower()))
    found = [aspect for aspect in ASPECT_ORDER if tokens & ASPECTS[aspect]]
    return found


def format_aspect_label(aspect_key):
    """Map an internal aspect key to a user-facing label."""
    key = (aspect_key or "").strip().lower()
    return ASPECT_LABELS.get(key, key.title())


def analyze_aspect_sentiments(text):
    """Analyze sentiment per detected aspect at the clause/sentence level.

    Returns a dict: {aspect_key: {"label": ..., "score": ..., "display": ...}}
    """
    text = (text or "").strip()
    if not text:
        return {}

    clauses = [c.strip() for c in re.split(r"[.!?;]+|\bbut\b|\bhowever\b|\balthough\b", text, flags=re.IGNORECASE) if c.strip()]
    if not clauses:
        clauses = [text]

    aspect_scores = {}
    for clause in clauses:
        matched = analyze_aspects(clause)
        if not matched:
            continue
        _, score = analyze_sentiment(clause)
        if abs(score) < 0.05:
            lex_total, lex_score = _lexicon_score(clause)
            if lex_total > 0 and abs(lex_score) >= 0.20:
                score = lex_score * 0.5
        for asp in matched:
            aspect_scores.setdefault(asp, []).append(score)

    # Fallback to whole text if no clause matched cleanly
    if not aspect_scores:
        matched = analyze_aspects(text)
        _, score = analyze_sentiment(text)
        if abs(score) < 0.05:
            lex_total, lex_score = _lexicon_score(text)
            if lex_total > 0 and abs(lex_score) >= 0.20:
                score = lex_score * 0.5
        for asp in matched:
            aspect_scores[asp] = [score]

    results = {}
    for asp, scores in aspect_scores.items():
        avg = sum(scores) / len(scores)
        if avg >= 0.05:
            lbl = "Positive"
        elif avg <= -0.05:
            lbl = "Negative"
        else:
            lbl = "Neutral"
        results[asp] = {
            "label": lbl,
            "score": round(avg, 3),
            "display": format_aspect_label(asp),
        }
    return results


def summarize_product_aspects(reviews):
    """Aggregate aspect counts & generate grounded insight statements from stored reviews.

    Only uses aspects actually mentioned in stored reviews. Returns:
    {
        "aspects": [
            {"key": ..., "label": ..., "total": ..., "positive": ..., "neutral": ...,
             "negative": ..., "positive_pct": ..., "negative_pct": ...}
        ],
        "insights": [
            {"aspect": ..., "tone": "positive"|"negative"|"mixed", "text": ...}
        ]
    }
    """
    stats = {
        asp: {"positive": 0, "neutral": 0, "negative": 0, "total": 0}
        for asp in ASPECT_ORDER
    }

    for review in reviews:
        body = getattr(review, "body", "") or ""
        aspect_map = analyze_aspect_sentiments(body)
        if not aspect_map and getattr(review, "aspects", ""):
            # Fallback to stored comma-separated aspect tags using overall review sentiment
            rev_label = getattr(review, "sentiment", "Neutral")
            for raw in review.aspects.split(","):
                k = raw.strip().lower()
                if k in stats:
                    aspect_map[k] = {"label": rev_label}

        for asp, info in aspect_map.items():
            if asp not in stats:
                continue
            lbl = info["label"].lower()
            if lbl in ("positive", "neutral", "negative"):
                stats[asp][lbl] += 1
                stats[asp]["total"] += 1

    aspect_list = []
    insights = []

    for asp in ASPECT_ORDER:
        row = stats[asp]
        total = row["total"]
        if total == 0:
            continue
        pos_pct = round(row["positive"] * 100 / total, 1)
        neg_pct = round(row["negative"] * 100 / total, 1)
        neu_pct = round(row["neutral"] * 100 / total, 1)
        label = format_aspect_label(asp)

        aspect_list.append({
            "key": asp,
            "label": label,
            "total": total,
            "positive": row["positive"],
            "neutral": row["neutral"],
            "negative": row["negative"],
            "positive_pct": pos_pct,
            "neutral_pct": neu_pct,
            "negative_pct": neg_pct,
        })

        # Generate accurate, non-fabricated summary insight based on counts
        noun = label.lower()
        if pos_pct >= 60 and row["positive"] >= 2:
            insights.append({
                "aspect": label,
                "tone": "positive",
                "text": f"Customers appreciate the {noun} ({pos_pct}% positive across {total} review mentions).",
            })
        elif neg_pct >= 50 and row["negative"] >= 2:
            insights.append({
                "aspect": label,
                "tone": "negative",
                "text": f"Several customers raised concerns about {noun} ({neg_pct}% negative across {total} review mentions).",
            })
        elif total >= 2:
            if row["positive"] > row["negative"]:
                insights.append({
                    "aspect": label,
                    "tone": "mixed",
                    "text": f"Feedback on {noun} leans positive ({row['positive']} positive vs. {row['negative']} negative out of {total} mentions).",
                })
            elif row["negative"] > row["positive"]:
                insights.append({
                    "aspect": label,
                    "tone": "negative",
                    "text": f"Feedback on {noun} leans negative ({row['negative']} negative vs. {row['positive']} positive out of {total} mentions).",
                })
            else:
                insights.append({
                    "aspect": label,
                    "tone": "mixed",
                    "text": f"Customer opinions on {noun} are mixed ({row['positive']} positive, {row['negative']} negative across {total} mentions).",
                })

    aspect_list.sort(key=lambda x: x["total"], reverse=True)
    return {"aspects": aspect_list, "insights": insights[:5]}
