"""
agent_core/cognitive/semantic_graph.py
======================================
Cross-Domain Associative Knowledge Graph with Spreading Activation.

Scientific Foundations:
  - Spreading Activation Model of Semantic Processing (Collins & Loftus 1975)
  - ACT-R Cognitive Architecture Declarative Memory (Anderson 1993, 2007)
  - Small-World Semantic Networks in Cognitive Science (Steyvers & Tenenbaum 2005)
  - Graph Neural Representations & Concept Relational Inductive Biases (Battaglia et al. 2018)

Core Capabilities:
  - Connects isolated memories, entities, rules, and skills into an active directed graph.
  - Multi-relational edge types: CAUSES, PRECONDITION_FOR, DERIVED_FROM, ASSOCIATED_WITH, CONTRADICTS.
  - Spreading activation dynamics: Decayed energy propagation through relational links.
  - Cross-domain bridge discovery: Identifies hidden conceptual paths connecting seemingly disparate domains.
  - Fail-closed, pure Python, zero heavyweight external dependencies.
"""
from __future__ import annotations

import collections
import enum
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "can", "will", "into", "over", "under",
    "when", "where", "which", "who", "how", "all", "any", "each", "more", "most",
    "para", "com", "que", "uma", "por", "dos", "das", "nos", "nas", "como", "mais",
    "sem", "nao", "não", "sao", "são", "pelo", "pela", "sobre", "entre", "use", "using",
})
_CAUSAL_TOKENS = frozenset({"causes", "enables", "triggers", "produces", "yields", "drives", "prevents", "mitigates"})
_PRECOND_TOKENS = frozenset({"requires", "prerequisite", "precondition", "depends", "before", "must", "verify", "guardrail", "limit", "cap"})
_INHIBIT_TOKENS = frozenset({"never", "forbid", "forbidden", "prohibited", "contradicts", "block", "reject", "unsafe", "scam", "attack"})


class EdgeType(str, enum.Enum):
    CAUSES = "CAUSES"                     # Causal directed relation (A causes B)
    PRECONDITION_FOR = "PRECONDITION_FOR" # Prerequisite dependency (A required for B)
    DERIVED_FROM = "DERIVED_FROM"         # Provenance / generalization (B abstract of A)
    ASSOCIATED_WITH = "ASSOCIATED_WITH"   # Semantic affinity / co-occurrence
    CONTRADICTS = "CONTRADICTS"           # Epistemic contradiction / adversarial clash


@dataclass
class CognitiveNode:
    """A semantic node in the agent's associative network."""
    id: str
    label: str
    domain: str                           # e.g., 'solana', 'economics', 'security', 'founder'
    content: str
    tier: str = "SEMANTIC"                # WORKING, EPISODIC, SEMANTIC, PROCEDURAL
    base_activation: float = 0.5          # Prior activation / baseline salience [0.0, 1.0]
    current_activation: float = 0.5       # Dynamic energy under spreading activation
    access_count: int = 0
    last_accessed: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CognitiveEdge:
    """A directed, weighted semantic connection."""
    source_id: str
    target_id: str
    relation: EdgeType
    weight: float = 1.0                   # Strength of associative link [0.01, 2.0]
    confidence: float = 1.0               # Verification level of the edge
    created_at: float = field(default_factory=time.time)


