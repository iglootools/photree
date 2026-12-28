from photree.collection.membership import closes_cycle, reachable_collections
from photree.foundation.ids import CollectionId

_A, _B, _C, _D = map(CollectionId, "abcd")


class TestReachableCollections:
    def test_follows_sub_collections_transitively(self) -> None:
        members = {_A: [_B], _B: [_C], _D: [_A]}

        assert reachable_collections(_A, members) == {_A, _B, _C}

    def test_terminates_on_an_existing_cycle(self) -> None:
        assert reachable_collections(_A, {_A: [_B], _B: [_A]}) == {_A, _B}


class TestClosesCycle:
    def test_member_containing_the_collection_transitively_closes_a_cycle(
        self,
    ) -> None:
        assert closes_cycle(_A, _B, {_B: [_C], _C: [_A]})

    def test_collection_listing_itself_closes_a_cycle(self) -> None:
        assert closes_cycle(_A, _A, {})

    def test_unrelated_member_closes_no_cycle(self) -> None:
        assert not closes_cycle(_A, _B, {_B: [_C], _A: [_B]})
