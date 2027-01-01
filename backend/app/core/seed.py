"""Starting retailers. Live ones begin as "review": an admin must approve each after reading its terms."""
import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Retailer
from app.services.search.demo_data import DEMO_RETAILERS

LIVE = [("Outfitters", "outfitters.com.pk", "PK"), ("Nishat Linen", "nishatlinen.com", "PK"), ("Ndure", "ndure.com", "PK"),
        ("Jafferjees", "jafferjees.com", "PK"), ("Stylo", "stylo.pk", "PK"), ("Bata Pakistan", "bata.com.pk", "PK"),
        ("Borjan", "borjan.com.pk", "PK"), ("Hush Puppies Pakistan", "hushpuppies.com.pk", "PK"), ("Servis", "servis.pk", "PK"),
        ("J. Junaid Jamshed", "junaidjamshed.com", "PK"), ("Edenrobe", "edenrobe.com", "PK"), ("Limelight", "limelight.pk", "PK"),
        ("Breakout", "breakout.com.pk", "PK"), ("The Giving Movement", "thegivingmovement.com", "AE")]


async def seed(db: AsyncSession) -> None:
    rows = [dict(id=uuid.uuid4(), name=n, domain=d, country=c, policy_status="approved", is_demo=True, provider_metadata={})
            for n, d, c in DEMO_RETAILERS.values()]
    rows += [dict(id=uuid.uuid4(), name=n, domain=d, country=c, policy_status="review", is_demo=False,
                  provider_metadata={"platform": "shopify"}) for n, d, c in LIVE]
    await db.execute(insert(Retailer).values(rows).on_conflict_do_nothing(index_elements=["domain"]))
    await db.commit()
