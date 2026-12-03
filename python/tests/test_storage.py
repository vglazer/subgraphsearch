"""Dense and sparse storage from Python: the same graph, the same searches."""
import numpy as np
import pytest

import subgraphsearch as ss


def random_edges(n: int, p: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    u, v = np.triu_indices(n, 1)
    keep = rng.random(len(u)) < p
    return np.stack([u[keep], v[keep]], axis=1).astype(np.uint32)


def test_storage_is_chosen_and_converted():
    edges = random_edges(120, 0.1, 1)
    dense = ss.Graph(120, edges)
    sparse = ss.Graph(120, edges, storage="sparse")
    assert dense.storage == "dense" and sparse.storage == "sparse"
    assert dense == sparse
    assert dense.with_storage("sparse").storage == "sparse"
    assert sparse.with_storage("dense") == dense
    assert np.array_equal(dense.edges(), sparse.edges())
    with pytest.raises(ValueError):
        ss.Graph(3, [(0, 1)], storage="compact")


def test_searches_match():
    edges = random_edges(150, 0.08, 2)
    dense, sparse = ss.Graph(150, edges), ss.Graph(150, edges, storage="sparse")
    for kwargs in ({}, {"connected": True}):
        a = ss.search(dense, 12, 14, seed=5, experiments=4, **kwargs)
        b = ss.search(sparse, 12, 14, seed=5, experiments=4, **kwargs)
        assert [e.vertices for e in a.experiments] == [e.vertices for e in b.experiments]
        assert [e.moves for e in a.experiments] == [e.moves for e in b.experiments]
