from photree.collection.membership import (
    closes_cycle,
    compute_holders,
    reachable_collections,
)


class TestReachableCollections:
    def test_follows_sub_collections_transitively(self) -> None:
        members = {"a": ["b"], "b": ["c"], "d": ["a"]}

        assert reachable_collections("a", members) == {"a", "b", "c"}

    def test_terminates_on_an_existing_cycle(self) -> None:
        assert reachable_collections("a", {"a": ["b"], "b": ["a"]}) == {"a", "b"}


class TestClosesCycle:
    def test_member_containing_the_collection_transitively_closes_a_cycle(
        self,
    ) -> None:
        assert closes_cycle("a", "b", {"b": ["c"], "c": ["a"]})

    def test_collection_listing_itself_closes_a_cycle(self) -> None:
        assert closes_cycle("a", "a", {})

    def test_unrelated_member_closes_no_cycle(self) -> None:
        assert not closes_cycle("a", "b", {"b": ["c"], "a": ["b"]})


class TestComputeHolders:
    def test_maps_each_member_to_the_collections_listing_it(self) -> None:
        assert compute_holders({"a": ["x", "y"], "b": ["y"], "c": []}) == {
            "x": ("a",),
            "y": ("a", "b"),
        }

    def test_a_member_listed_twice_by_a_collection_has_it_once(self) -> None:
        assert compute_holders({"a": ["x", "x"]}) == {"x": ("a",)}
