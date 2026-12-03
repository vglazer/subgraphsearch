//! Dense and sparse storage give the same searches: every kind of search, on the same graph stored
//! both ways, must return identical experiments (vertices, conflicts, moves and traces).

use subgraphsearch_core::{Graph, Regular, RngKind, SearchParams, Storage, search};

/// G(n, p) from a fixed xorshift stream, so the test needs no generator from the crate.
fn random_graph(n: usize, p: f64, seed: u64, storage: Storage) -> Graph {
    let mut state = seed.max(1);
    let mut next = move || {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        (state >> 11) as f64 / (1u64 << 53) as f64
    };
    let mut edges = Vec::new();
    for u in 0..n {
        for v in u + 1..n {
            if next() < p {
                edges.push((u, v));
            }
        }
    }
    Graph::from_edges_with_storage(n, edges, storage).unwrap()
}

fn both(n: usize, p: f64, seed: u64) -> (Graph, Graph) {
    let dense = random_graph(n, p, seed, Storage::Dense);
    let sparse = random_graph(n, p, seed, Storage::Sparse);
    assert!(dense.is_dense() && !sparse.is_dense());
    assert_eq!(dense, sparse);
    (dense, sparse)
}

fn base(size: usize, edges: i64) -> SearchParams {
    let mut p = SearchParams::new(size, edges);
    p.experiments = 6;
    p.max_moves = 1500;
    p.div_freq = 150;
    p.record_trace = true;
    p
}

/// Runs `params` on both graphs and compares every experiment; returns the successes.
fn same(dense: &Graph, sparse: &Graph, params: &SearchParams, what: &str) -> usize {
    let a = search(dense, params).unwrap();
    let b = search(sparse, params).unwrap();
    assert_eq!(
        a.experiments, b.experiments,
        "{what}: dense and sparse differ"
    );
    a.successes()
}

#[test]
fn edges_and_queries_agree() {
    let (dense, sparse) = both(300, 0.05, 7);
    assert_eq!(dense.num_edges(), sparse.num_edges());
    for u in (0..300).step_by(7) {
        for v in 0..300 {
            assert_eq!(dense.has_edge(u, v), sparse.has_edge(u, v), "({u}, {v})");
        }
    }
    assert_eq!(sparse.with_storage(Storage::Dense), dense);
    assert!(sparse.with_storage(Storage::Dense).is_dense());
    assert!(!dense.with_storage(Storage::Sparse).is_dense());
}

#[test]
fn counting_searches_agree() {
    let (dense, sparse) = both(200, 0.15, 11);
    let mut total = 0;
    for rng in [RngKind::Xoshiro, RngKind::Legacy] {
        let mut p = base(20, 30);
        p.rng = rng;
        total += same(&dense, &sparse, &p, &format!("edges, {rng:?}"));
        let mut q = p.clone();
        q.aspiration = true;
        total += same(&dense, &sparse, &q, "aspiration");
        let mut q = p.clone();
        q.full_aspiration = true;
        q.tabu_tenure = 3;
        same(&dense, &sparse, &q, "full aspiration, tenure 3");
        let mut q = p.clone();
        q.connected = true;
        same(&dense, &sparse, &q, "connected");
        let mut q = p.clone();
        q.fixed = vec![3, 50, 120];
        same(&dense, &sparse, &q, "fixed vertices");
        let mut q = base(6, 15);
        q.rng = rng;
        same(&dense, &sparse, &q, "cliques");
    }
    let (dense, sparse) = both(300, 0.02, 5);
    same(&dense, &sparse, &base(25, 0), "independent sets");
    assert!(
        total > 0,
        "no search succeeded: the comparison would be weak"
    );
}

#[test]
fn degree_searches_agree() {
    let (dense, sparse) = both(250, 0.03, 13);
    let mut total = 0;
    for rng in [RngKind::Xoshiro, RngKind::Legacy] {
        for two_phase in [false, true] {
            let mut p = base(10, 0);
            p.rng = rng;
            p.regular = Some(Regular {
                degree: 2,
                two_phase,
            });
            total += same(
                &dense,
                &sparse,
                &p,
                &format!("2-regular, two-phase {two_phase}, {rng:?}"),
            );
            p.connected = true;
            same(&dense, &sparse, &p, "induced cycles");
        }
        let mut p = base(8, 0);
        p.rng = rng;
        p.path = true;
        total += same(&dense, &sparse, &p, &format!("induced paths, {rng:?}"));
        p.endpoints = Some([0, 1]);
        same(&dense, &sparse, &p, "paths between given ends");
    }
    assert!(
        total > 0,
        "no search succeeded: the comparison would be weak"
    );
}

#[test]
fn auto_storage_and_large_complements() {
    use subgraphsearch_core::ops::try_complement;
    assert!(Graph::empty(1000).is_dense());
    let large = Graph::empty(100_000);
    assert!(
        !large.is_dense(),
        "100,000 vertices are past the 1 GiB matrix limit"
    );
    // its complement would have about 5e9 edges: refused at once, not built
    assert!(try_complement(&large).is_err());
    assert_eq!(try_complement(&Graph::empty(5)).unwrap().num_edges(), 10);
}
