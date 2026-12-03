"""The Graph type and graph generation."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from os import PathLike
from typing import TYPE_CHECKING

import numpy as np

from . import _core

if TYPE_CHECKING:
    from ._search import SearchResult

MODELS = ("exponential", "power", "geometric")


class Graph:
    """An immutable simple undirected graph on vertices ``0 .. n-1``.

    Build one from an edge list, read it from a file (graph6, sparse6, Matrix Market, edge list
    or ``sub_search`` adjacency lists), generate it with :func:`subgraphsearch.generate`, or convert it from
    networkx, igraph or SciPy with :mod:`subgraphsearch.convert`.

    >>> g = Graph(4, [(0, 1), (1, 2), (2, 3)])
    >>> g.num_vertices, g.num_edges
    (4, 3)

    ``storage`` chooses how adjacency is kept: ``"dense"`` keeps a bit matrix (``n * n / 8`` bytes)
    alongside the neighbor lists, ``"sparse"`` keeps the neighbor lists only, and ``"auto"`` (the
    default) is dense up to 1 GiB of matrix, about 92,700 vertices, and sparse beyond. Searches give
    the same results either way; sparse storage makes graphs of millions of vertices possible.
    """

    __slots__ = ("_g",)

    def __init__(
        self,
        n: int = 0,
        edges: Iterable[tuple[int, int]] | np.ndarray = (),
        storage: str = "auto",
    ):
        if isinstance(n, _core.Graph):
            self._g = n
            return
        if isinstance(edges, np.ndarray):
            arr = np.ascontiguousarray(edges, dtype="<u4").reshape(-1, 2)
            self._g = _core.Graph.from_edge_bytes(int(n), arr.tobytes(), storage)
        else:
            self._g = _core.Graph(int(n), [(int(u), int(v)) for u, v in edges], storage)

    @property
    def storage(self) -> str:
        """``"dense"`` (with an adjacency matrix) or ``"sparse"`` (neighbor lists only)."""
        return self._g.storage

    def with_storage(self, storage: str) -> Graph:
        """The same graph stored ``"dense"``, ``"sparse"`` or as ``"auto"`` chooses."""
        return Graph(self._g.with_storage(storage))

    # ---- construction and I/O

    @staticmethod
    def read(path: str | PathLike, format: str | None = None, index: int | None = None) -> Graph:
        """Reads a graph file. The format is inferred from the extension unless given:
        ``.g6`` graph6, ``.s6`` sparse6, ``.mtx`` Matrix Market, ``.edges``/``.csv`` edge list,
        ``.txt`` ``sub_search`` '-1'-terminated adjacency lists.

        graph6 and sparse6 files can hold many graphs, one per line; pick one with ``index``
        (from 0), or read them all with :func:`read_all`.
        """
        if index is not None:
            return _pick(read_all(path, format), index, str(path))
        return Graph(_core.Graph.read(str(path), format))

    @staticmethod
    def parse(text: str, format: str, index: int | None = None) -> Graph:
        """Parses a graph from text, e.g. ``Graph.parse("DQc", "graph6")``."""
        if index is not None:
            return _pick(parse_all(text, format), index, "the text")
        return Graph(_core.Graph.parse(text, format))

    @staticmethod
    def from_vectors(vectors, inner_products: Iterable[int]) -> Graph:
        """The graph on the rows of ``vectors`` (an integer array, one vector per row), with two
        joined when their inner product is in ``inner_products``.

        Sets of vectors with prescribed inner products are then cliques: the rows of a Hadamard
        matrix are pairwise orthogonal (``inner_products=[0]``), and equiangular lines given by
        vectors of equal length have inner products ``±c`` (``[-c, c]``). The inner products are
        computed in parallel in Rust, straight into the adjacency matrix, so graphs with hundreds of
        millions of edges take seconds and no more memory than the graph itself.

        >>> import numpy as np
        >>> g = Graph.from_vectors(np.array([[1, 1], [1, -1], [-1, 1]]), [0])
        >>> g.edge_list()
        [(0, 1), (0, 2)]
        """
        a = np.asarray(vectors)
        if a.ndim != 2:
            raise ValueError(f"vectors must be a 2-D array, one vector per row; got shape {a.shape}")
        if a.size and not np.issubdtype(a.dtype, np.integer):
            raise ValueError("vectors must have integer entries")
        if a.shape[1] == 0:
            raise ValueError("vectors must have at least one entry each")
        data = np.ascontiguousarray(a, dtype="<i8").tobytes()
        return Graph(_core.Graph.from_vector_bytes(data, int(a.shape[1]), [int(c) for c in inner_products]))

    @staticmethod
    def from_words(words, distances: Iterable[int]) -> Graph:
        """The graph on the rows of ``words`` (an array of 0s and 1s, one binary word of up to 64 bits
        per row), with two joined when their Hamming distance, the number of places in which they
        differ, is in ``distances``.

        A binary code of length ``n`` and minimum distance ``d`` is a clique when ``distances`` is
        ``range(d, n + 1)``, and an independent set when it is ``range(1, d)``. Each distance takes
        one exclusive or and a bit count, computed in parallel in Rust straight into the adjacency
        matrix. :func:`subgraphsearch.vectors.binary_words` makes the words.

        >>> g = Graph.from_words([[0, 0, 0], [1, 1, 0], [1, 1, 1]], [2, 3])
        >>> g.edge_list()
        [(0, 1), (0, 2)]
        """
        a = np.asarray(words)
        if a.ndim != 2:
            raise ValueError(f"words must be a 2-D array, one word per row; got shape {a.shape}")
        if a.shape[1] > 64:
            raise ValueError(f"words can have at most 64 bits, got {a.shape[1]}")
        if a.size and not np.isin(a, (0, 1)).all():
            raise ValueError("words must have entries 0 and 1")
        packed = (a.astype(np.uint64) << np.arange(a.shape[1], dtype=np.uint64)).sum(axis=1, dtype=np.uint64)
        data = np.ascontiguousarray(packed, dtype="<u8").tobytes()
        return Graph(_core.Graph.from_word_bytes(data, [int(d) for d in distances]))

    @staticmethod
    def point_graph(blocks: Iterable[Iterable[int]], k: int = 1, *, points: int | None = None) -> Graph:
        """The graph on the points of an incidence structure (for example a block design), in which
        two points are adjacent when exactly ``k`` of the ``blocks`` contain both.

        ``points`` is the number of points, by default one more than the largest listed.

        >>> fano = [(0, 1, 2), (0, 3, 4), (0, 5, 6), (1, 3, 5), (1, 4, 6), (2, 3, 6), (2, 4, 5)]
        >>> Graph.point_graph(fano).num_edges   # every two points share a line: K7
        21
        """
        return Graph(_core.incidence_graph(_blocks(blocks), int(k), False, points))

    @staticmethod
    def block_graph(blocks: Iterable[Iterable[int]], k: int = 1, *, points: int | None = None) -> Graph:
        """The graph on the ``blocks`` of an incidence structure, in which two blocks are adjacent
        when they share exactly ``k`` points.

        >>> pairs = [(i, j) for i in range(8) for j in range(i + 1, 8)]
        >>> t8 = Graph.block_graph(pairs)   # the triangular graph T(8)
        >>> t8.num_vertices, set(t8.degrees().tolist())
        (28, {12})
        """
        return Graph(_core.incidence_graph(_blocks(blocks), int(k), True, points))

    def dumps(self, format: str, highlight: Iterable[int] = ()) -> str:
        """Serializes the graph. ``highlight`` marks vertices in ``dot`` and ``graphml`` output."""
        return self._g.dumps(format, [int(v) for v in highlight])

    def write(self, path: str | PathLike, format: str | None = None, highlight: Iterable[int] = ()) -> None:
        """Writes the graph to a file (format inferred from the extension unless given)."""
        self._g.write(str(path), format, [int(v) for v in highlight])

    def to_graph6(self) -> str:
        """The graph6 string for this graph (no header or newline)."""
        return self.dumps("graph6").strip()

    # ---- basic properties

    @property
    def num_vertices(self) -> int:
        return self._g.num_vertices

    @property
    def num_edges(self) -> int:
        return self._g.num_edges

    n = num_vertices
    m = num_edges

    @property
    def density(self) -> float:
        """Edge density ``m / (n choose 2)``."""
        return self._g.density

    def __len__(self) -> int:
        return self.num_vertices

    def edges(self) -> np.ndarray:
        """Edges as an ``(m, 2)`` uint32 array with ``u < v``, sorted."""
        return np.frombuffer(self._g.edge_bytes(), dtype="<u4").reshape(-1, 2).copy()

    def edge_list(self) -> list[tuple[int, int]]:
        """Edges as a list of ``(u, v)`` tuples with ``u < v``."""
        return self._g.edges()

    def degrees(self) -> np.ndarray:
        return np.asarray(self._g.degrees(), dtype=np.int64)

    def neighbors(self, u: int) -> np.ndarray:
        return np.asarray(self._g.neighbors(int(u)), dtype=np.int64)

    def has_edge(self, u: int, v: int) -> bool:
        return self._g.has_edge(int(u), int(v))

    def components(self) -> tuple[np.ndarray, int]:
        """``(label per vertex, number of connected components)``, by breadth-first search."""
        labels, count = self._g.components()
        return np.asarray(labels, dtype=np.int64), count

    def induced_edge_count(self, vertices: Iterable[int]) -> int:
        """Number of edges among ``vertices``."""
        return self._g.induced_edge_count([int(v) for v in vertices])

    # ---- shapes: whether the graph is one; for a subgraph a search found, ask its induced graph,
    # e.g. g.induced(r.best.vertices).is_path()

    def is_connected(self) -> bool:
        """Whether the graph has one connected component (and at least one vertex)."""
        return self.n > 0 and self.components()[1] == 1

    def is_tree(self) -> bool:
        """Whether the graph is a tree: connected, with one edge fewer than vertices."""
        return self.is_connected() and self.m == self.n - 1

    def is_path(self) -> bool:
        """Whether the graph is a path: a tree with no vertex of degree above 2."""
        return self.is_tree() and int(self.degrees().max()) <= 2

    def is_cycle(self) -> bool:
        """Whether the graph is a cycle: connected, at least 3 vertices, every degree 2."""
        return self.n >= 3 and self.is_connected() and bool((self.degrees() == 2).all())

    def is_clique(self) -> bool:
        """Whether every pair of vertices is joined."""
        return self.m == self.n * (self.n - 1) // 2

    def is_independent(self) -> bool:
        """Whether no pair of vertices is joined: the vertices form an independent set."""
        return self.m == 0

    # ---- matrices

    def adjacency_matrix(self, dtype=np.int8) -> np.ndarray:
        """Dense ``n x n`` adjacency matrix."""
        a = np.zeros((self.n, self.n), dtype=dtype)
        e = self.edges()
        a[e[:, 0], e[:, 1]] = 1
        a[e[:, 1], e[:, 0]] = 1
        return a

    def laplacian(self, normalized: bool = False) -> np.ndarray:
        """Dense Laplacian ``L = D - A``, or ``I - D^-1/2 A D^-1/2`` if ``normalized``."""
        a = self.adjacency_matrix(dtype=np.float64)
        d = a.sum(axis=1)
        if not normalized:
            return np.diag(d) - a
        with np.errstate(divide="ignore"):
            s = np.where(d > 0, 1.0 / np.sqrt(d), 0.0)
        return np.diag((d > 0).astype(float)) - s[:, None] * a * s[None, :]

    # ---- operations (return new graphs)

    def complement(self) -> Graph:
        return Graph(self._g.complement())

    def induced(self, vertices: Sequence[int]) -> Graph:
        """The subgraph induced on ``vertices``; vertex ``i`` of the result is ``vertices[i]``."""
        return Graph(self._g.induced([int(v) for v in vertices]))

    def switch(self, vertices: Iterable[int]) -> Graph:
        """Seidel switching with respect to ``vertices``."""
        return Graph(self._g.switch([int(v) for v in vertices]))

    # ---- products: vertex (u, v) of a product of g and h is u * h.n + v

    def cartesian(self, other: Graph) -> Graph:
        """The Cartesian product: ``(u, v) ~ (u', v')`` when ``u = u'`` and ``v ~ v'``, or ``v = v'``
        and ``u ~ u'``. The rook's graph is ``K_n`` times ``K_n``, a hypercube a power of ``K_2``,
        a grid the product of two paths."""
        return Graph(self._g.product(other._g, "cartesian"))

    def tensor(self, other: Graph) -> Graph:
        """The tensor (direct, categorical) product: ``(u, v) ~ (u', v')`` when ``u ~ u'`` and
        ``v ~ v'``."""
        return Graph(self._g.product(other._g, "tensor"))

    def strong(self, other: Graph) -> Graph:
        """The strong product: the edges of the Cartesian and tensor products together. The king's
        graph is the strong product of two paths."""
        return Graph(self._g.product(other._g, "strong"))

    def lexicographic(self, other: Graph) -> Graph:
        """The lexicographic product: ``(u, v) ~ (u', v')`` when ``u ~ u'``, or ``u = u'`` and
        ``v ~ v'``. Each vertex becomes a copy of ``other``, and copies of adjacent vertices are joined
        completely."""
        return Graph(self._g.product(other._g, "lexicographic"))

    def replacement(self, other: Graph) -> Graph:
        """The replacement product of this ``d``-regular graph with a graph on ``d`` vertices: each
        vertex becomes a copy of ``other`` whose vertices stand for its ``d`` edges, and each edge
        joins the two copy vertices that stand for it. Each vertex's edges are numbered in the order of
        its neighbors."""
        return Graph(self._g.replacement(other._g))

    def zigzag(self, other: Graph) -> Graph:
        """The zig-zag product (Reingold, Vadhan and Wigderson) of this ``D``-regular graph with a
        regular graph on ``D`` vertices: on the vertices of the replacement product, a step within a
        copy of ``other``, a step along an edge of this graph, and another step within a copy. Its
        degree is the square of ``other``'s, and when both graphs are expanders so is the product, so
        repeating it builds large expanders of fixed degree."""
        return Graph(self._g.zigzag(other._g))

    def common_neighborhood(self, vertices: Iterable[int]) -> list[int]:
        """Vertices outside ``vertices`` adjacent to all of them."""
        return self._g.common_neighborhood([int(v) for v in vertices])

    def common_non_neighborhood(self, vertices: Iterable[int]) -> list[int]:
        """Vertices outside ``vertices`` adjacent to none of them."""
        return self._g.common_non_neighborhood([int(v) for v in vertices])

    # ---- search, layout, display

    def search(self, size: int, edges: int, **kwargs) -> SearchResult:
        """Shorthand for :func:`subgraphsearch.search` on this graph."""
        from ._search import search

        return search(self, size, edges, **kwargs)

    def layout(self, method: str = "spring", *, iterations: int = 150, seed: int = 1) -> np.ndarray:
        """Vertex positions in the unit square, as an ``(n, 2)`` array.

        ``method`` is ``"spring"`` (force-directed, computed in Rust), ``"spectral"`` (the
        Laplacian eigenvectors for the two smallest non-zero eigenvalues) or ``"circle"``.
        """
        if method == "spring":
            return np.asarray(self._g.spring_layout(iterations, seed), dtype=float).reshape(-1, 2)
        if method == "circle":
            t = 2 * np.pi * np.arange(self.n) / max(self.n, 1)
            return np.column_stack([0.5 + 0.45 * np.cos(t), 0.5 + 0.45 * np.sin(t)])
        if method == "spectral":
            if self.n < 3:
                return self.layout("circle")
            _, vecs = np.linalg.eigh(self.laplacian(normalized=True))
            xy = vecs[:, 1:3]
            lo, hi = xy.min(axis=0), xy.max(axis=0)
            span = (hi - lo).max() or 1.0
            return 0.5 + (xy - (lo + hi) / 2) / span
        raise ValueError(f"unknown layout method {method!r} (expected spring, spectral or circle)")

    def __repr__(self) -> str:
        return f"Graph(vertices={self.n}, edges={self.m}, density={self.density:.4f})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Graph) and self._g == other._g

    def __hash__(self) -> int:
        return hash(self._g)

    def _repr_html_(self) -> str:
        from ._html import graph_html

        return graph_html(self)