class AssociativeKnowledgeGraph:
    """
    In-memory associative knowledge network.
    Coordinates spreading activation, associative recall, and cross-domain bridging.
    """

    def __init__(self, decay_rate: float = 0.65, activation_threshold: float = 0.25):
        self.decay_rate = decay_rate
        self.activation_threshold = activation_threshold
        self._nodes: Dict[str, CognitiveNode] = {}
        # Adjacency maps: source -> list of outgoing edges
        self._out_edges: Dict[str, List[CognitiveEdge]] = collections.defaultdict(list)
        # Inverted index: target -> list of incoming edges
        self._in_edges: Dict[str, List[CognitiveEdge]] = collections.defaultdict(list)

    def add_node(
        self,
        node_id: str,
        label: str,
        domain: str,
        content: str,
        tier: str = "SEMANTIC",
        base_activation: float = 0.5,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> CognitiveNode:
        """Add or update a concept node."""
        node = CognitiveNode(
            id=node_id,
            label=label,
            domain=domain,
            content=content,
            tier=tier,
            base_activation=max(0.01, min(1.0, base_activation)),
            current_activation=max(0.01, min(1.0, base_activation)),
            metadata=metadata or {},
        )
        self._nodes[node_id] = node
        return node

    def add_edge(
        self,
        source_id: str,
        target_id: str,
        relation: EdgeType,
        weight: float = 1.0,
        confidence: float = 1.0,
    ) -> Optional[CognitiveEdge]:
        """Connect two conceptual nodes."""
        if source_id not in self._nodes or target_id not in self._nodes:
            return None

        # Check existing to update weight rather than duplicate
        for existing in self._out_edges[source_id]:
            if existing.target_id == target_id and existing.relation == relation:
                existing.weight = max(0.01, min(2.0, weight))
                existing.confidence = max(0.01, min(1.0, confidence))
                return existing

        edge = CognitiveEdge(
            source_id=source_id,
            target_id=target_id,
            relation=relation,
            weight=max(0.01, min(2.0, weight)),
            confidence=max(0.01, min(1.0, confidence)),
        )
        self._out_edges[source_id].append(edge)
        self._in_edges[target_id].append(edge)
        return edge

    def spread_activation(
        self,
        initial_sources: List[Tuple[str, float]],
        max_hops: int = 3,
        retention_rate: float = 0.85,
    ) -> Dict[str, float]:
        """
        Runs the ACT-R Spreading Activation algorithm.
        Energy injected at source nodes propagates through edges with geometric attenuation.
        Returns mapping of node_id -> final activation level.
        """
        # Reset activations to decayed base levels
        for n in self._nodes.values():
            n.current_activation = n.base_activation * 0.1

        # Current wave of energy: node_id -> injected energy
        energy_queue: Dict[str, float] = {}
        for nid, val in initial_sources:
            if nid in self._nodes:
                self._nodes[nid].current_activation = max(self._nodes[nid].current_activation, val)
                self._nodes[nid].access_count += 1
                self._nodes[nid].last_accessed = time.time()
                energy_queue[nid] = val

        visited_hops: Dict[str, int] = {nid: 0 for nid in energy_queue}

        for hop in range(1, max_hops + 1):
            next_wave: Dict[str, float] = collections.defaultdict(float)
            for current_id, current_energy in energy_queue.items():
                if current_energy < 0.05:
                    continue

                for edge in self._out_edges.get(current_id, []):
                    # CONTRADICTS edges inhibit rather than excite
                    if edge.relation == EdgeType.CONTRADICTS:
                        transmitted = -0.5 * current_energy * edge.weight * self.decay_rate
                    else:
                        transmitted = current_energy * edge.weight * edge.confidence * self.decay_rate

                    target_id = edge.target_id
                    next_wave[target_id] += transmitted
                    visited_hops[target_id] = min(visited_hops.get(target_id, hop), hop)

            # Apply attenuation and update node states
            energy_queue = {}
            for target_id, incoming in next_wave.items():
                if target_id in self._nodes:
                    node = self._nodes[target_id]
                    updated = (node.current_activation * retention_rate) + incoming
                    node.current_activation = max(0.0, min(1.0, updated))
                    if node.current_activation >= self.activation_threshold:
                        energy_queue[target_id] = node.current_activation

        return {nid: round(node.current_activation, 4) for nid, node in self._nodes.items() if node.current_activation > 0.05}

    def find_cross_domain_bridges(self, domain_a: str, domain_b: str, max_depth: int = 4) -> List[List[Dict[str, Any]]]:
        """
        Discovers paths connecting concepts from domain_a to domain_b.
        Enables cross-domain analogy and synthesis (e.g., applying thermodynamics to tokenomics).
        """
        nodes_a = [n for n in self._nodes.values() if n.domain == domain_a]
        nodes_b = {n.id for n in self._nodes.values() if n.domain == domain_b}

        if not nodes_a or not nodes_b:
            return []

        paths_found: List[List[Dict[str, Any]]] = []

        # BFS for multi-hop paths
        for start_node in nodes_a:
            queue: collections.deque = collections.deque([([start_node.id], [None])])
            seen: Set[str] = {start_node.id}

            while queue:
                current_path, edge_path = queue.popleft()
                if len(current_path) > max_depth:
                    continue

                curr_id = current_path[-1]
                if curr_id in nodes_b and len(current_path) > 1:
                    # Construct readable path
                    formatted_path = []
                    for i, nid in enumerate(current_path):
                        n = self._nodes[nid]
                        e = edge_path[i]
                        formatted_path.append({
                            "id": n.id,
                            "label": n.label,
                            "domain": n.domain,
                            "relation_via": e.relation.value if e else "ROOT",
                        })
                    paths_found.append(formatted_path)
                    if len(paths_found) >= 5:
                        return paths_found
                    continue

                for edge in self._out_edges.get(curr_id, []):
                    if edge.target_id not in seen:
                        seen.add(edge.target_id)
                        queue.append((
                            current_path + [edge.target_id],
                            edge_path + [edge],
                        ))

        return paths_found

    def _tokenize(self, text: str) -> List[str]:
        return [t for t in _TOKEN_RE.findall((text or "").lower()) if t not in _STOPWORDS]

    def _compute_tfidf_vectors(self) -> Tuple[Dict[str, Dict[str, float]], Dict[str, float]]:
        """Computes normalized sparse TF-IDF vectors for all nodes (pure Python, <15ms for 200 nodes)."""
        n_docs = max(1, len(self._nodes))
        doc_tf: Dict[str, Dict[str, int]] = {}
        df: Dict[str, int] = collections.defaultdict(int)

        for nid, node in self._nodes.items():
            # Domain and label carry 2x weight for semantic precision
            tokens = (
                self._tokenize(node.domain.replace("_", " ")) * 2
                + self._tokenize(node.label) * 2
                + self._tokenize(node.content)
            )
            counts = collections.Counter(tokens)
            doc_tf[nid] = counts
            for tok in counts:
                df[tok] += 1

        idf: Dict[str, float] = {
            tok: math.log((n_docs + 1.0) / (freq + 1.0)) + 1.0
            for tok, freq in df.items()
        }

        vectors: Dict[str, Dict[str, float]] = {}
        for nid, counts in doc_tf.items():
            vec: Dict[str, float] = {}
            norm_sq = 0.0
            for tok, cnt in counts.items():
                w = (1.0 + math.log(cnt)) * idf[tok]
                vec[tok] = w
                norm_sq += w * w
            norm = math.sqrt(norm_sq) or 1.0
            vectors[nid] = {tok: w / norm for tok, w in vec.items()}

        return vectors, idf

    def build_semantic_topology(
        self,
        top_k_neighbors: int = 3,
        min_similarity: float = 0.14,
    ) -> Dict[str, Any]:
        """
        Automatically connects nodes via sparse TF-IDF cosine similarity + causal/precondition/inhibitory
        relation detection, transforming a flat hub-and-spoke memory store into a true small-world
        associative semantic network with cross-domain bridges.
        """
        if len(self._nodes) < 2:
            return {"edges_added": 0, "cross_domain_edges": 0, "nodes_indexed": len(self._nodes)}

        vectors, _ = self._compute_tfidf_vectors()
        # Inverted index: token -> list of (node_id, weight) for fast sparse dot products
        inv_index: Dict[str, List[Tuple[str, float]]] = collections.defaultdict(list)
        for nid, vec in vectors.items():
            for tok, w in vec.items():
                inv_index[tok].append((nid, w))

        edges_added = 0
        cross_domain_edges = 0
        causal_edges = 0

        for src_id, src_vec in vectors.items():
            src_node = self._nodes[src_id]
            src_tokens = set(src_vec.keys())
            scores: Dict[str, float] = collections.defaultdict(float)

            for tok, w_src in src_vec.items():
                for dst_id, w_dst in inv_index[tok]:
                    if dst_id != src_id:
                        scores[dst_id] += w_src * w_dst

            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            linked = 0
            for dst_id, sim in ranked:
                if sim < min_similarity or linked >= top_k_neighbors:
                    break
                dst_node = self._nodes[dst_id]
                dst_tokens = set(vectors[dst_id].keys())

                # Infer edge relation from causal / precondition / inhibitory markers
                if (src_tokens & _INHIBIT_TOKENS) and not (dst_tokens & _INHIBIT_TOKENS) and sim >= 0.22:
                    rel = EdgeType.CONTRADICTS
                    causal_edges += 1
                elif (src_tokens & _PRECOND_TOKENS) and sim >= 0.18:
                    rel = EdgeType.PRECONDITION_FOR
                    causal_edges += 1
                elif (src_tokens & _CAUSAL_TOKENS) and sim >= 0.18:
                    rel = EdgeType.CAUSES
                    causal_edges += 1
                else:
                    rel = EdgeType.ASSOCIATED_WITH

                weight = max(0.35, min(1.6, 0.45 + sim * 1.4))
                self.add_edge(src_id, dst_id, rel, weight=weight, confidence=min(0.95, 0.55 + sim))
                edges_added += 1
                linked += 1
                if src_node.domain != dst_node.domain:
                    cross_domain_edges += 1

        return {
            "nodes_indexed": len(self._nodes),
            "edges_added": edges_added,
            "cross_domain_edges": cross_domain_edges,
            "causal_edges": causal_edges,
        }

    def semantic_query(
        self,
        query_text: str,
        max_hops: int = 2,
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        """
        Natural-language associative recall:
        1. Matches query_text against indexed nodes via TF-IDF cosine similarity.
        2. Injects activation energy into top-3 matching seed concepts.
        3. Runs multi-hop ACT-R spreading activation across the semantic topology.
        4. Returns top-K activated concepts (direct seeds + multi-hop associative recalls).
        """
        if not self._nodes or not (query_text or "").strip():
            return []

        vectors, idf = self._compute_tfidf_vectors()
        q_tokens = self._tokenize(query_text)
        if not q_tokens:
            return []

        q_counts = collections.Counter(q_tokens)
        q_vec: Dict[str, float] = {}
        norm_sq = 0.0
        for tok, cnt in q_counts.items():
            if tok in idf:
                w = (1.0 + math.log(cnt)) * idf[tok]
                q_vec[tok] = w
                norm_sq += w * w
        q_norm = math.sqrt(norm_sq) or 1.0
        q_vec = {tok: w / q_norm for tok, w in q_vec.items()}

        seed_scores: List[Tuple[str, float]] = []
        for nid, n_vec in vectors.items():
            dot = sum(w * n_vec.get(tok, 0.0) for tok, w in q_vec.items())
            if dot > 0.04:
                seed_scores.append((nid, dot))

        seed_scores.sort(key=lambda kv: kv[1], reverse=True)
        top_seeds = seed_scores[:3]
        if not top_seeds:
            return []

        seed_ids = {nid for nid, _ in top_seeds}
        initial_energy = [(nid, min(1.0, 0.55 + sim * 0.75)) for nid, sim in top_seeds]
        activations = self.spread_activation(initial_energy, max_hops=max_hops)

        ranked = sorted(activations.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
        results: List[Dict[str, Any]] = []
        for nid, act in ranked:
            n = self._nodes[nid]
            results.append({
                "id": n.id,
                "label": n.label,
                "domain": n.domain,
                "activation": round(act, 4),
                "match_type": "direct_seed" if nid in seed_ids else "associative_hop",
                "snippet": (n.content or "")[:180],
            })
        return results

    def get_most_salient_concepts(self, top_k: int = 10) -> List[Dict[str, Any]]:
        """Returns currently most active concepts across the entire memory graph."""
        sorted_nodes = sorted(self._nodes.values(), key=lambda n: n.current_activation, reverse=True)
        return [
            {
                "id": n.id,
                "label": n.label,
                "domain": n.domain,
                "tier": n.tier,
                "activation": round(n.current_activation, 4),
                "in_degree": len(self._in_edges[n.id]),
                "out_degree": len(self._out_edges[n.id]),
            }
            for n in sorted_nodes[:top_k]
        ]

    def graph_statistics(self) -> Dict[str, Any]:
        """Graph density, clustering, and tier distribution."""
        tiers: Dict[str, int] = collections.defaultdict(int)
        domains: Dict[str, int] = collections.defaultdict(int)
        for n in self._nodes.values():
            tiers[n.tier] += 1
            domains[n.domain] += 1

        total_edges = sum(len(e) for e in self._out_edges.values())
        return {
            "total_nodes": len(self._nodes),
            "total_edges": total_edges,
            "density": round(total_edges / max(1, len(self._nodes) * (len(self._nodes) - 1)), 6) if len(self._nodes) > 1 else 0.0,
            "tier_distribution": dict(tiers),
            "domain_distribution": dict(domains),
        }

