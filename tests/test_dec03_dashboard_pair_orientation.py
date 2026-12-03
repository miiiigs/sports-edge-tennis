from decimal import Decimal
import pytest
from sports_edge_tennis.dashboard.current_offer import canonical_pair

P = (Decimal("1.69"), Decimal("2.02"))

def test_direct_and_reversed_bindings():
    assert canonical_pair(P, ["a","b"], [("a",1),("b",2)], (1,2)) == P
    assert canonical_pair(P, ["a","b"], [("a",2),("b",1)], (1,2)) == P[::-1]

@pytest.mark.parametrize("rows", [[], [("a",1)], [("a",1),("a",2)], [("a",1),("b",3)], [("a",1),("b",1)]])
def test_unproven_binding_is_unavailable(rows):
    assert canonical_pair(P, ["a","b"], rows, (1,2)) is None