def _pick(graphs: list[Graph], index: int, source: str) -> Graph:
    if not -len(graphs) <= index < len(graphs):
        raise IndexError(f"index {index} is out of range: {source} holds {len(graphs)} graph(s)")
    return graphs[index]


def read(path: str | PathLike, format: str | None = None, index: int | None = None) -> Graph:
    """Reads a graph file; see :meth:`Graph.read`."""
    return Graph.read(path, format, index)


def read_all(path: str | PathLike, format: str | None = None) -> list[Graph]:
    """Reads every graph in a file. graph6 and sparse6 files hold one graph per line, as nauty's
    ``geng`` and collections such as House of Graphs produce them; other formats hold one."""
    return [Graph(g) for g in _core.Graph.read_all(str(path), format)]


def parse_all(text: str, format: str) -> list[Graph]:
    """Parses every graph in ``text``; see :func:`read_all`."""
    return [Graph(g) for g in _core.Graph.parse_all(text, format)]


def dumps_all(graphs: Iterable[Graph], format: str = "graph6") -> str:
    """Serializes several graphs, one per line. Only graph6 and sparse6 can hold more than one."""
    return _core.dumps_all([g._g for g in graphs], format)


def write_all(path: str | PathLike, graphs: Iterable[Graph], format: str | None = None) -> None:
    """Writes several graphs to one file (graph6 or sparse6; inferred from the extension unless
    given)."""
    if format is None:
        ext = str(path).rsplit(".", 1)[-1].lower()
        format = {"g6": "graph6", "graph6": "graph6", "s6": "sparse6", "sparse6": "sparse6"}.get(ext)
        if format is None:
            raise ValueError(f"cannot tell a multi-graph format from {path!r}; use a .g6 or .s6 file or pass format=")
    with open(path, "w", encoding="ascii") as f:
        f.write(dumps_all(graphs, format))


