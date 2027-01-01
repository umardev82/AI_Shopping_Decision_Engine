"""Per-country settings. Adding a market means adding an entry here plus its retailers."""
from pydantic import BaseModel


class Country(BaseModel):
    code: str
    name: str
    currency: str
    tavily_name: str
    languages: list[str]
    size_system: str
    occasions: list[str]
    budget_steps: list[tuple[int, int]]
    google_shopping: bool  # is the country in https://serpapi.com/google-shopping-countries.json


COUNTRIES: dict[str, Country] = {
    "PK": Country(code="PK", name="Pakistan", currency="PKR", tavily_name="pakistan",
                  languages=["English", "Roman Urdu", "Urdu"], size_system="EU shoes, S-XXL",
                  occasions=["wedding", "eid", "office", "party", "casual", "sport", "winter"],
                  budget_steps=[(0, 5000), (5000, 15000), (15000, 35000)], google_shopping=False),
    "AE": Country(code="AE", name="UAE", currency="AED", tavily_name="united arab emirates",
                  languages=["English"], size_system="EU shoes, S-XXL",
                  occasions=["eid", "office", "party", "wedding", "casual", "sport"],
                  budget_steps=[(0, 150), (150, 300), (300, 600)], google_shopping=True),
}
CURRENCIES = ["PKR", "AED", "USD"]
