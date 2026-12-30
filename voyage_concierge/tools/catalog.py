"""100% synthetic travel catalog for offline-safe, public demonstration.

Contains fictional airlines, boutique hotels, and destination advisories.
No real-world proprietary data, internal URLs, or personal information.
"""

from __future__ import annotations

from typing import Any

SUPPORTED_ORIGINS: tuple[str, ...] = ("SFO", "JFK", "HND")
SUPPORTED_DESTINATIONS: tuple[str, ...] = ("KIX", "CDG", "FCO", "HNL")
SUPPORTED_CITIES: tuple[str, ...] = ("Kyoto", "Paris", "Rome", "Honolulu")

AIRPORT_TO_CITY: dict[str, str] = {
    "KIX": "Kyoto",
    "CDG": "Paris",
    "FCO": "Rome",
    "HNL": "Honolulu",
}

SYNTHETIC_FLIGHTS: list[dict[str, Any]] = [
    {
        "flight_id": "VC-101",
        "airline": "Pacific Horizon Air",
        "origin_airport": "SFO",
        "destination_airport": "KIX",
        "cabin_class": "economy",
        "duration_hours": 11.5,
        "stops": 0,
        "price_usd": 820.0,
        "refundable": True,
    },
    {
        "flight_id": "VC-102",
        "airline": "Sakura Skyways",
        "origin_airport": "SFO",
        "destination_airport": "KIX",
        "cabin_class": "premium_economy",
        "duration_hours": 11.2,
        "stops": 0,
        "price_usd": 1390.0,
        "refundable": True,
    },
    {
        "flight_id": "VC-103",
        "airline": "Pacific Horizon Air",
        "origin_airport": "SFO",
        "destination_airport": "KIX",
        "cabin_class": "business",
        "duration_hours": 11.5,
        "stops": 0,
        "price_usd": 3150.0,
        "refundable": True,
    },
    {
        "flight_id": "VC-201",
        "airline": "Lumiere Airways",
        "origin_airport": "JFK",
        "destination_airport": "CDG",
        "cabin_class": "economy",
        "duration_hours": 7.4,
        "stops": 0,
        "price_usd": 640.0,
        "refundable": False,
    },
    {
        "flight_id": "VC-202",
        "airline": "Atlantic Crest Air",
        "origin_airport": "JFK",
        "destination_airport": "CDG",
        "cabin_class": "business",
        "duration_hours": 7.3,
        "stops": 0,
        "price_usd": 2450.0,
        "refundable": True,
    },
    {
        "flight_id": "VC-301",
        "airline": "Vela Italia Airlines",
        "origin_airport": "JFK",
        "destination_airport": "FCO",
        "cabin_class": "economy",
        "duration_hours": 8.6,
        "stops": 0,
        "price_usd": 690.0,
        "refundable": True,
    },
    {
        "flight_id": "VC-401",
        "airline": "Coral Breeze Air",
        "origin_airport": "SFO",
        "destination_airport": "HNL",
        "cabin_class": "economy",
        "duration_hours": 5.5,
        "stops": 0,
        "price_usd": 340.0,
        "refundable": True,
    },
    {
        "flight_id": "VC-402",
        "airline": "Coral Breeze Air",
        "origin_airport": "HND",
        "destination_airport": "HNL",
        "cabin_class": "economy",
        "duration_hours": 7.2,
        "stops": 0,
        "price_usd": 580.0,
        "refundable": True,
    },
]