def generate(
    model: str, n: int, density: float | None = None, *, mean_degree: float | None = None, seed: int = 1, rng: str = "xoshiro"
) -> Graph:
    """A random graph.

    Parameters
    ----------
    model:
        ``"exponential"`` (Erdős–Rényi), ``"power"`` (ggen's model: each vertex joined to a fixed
        number of random later vertices) or ``"geometric"`` (random geometric graph in the unit
        square).
    n:
        Number of vertices.
    density:
        Target edge density between 0 and 1, in steps of 0.001.
    mean_degree:
        Instead of ``density``, for ``"exponential"``: the mean number of neighbors, so each pair is
        an edge with probability ``mean_degree / (n - 1)``. Any value from 0 to ``n - 1`` works, and
        the graph is generated in time proportional to its edges rather than to the pairs of
        vertices, which suits large sparse graphs. Needs ``rng="xoshiro"``.
    seed:
        Positive random seed.
    rng:
        ``"xoshiro"`` (default) or ``"legacy"``, which reproduces the original ``ggen``'s graphs exactly
        (``density`` is ``ggen``'s per-mille density divided by 1000).
    """
    if model not in MODELS:
        raise ValueError(f"unknown model {model!r} (expected one of {', '.join(MODELS)})")
    if seed <= 0:
        raise ValueError(f"seed must be a positive integer, got {seed}")
    if (density is None) == (mean_degree is None):
        raise ValueError("give exactly one of density and mean_degree")
    if mean_degree is not None:
        if model != "exponential" or rng != "xoshiro":
            raise ValueError('mean_degree needs model="exponential" and rng="xoshiro"')
        return Graph(_core.sparse_random_graph(int(n), float(mean_degree), int(seed)))
    permille = round(density * 1000)
    if not 0 <= permille <= 1000 or not math.isclose(permille, density * 1000, abs_tol=1e-6):
        raise ValueError(f"density must be between 0 and 1 in steps of 0.001, got {density}")
    return Graph(_core.generate_graph(model, int(n), permille, int(seed), rng))


