from sports_edge_tennis.live.oddspapi import ODDSPAPI_PLAN_BOOKMAKERS
from sports_edge_tennis.publication import PublicationHalted, PublicationError

def test_combined_candidate_preserves_book_scope_and_typed_halt():
    assert ODDSPAPI_PLAN_BOOKMAKERS == ("pinnacle+30", "1xbet", "bet365")
    assert issubclass(PublicationHalted, PublicationError)
