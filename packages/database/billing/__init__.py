"""Live billing helpers: Redis pulse reservation, settlement, reconciliation and rebuild.

Implements ADR-005. PostgreSQL holds the only system of record (the double-entry journal),
Redis holds the live spendable balance. All money in this package is whole paise, held in
Python ``int`` and PostgreSQL ``BIGINT``. Nothing here may use floats, ``Decimal`` or division
for money, and a test reads these modules to enforce that (P0-B3 acceptance test 12).
"""