def random_regular(n: int, degree: int, *, seed: int = 1) -> Graph:
    """A random ``degree``-regular graph on ``n`` vertices, close to uniform among them. With high
    probability it is an expander nearly as good as possible: its eigenvalues other than ``degree``
    are at most about ``2 sqrt(degree - 1)`` in absolute value, the Ramanujan bound."""
    if seed <= 0:
        raise ValueError(f"seed must be a positive integer, got {seed}")
    return Graph(_core.random_regular_graph(int(n), int(degree), int(seed)))


def hypercube(dimension: int) -> Graph:
    """The ``dimension``-dimensional hypercube: vertices ``0`` to ``2**dimension - 1``, joined when
    they differ in one bit. Up to 16 dimensions."""
    return Graph(_core.hypercube_graph(int(dimension)))


def grid(rows: int, cols: int) -> Graph:
    """The ``rows`` by ``cols`` grid: vertex ``r * cols + c`` is joined to the vertices beside it in
    its row and column."""
    return Graph(_core.grid_graph(int(rows), int(cols)))


class WeightedGraph:
    """An immutable undirected graph whose edges carry integer weights from 1 to 255, as searched
    by the original ``wsub_search``: the search target is then a total weight rather than an edge count.

    >>> w = WeightedGraph(3, [(0, 1, 2), (1, 2, 5)])
    >>> w.total_weight, w.weight(2, 1)
    (7, 5)
    """

    __slots__ = ("_g",)

    def __init__(self, n: int = 0, edges: Iterable[tuple[int, int, int]] | np.ndarray = ()):
        if isinstance(n, _core.WeightedGraph):
            self._g = n
            return
        self._g = _core.WeightedGraph(int(n), [(int(u), int(v), int(w)) for u, v, w in edges])

    @staticmethod
    def from_graph(graph: Graph) -> WeightedGraph:
        """Every edge of ``graph`` with weight 1."""
        return WeightedGraph(_core.WeightedGraph.from_graph(graph._g))

    @staticmethod
    def from_scores(scores, n: int | None = None, *, resolution: int = 255) -> tuple[WeightedGraph, float]:
        """A weighted graph from real-valued, non-negative scores between pairs of vertices, such as
        distances or similarities, and the factor they were scaled by.

        ``scores`` is a symmetric ``n x n`` matrix, or ``(u, v, score)`` triples with ``n`` given. Weights
        are integers from 1 to 255, so each score is multiplied by ``resolution / largest score`` and
        rounded: the largest becomes ``resolution`` (255 by default). A positive score too small to survive
        rounding keeps weight 1, and a score of 0 is no edge. Returns the graph and the factor, so a
        total weight ``t`` corresponds to scores totalling about ``t / factor``. The graph keeps the
        scores (8 bytes per pair of vertices), so :meth:`induced_score` gives exact totals, and
        :func:`subgraphsearch.densest` reports them and breaks ties in weight by them.

        >>> w, factor = WeightedGraph.from_scores([[0, 2.5, 0.01], [2.5, 0, 1.0], [0.01, 1.0, 0]])
        >>> w.weight(0, 1), w.weight(1, 2), w.weight(0, 2), factor
        (255, 102, 1, 102.0)
        >>> w.induced_score([0, 1, 2])
        3.51
        """
        if n is None:
            a = np.asarray(scores, dtype=float)
            if a.ndim != 2 or a.shape[0] != a.shape[1]:
                raise ValueError("scores must be a square matrix, or (u, v, score) triples with n given")
            if not np.allclose(a, a.T):
                raise ValueError("a score matrix must be symmetric")
            n = a.shape[0]
            u, v = np.triu_indices(n, 1)
            triples = np.column_stack([u, v, a[u, v]])
        else:
            triples = np.asarray(scores, dtype=float).reshape(-1, 3)
        data = np.ascontiguousarray(triples, dtype="<f8").tobytes()
        g, factor = _core.WeightedGraph.from_score_bytes(int(n), data, int(resolution))
        return WeightedGraph(g), factor

    @property
    def has_scores(self) -> bool:
        """Whether the graph was made from real-valued scores (:meth:`from_scores`), which it keeps."""
        return self._g.has_scores

    def induced_score(self, vertices: Iterable[int]) -> float | None:
        """The exact total score of the pairs among ``vertices``, for a graph made with
        :meth:`from_scores`; ``None`` for other graphs. :meth:`induced_weight` is its rounded,
        scaled counterpart."""
        return self._g.induced_score([int(v) for v in vertices])

    @staticmethod
    def read(path: str | PathLike, format: str | None = None) -> WeightedGraph:
        """Reads weights from an edge list's third column, a Matrix Market file's values, or
        weighted lists (``format="wlists"``); formats without weights give every edge weight 1."""
        return WeightedGraph(_core.WeightedGraph.read(str(path), format))

    @staticmethod
    def parse(text: str, format: str) -> WeightedGraph:
        return WeightedGraph(_core.WeightedGraph.parse(text, format))

    def dumps(self, format: str, highlight: Iterable[int] = ()) -> str:
        """Serializes with weights: ``edgelist``, ``mtx``, ``wlists``, ``dot`` or ``graphml``."""
        return self._g.dumps(format, [int(v) for v in highlight])

    def write(self, path: str | PathLike, format: str | None = None, highlight: Iterable[int] = ()) -> None:
        self._g.write(str(path), format, [int(v) for v in highlight])

    @property
    def num_vertices(self) -> int:
        return self._g.num_vertices

    @property
    def num_edges(self) -> int:
        return self._g.num_edges

    n = num_vertices
    m = num_edges

    @property
    def total_weight(self) -> int:
        return self._g.total_weight

    @property
    def structure(self) -> Graph:
        """The unweighted graph with the same edges."""
        return Graph(self._g.structure())

    @property
    def density(self) -> float:
        """Edge density of the underlying unweighted graph."""
        return self.structure.density

    def __len__(self) -> int:
        return self.num_vertices

    def edges(self) -> np.ndarray:
        """Edges as an ``(m, 3)`` array of ``(u, v, weight)`` with ``u < v``."""
        return np.asarray(self._g.edges(), dtype=np.int64).reshape(-1, 3)

    def edge_list(self) -> list[tuple[int, int, int]]:
        return self._g.edges()

    def weight(self, u: int, v: int) -> int:
        """The weight of ``{u, v}``, or 0 if it is not an edge."""
        return self._g.weight(int(u), int(v))

    def neighbors(self, u: int) -> np.ndarray:
        return np.asarray(self._g.neighbors(int(u)), dtype=np.int64)

    def degrees(self) -> np.ndarray:
        """Number of neighbors of each vertex."""
        return self.structure.degrees()

    def weighted_degrees(self) -> np.ndarray:
        """Total weight of the edges at each vertex."""
        e = self.edges()
        return np.bincount(e[:, 0], weights=e[:, 2], minlength=self.n).astype(np.int64) + np.bincount(
            e[:, 1], weights=e[:, 2], minlength=self.n
        ).astype(np.int64)

    def induced_weight(self, vertices: Iterable[int]) -> int:
        """Total weight of the edges among ``vertices``."""
        return self._g.induced_weight([int(v) for v in vertices])

    def weight_matrix(self, dtype=np.int16) -> np.ndarray:
        """Dense ``n x n`` matrix of weights (0 for non-edges)."""
        a = np.zeros((self.n, self.n), dtype=dtype)
        e = self.edges()
        a[e[:, 0], e[:, 1]] = e[:, 2]
        a[e[:, 1], e[:, 0]] = e[:, 2]
        return a

    def layout(self, method: str = "spring", **kwargs) -> np.ndarray:
        """Positions of the underlying unweighted graph; see :meth:`Graph.layout`."""
        return self.structure.layout(method, **kwargs)

    def search(self, size: int, weight: int, **kwargs):
        """Shorthand for :func:`subgraphsearch.search` on this graph, with a target total ``weight``."""
        from ._search import search

        return search(self, size, weight, **kwargs)

    def __repr__(self) -> str:
        return f"WeightedGraph(vertices={self.n}, edges={self.m}, total_weight={self.total_weight})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, WeightedGraph) and self._g == other._g

    __hash__ = None  # type: ignore[assignment]

    def _repr_html_(self) -> str:
        from ._html import weighted_graph_html

        return weighted_graph_html(self)


