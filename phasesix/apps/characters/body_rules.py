"""The rulebook's rules for body modifications ("Körpermodifikationen", decided 2026-11-29, RB3).

- Biostrain: above 5, 10 and 15 (the tiers) the character's Endurance drops by 1, 2
  or 3 (and with it the wound rest roll, which rolls Endurance; changed 2026-11-29: no
  further rest dice are lost). Half the biostrain, rounded up, is
  added to the minimum roll of the rest rolls and of spell casting. A socket location
  with more sockets taken than it has counts the biostrain of its modifications
  double (``Character.bio_strain_breakdown``).
- Energy: from a surplus of 10 mA on, switching on an activatable modification takes
  a Resistance roll against a discharge; its minimum roll rises by the surplus minus 9
  (10 mA: +1, 12 mA: +3). A deficit takes consumers offline (``apps.characters.energy``).
"""

import math

#: The biostrain tiers: above each limit, Endurance drops by one more.
STRAIN_TIERS = (5, 10, 15)
#: From this surplus on, switching on an activatable modification risks a discharge.
SURPLUS_RISK_MA = 10


def strain_tier(bio_strain):
    """0 up to 5 biostrain, 1 above 5, 2 above 10, 3 above 15."""
    return sum(1 for limit in STRAIN_TIERS if bio_strain > limit)


def strain_minimum_roll(bio_strain):
    """What the biostrain adds to the minimum roll of rest rolls and spells: half of
    it, rounded up (nothing for none or less)."""
    return math.ceil(max(bio_strain, 0) / 2)


def discharge_minimum_roll_bonus(surplus):
    """What an energy surplus of ``surplus`` mA adds to the minimum roll of the
    Resistance roll against a discharge; 0 below ``SURPLUS_RISK_MA``."""
    if surplus < SURPLUS_RISK_MA:
        return 0
    return surplus - (SURPLUS_RISK_MA - 1)
