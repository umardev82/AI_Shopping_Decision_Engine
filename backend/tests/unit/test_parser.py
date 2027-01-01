

def test_category_page_is_not_a_product():
    import json

    from app.services.extraction.parser import parse_html
    items = [{"@type": "Product", "name": f"Bag {i}", "offers": {"@type": "Offer", "price": 6525, "priceCurrency": "PKR"}} for i in range(5)]
    ld = f'<script type="application/ld+json">{json.dumps([{"@type": "ItemList", "name": "Bags"}, *items])}</script>'
    assert not parse_html(ld).is_product
    assert parse_html('<meta property="og:type" content="product">' + ld).is_product  # a product page with a "related" list