def generate_weighted(n: int, mean_weight: float, *, seed: int = 1, rng: str = "xoshiro") -> WeightedGraph:
    """A weighted random graph as the original ``wggen`` makes it: ``n (n - 1) / 2 * mean_weight`` times,
    a uniformly random pair of vertices has its weight increased by 1.

    ``mean_weight`` is the mean weight per vertex pair, in steps of 0.01 (``wggen``'s density
    divided by 100); it may exceed 1. ``rng="legacy"`` reproduces ``wggen``'s graphs exactly.
    """
    percent = round(mean_weight * 100)
    if percent < 0 or not math.isclose(percent, mean_weight * 100, abs_tol=1e-6):
        raise ValueError(f"mean_weight must be a non-negative multiple of 0.01, got {mean_weight}")
    if seed <= 0:
        raise ValueError(f"seed must be a positive integer, got {seed}")
    return WeightedGraph(_core.generate_weighted(int(n), percent, int(seed), rng))


def structure_of(graph) -> Graph:
    """The unweighted graph underlying ``graph`` (which may already be unweighted)."""
    return graph.structure if isinstance(graph, WeightedGraph) else graph


def _blocks(blocks: Iterable[Iterable[int]]) -> list[list[int]]:
    return [[int(p) for p in block] for block in blocks]