SYNTHETIC_HOTELS: list[dict[str, Any]] = [
    {
        "hotel_id": "HTL-KYO-01",
        "name": "Kamo River Cedar Ryokan",
        "destination_city": "Kyoto",
        "style": "ryokan",
        "nightly_rate_usd": 240.0,
        "rating": 4.9,
        "free_cancellation": True,
        "neighborhood": "Higashiyama",
    },
    {
        "hotel_id": "HTL-KYO-02",
        "name": "Arashiyama Bamboo Eco Lodge",
        "destination_city": "Kyoto",
        "style": "eco",
        "nightly_rate_usd": 175.0,
        "rating": 4.7,
        "free_cancellation": True,
        "neighborhood": "Arashiyama",
    },
    {
        "hotel_id": "HTL-PAR-01",
        "name": "Hotel Atelier Marais",
        "destination_city": "Paris",
        "style": "boutique",
        "nightly_rate_usd": 260.0,
        "rating": 4.8,
        "free_cancellation": True,
        "neighborhood": "Le Marais",
    },
    {
        "hotel_id": "HTL-PAR-02",
        "name": "Maison Verte Bastille",
        "destination_city": "Paris",
        "style": "eco",
        "nightly_rate_usd": 185.0,
        "rating": 4.6,
        "free_cancellation": False,
        "neighborhood": "Bastille",
    },
    {
        "hotel_id": "HTL-ROM-01",
        "name": "Palazzo Trastevere Courtyard",
        "destination_city": "Rome",
        "style": "boutique",
        "nightly_rate_usd": 220.0,
        "rating": 4.8,
        "free_cancellation": True,
        "neighborhood": "Trastevere",
    },
    {
        "hotel_id": "HTL-HNL-01",
        "name": "Lanikai Palms Family Resort",
        "destination_city": "Honolulu",
        "style": "family",
        "nightly_rate_usd": 295.0,
        "rating": 4.7,
        "free_cancellation": True,
        "neighborhood": "Waikiki East",
    },
    {
        "hotel_id": "HTL-HNL-02",
        "name": "Diamond Head Eco Suites",
        "destination_city": "Honolulu",
        "style": "eco",
        "nightly_rate_usd": 195.0,
        "rating": 4.6,
        "free_cancellation": True,
        "neighborhood": "Kapahulu",
    },
]

SYNTHETIC_ADVISORIES: dict[str, dict[str, Any]] = {
    "kyoto": {
        "destination_city": "Kyoto",
        "advisory_level": "level_1_normal",
        "visa_summary": "Short-term tourism stays up to 90 days are visa-exempt for many passports; verify local entry rules before departure.",
        "local_transit_tip": "Use a rechargeable IC transit card for local rail and municipal buses; book express airport rail seats in advance.",
        "seasonal_highlights": [
            "Early-morning temple walks to avoid peak midday crowds",
            "Seasonal kaiseki dining reservations 2-3 weeks ahead",
            "Riverfront tea houses in Higashiyama and Uji",
        ],
        "emergency_number": "110 (Police) / 119 (Ambulance & Fire)",
    },
    "paris": {
        "destination_city": "Paris",
        "advisory_level": "level_2_increased_caution",
        "visa_summary": "Schengen short-stay tourism rules apply (up to 90 days in any 180-day period).",
        "local_transit_tip": "Use contactless Metro passes and stay mindful of pickpockets on crowded commuter lines.",
        "seasonal_highlights": [
            "Pre-booked timed-entry passes for major museums",
            "Neighborhood bakery walks in Le Marais and Canal Saint-Martin",
            "Evening Seine riverfront promenades",
        ],
        "emergency_number": "112 (EU-wide Emergency)",
    },
    "rome": {
        "destination_city": "Rome",
        "advisory_level": "level_1_normal",
        "visa_summary": "Schengen short-stay tourism rules apply (up to 90 days in any 180-day period).",
        "local_transit_tip": "Validate regional rail tickets before boarding; historic center sites are best explored on foot.",
        "seasonal_highlights": [
            "Sunrise walks through Piazza Navona and Trastevere",
            "Timed tickets for archaeological forums and galleries",
            "Local trattorias away from main tourist thoroughfares",
        ],
        "emergency_number": "112 (EU-wide Emergency)",
    },
    "honolulu": {
        "destination_city": "Honolulu",
        "advisory_level": "level_1_normal",
        "visa_summary": "Domestic US travel requires valid government photo ID; international visitors check ESTA/visa eligibility.",
        "local_transit_tip": "Use reef-safe sunscreen as required locally and reserve popular trail permits online ahead of arrival.",
        "seasonal_highlights": [
            "Early morning coastal hikes before afternoon trade-wind clouds",
            "Local farmers markets for fresh tropical fruit",
            "Guided snorkeling tours at protected marine bays",
        ],
        "emergency_number": "911 (Emergency Services)",
    },
}


def find_flight_by_id(flight_id: str) -> dict[str, Any] | None:
    """Look up a synthetic flight record by exact flight_id."""
    for flight in SYNTHETIC_FLIGHTS:
        if flight["flight_id"] == flight_id:
            return flight
    return None


def find_hotel_by_id(hotel_id: str) -> dict[str, Any] | None:
    """Look up a synthetic hotel record by exact hotel_id."""
    for hotel in SYNTHETIC_HOTELS:
        if hotel["hotel_id"] == hotel_id:
            return hotel
    return None
