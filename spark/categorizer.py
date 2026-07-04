from __future__ import annotations

from dataclasses import dataclass


KEYWORD_CATEGORY_MAP = {
    "Food": ["swiggy", "zomato", "restaurant", "cafe", "pizza", "food", "tea", "coffee"],
    "Shopping": ["amazon", "flipkart", "myntra", "shopping", "store", "stores", "mall", "trade"],
    "Rent": ["rent", "landlord", "housing"],
    "Travel": ["uber", "ola", "metro", "irctc", "flight", "hotel", "travel", "fuel", "petrol pump", "petrol"],
    "Education": ["course", "udemy", "college", "tuition", "book", "exam"],
    "Medical": ["hospital", "pharmacy", "doctor", "medical", "clinic", "medicare", "dr "],
    "Subscriptions": ["subscription", "netflix", "spotify", "prime", "hotstar", "adobe", "openai", "openal"],
    "Entertainment": ["movie", "game"],
    "Bills": ["electricity", "water", "wifi", "broadband", "mobile", "bill", "gas"],
    "Savings": ["sip", "mutual fund", "fd", "deposit", "savings"],
}


SUBSCRIPTION_KEYWORDS = {"netflix", "spotify", "prime", "hotstar", "adobe", "subscription"}


@dataclass(frozen=True)
class CategorizedTransaction:
    category: str
    is_subscription: bool


def categorize_description(description: str, fallback_category: str | None = None) -> CategorizedTransaction:
    normalized = (description or "").lower()
    is_subscription = any(keyword in normalized for keyword in SUBSCRIPTION_KEYWORDS)

    for category, keywords in KEYWORD_CATEGORY_MAP.items():
        if any(keyword in normalized for keyword in keywords):
            return CategorizedTransaction(category=category, is_subscription=is_subscription)

    return CategorizedTransaction(category=fallback_category or "Other", is_subscription=is_subscription)
