"""MS-DRG tables, CMS's grouper and code editor, a Python grouper, and pricing.

- `group(claims, version)`: CMS's Java grouper and Medicare Code Editor in one long-lived JVM, cached.
- `group_py(claims, version)`: the same grouping formulas and code attributes evaluated in Python (no MCE).
- `price(account, payer, ctx)`, `price_outpatient(claim, payer, ctx)` and `price_professional(...)`: see
  ccc.drg.pricing. What isn't loaded raises ccc.drg.pricing.PriceLookupError (a LookupError).
"""

from .grouper import group, normalize_version, version_for_discharge  # noqa: F401
from .pygrouper import code_level, group_py  # noqa: F401


def price(*args, **kwargs):
    from .pricing import price as _price
    return _price(*args, **kwargs)


def price_professional(*args, **kwargs):
    from .pricing import price_professional as _pp
    return _pp(*args, **kwargs)


def price_outpatient(*args, **kwargs):
    from .pricing import price_outpatient as _po
    return _po(*args, **kwargs)
