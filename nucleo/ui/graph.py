"""Modelos y layout para JarvisGraphView."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, Optional


class GraphViewMode(str, Enum):
    SYSTEM = "system"
    MEMORY = "memory"
    CONTEXT = "context"
    ALL = "all"


class GraphNodeState(str, Enum):
    IDLE = "idle"
    ACTIVE = "active"
    WARNING = "warning"
    ERROR = "error"
    COMPLETED = "completed"
    DIMMED = "dimmed"


@dataclass
class GraphNode:
    id: str
    label: str
    kind: str = "system"
    cluster: str = "system"
    state: GraphNodeState = GraphNodeState.IDLE
    importance: float = 0.5
    x: float = 0.0
    y: float = 0.0
    pinned: bool = False
    visible: bool = True
    metadata: dict = field(default_factory=dict)
    last_active: float = 0.0


@dataclass
class GraphEdge:
    source: str
    target: str
    label: str = ""
    kind: str = "data_flow"
    state: GraphNodeState = GraphNodeState.IDLE
    weight: float = 1.0
    visible: bool = True
    metadata: dict = field(default_factory=dict)
    last_pulse: float = 0.0


class GraphModel:
    """Modelo independiente del renderer para system/memory/context graph."""

    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: list[GraphEdge] = []
        self.selected_node_id: Optional[str] = None
        self.filters: set[str] = set()

    def add_node(self, node: GraphNode) -> GraphNode:
        self.nodes[node.id] = node
        return node

    def add_edge(self, edge: GraphEdge) -> GraphEdge:
        if edge.source not in self.nodes or edge.target not in self.nodes:
            raise ValueError(f"edge_missing_node:{edge.source}->{edge.target}")
        self.edges.append(edge)
        return edge

    def update_node_state(self, node_id: str, state: str | GraphNodeState, *, pulse: bool = True) -> None:
        node = self.nodes.get(node_id)
        if not node:
            return
        node.state = GraphNodeState(state)
        if pulse:
            node.last_active = time.time()

    def pulse_edge(self, source: str, target: str, state: str | GraphNodeState = GraphNodeState.ACTIVE) -> None:
        for edge in self.edges:
            if edge.source == source and edge.target == target:
                edge.state = GraphNodeState(state)
                edge.last_pulse = time.time()

    def select_node(self, node_id: Optional[str]) -> Optional[GraphNode]:
        if node_id is not None and node_id not in self.nodes:
            return None
        self.selected_node_id = node_id
        return self.nodes.get(node_id) if node_id else None

    def neighborhood(self, node_id: str) -> set[str]:
        related = {node_id}
        for edge in self.edges:
            if edge.source == node_id:
                related.add(edge.target)
            if edge.target == node_id:
                related.add(edge.source)
        return related

    def search(self, query: str) -> list[GraphNode]:
        q = query.strip().lower()
        if not q:
            return []
        results = [
            node for node in self.nodes.values()
            if q in node.label.lower() or q in node.id.lower() or q in node.kind.lower() or q in node.cluster.lower()
        ]
        return sorted(results, key=lambda n: (-n.importance, n.label))

    def apply_filters(self, filters: Iterable[str]) -> None:
        self.filters = {f.lower() for f in filters}
        if not self.filters:
            for node in self.nodes.values():
                node.visible = True
            for edge in self.edges:
                edge.visible = True
            return
        for node in self.nodes.values():
            node.visible = node.kind.lower() in self.filters or node.cluster.lower() in self.filters
        for edge in self.edges:
            edge.visible = bool(self.nodes[edge.source].visible and self.nodes[edge.target].visible)

    def snapshot(self, *, zoom: float = 1.0) -> dict:
        return {
            "nodes": [
                {**node.__dict__, "state": node.state.value, "show_label": _show_label(node, zoom)}
                for node in self.nodes.values() if node.visible
            ],
            "edges": [
                {**edge.__dict__, "state": edge.state.value}
                for edge in self.edges if edge.visible
            ],
            "selected_node_id": self.selected_node_id,
            "filters": sorted(self.filters),
        }


    @classmethod
    def memory_graph(cls, relations: Iterable[dict]) -> "GraphModel":
        """Construye Memory Graph sólo desde relaciones reales suministradas."""
        model = cls()
        for rel in relations:
            source = str(rel.get("source") or "").strip()
            target = str(rel.get("target") or "").strip()
            if not source or not target:
                continue
            source_id = _slug(f"memory:{source}")
            target_id = _slug(f"memory:{target}")
            model.nodes.setdefault(source_id, GraphNode(source_id, source, kind=str(rel.get("source_kind", "memory")), cluster="memory", importance=0.65))
            model.nodes.setdefault(target_id, GraphNode(target_id, target, kind=str(rel.get("target_kind", "memory")), cluster="memory", importance=0.55))
            model.edges.append(GraphEdge(source_id, target_id, label=str(rel.get("relation", "related")), kind="memory_relation"))
        return model

    @classmethod
    def context_graph(cls, context: dict) -> "GraphModel":
        """Construye un grafo pequeño del contexto actual observable."""
        model = cls()
        root_label = str(context.get("current_task") or "Current Task")
        model.add_node(GraphNode("context:current_task", root_label, kind="context", cluster="context", importance=0.9))
        optional = [
            ("active_application", "Application"),
            ("current_intent", "Intent"),
            ("conversation", "Conversation"),
        ]
        for key, label in optional:
            value = context.get(key)
            if not value:
                continue
            node_id = f"context:{key}"
            model.add_node(GraphNode(node_id, str(value), kind="context", cluster="context", importance=0.7, metadata={"label": label}))
            model.add_edge(GraphEdge("context:current_task", node_id, label=label, kind="context_link"))
        for item in context.get("memory", []) or []:
            node_id = _slug(f"memory:{item}")
            model.add_node(GraphNode(node_id, str(item), kind="memory", cluster="memory", importance=0.55))
            model.add_edge(GraphEdge(node_id, "context:current_task", label="used_by", kind="context_memory"))
        return model

    @classmethod
    def system_graph(cls) -> "GraphModel":
        model = cls()
        for node_id, label, cluster in [
            ("microphone", "Microphone", "audio"),
            ("audio_engine", "AudioEngine", "audio"),
            ("ring_buffer", "RingBuffer", "audio"),
            ("vad", "VAD", "audio"),
            ("wake", "Wake", "audio"),
            ("stt", "STT", "cognition"),
            ("reasoning", "Reasoning", "cognition"),
            ("llm", "LLM", "cognition"),
            ("memory", "Memory", "memory"),
            ("actions", "Actions", "tools"),
            ("desktop", "Desktop", "tools"),
            ("tts", "TTS", "output"),
            ("ui", "UI", "output"),
            ("network", "Network", "system"),
            ("gpu", "GPU", "system"),
        ]:
            model.add_node(GraphNode(node_id, label, kind="system", cluster=cluster, importance=0.7))
        for source, target in [
            ("microphone", "audio_engine"), ("audio_engine", "ring_buffer"),
            ("ring_buffer", "vad"), ("vad", "wake"), ("wake", "stt"),
            ("stt", "reasoning"), ("reasoning", "llm"), ("reasoning", "memory"),
            ("memory", "reasoning"), ("reasoning", "actions"), ("actions", "desktop"),
            ("reasoning", "tts"), ("tts", "ui"), ("ui", "reasoning"),
        ]:
            model.add_edge(GraphEdge(source, target))
        return model


class GraphLayoutEngine:
    """Layout portable sin dependencias externas."""

    def layout(self, model: GraphModel, mode: str = "system_flow", *, width: float = 1.0, height: float = 1.0, iterations: int = 80) -> GraphModel:
        if mode == "radial":
            return self.radial(model, width=width, height=height)
        if mode == "force":
            return self.force(model, width=width, height=height, iterations=iterations)
        return self.system_flow(model, width=width, height=height)

    def system_flow(self, model: GraphModel, *, width: float = 1.0, height: float = 1.0) -> GraphModel:
        columns = {
            "audio": 0.12,
            "cognition": 0.42,
            "memory": 0.62,
            "tools": 0.76,
            "output": 0.90,
            "system": 0.55,
        }
        clusters: dict[str, list[GraphNode]] = {}
        for node in model.nodes.values():
            clusters.setdefault(node.cluster, []).append(node)
        for cluster, nodes in clusters.items():
            x = columns.get(cluster, 0.5) * width
            count = max(1, len(nodes))
            for index, node in enumerate(sorted(nodes, key=lambda n: n.label)):
                if node.pinned:
                    continue
                node.x = x
                node.y = ((index + 1) / (count + 1)) * height
        return model

    def radial(self, model: GraphModel, *, width: float = 1.0, height: float = 1.0) -> GraphModel:
        visible = [node for node in model.nodes.values() if node.visible]
        radius = min(width, height) * 0.38
        cx, cy = width * 0.5, height * 0.5
        for index, node in enumerate(visible):
            if node.pinned:
                continue
            angle = 2 * math.pi * index / max(1, len(visible))
            node.x = cx + math.cos(angle) * radius
            node.y = cy + math.sin(angle) * radius
        return model

    def force(self, model: GraphModel, *, width: float = 1.0, height: float = 1.0, iterations: int = 80) -> GraphModel:
        nodes = [n for n in model.nodes.values() if n.visible]
        if not nodes:
            return model
        self.radial(model, width=width, height=height)
        area = max(1e-6, width * height)
        k = math.sqrt(area / len(nodes))
        for _ in range(max(1, int(iterations))):
            disp = {n.id: [0.0, 0.0] for n in nodes}
            for i, a in enumerate(nodes):
                for b in nodes[i + 1:]:
                    dx, dy = a.x - b.x, a.y - b.y
                    dist = math.hypot(dx, dy) or 1e-6
                    force = (k * k) / dist
                    ux, uy = dx / dist, dy / dist
                    disp[a.id][0] += ux * force
                    disp[a.id][1] += uy * force
                    disp[b.id][0] -= ux * force
                    disp[b.id][1] -= uy * force
            for edge in model.edges:
                if not edge.visible:
                    continue
                a, b = model.nodes[edge.source], model.nodes[edge.target]
                dx, dy = a.x - b.x, a.y - b.y
                dist = math.hypot(dx, dy) or 1e-6
                force = (dist * dist) / k
                ux, uy = dx / dist, dy / dist
                disp[a.id][0] -= ux * force
                disp[a.id][1] -= uy * force
                disp[b.id][0] += ux * force
                disp[b.id][1] += uy * force
            for node in nodes:
                if node.pinned:
                    continue
                node.x = min(width, max(0.0, node.x + disp[node.id][0] * 0.01))
                node.y = min(height, max(0.0, node.y + disp[node.id][1] * 0.01))
        return model


class JarvisGraphController:
    """Aplica eventos observables al grafo sin inundar la UI por frame."""

    EVENT_TO_NODE = {
        "jarvis.audio_level": "microphone",
        "jarvis.microphone_active": "microphone",
        "jarvis.microphone_idle": "microphone",
        "voice.started": "vad",
        "voice.ended": "vad",
        "wake.detected": "wake",
        "wake.listening": "wake",
        "jarvis.procesando": "stt",
        "jarvis.intencion": "reasoning",
        "jarvis.ejecutando": "actions",
        "jarvis.exito": "actions",
        "jarvis.error": "ui",
        "jarvis.voice.started": "tts",
        "jarvis.voice.finished": "tts",
        "memory.retrieved": "memory",
    }

    def __init__(self, model: Optional[GraphModel] = None) -> None:
        self.model = model or GraphModel.system_graph()

    def handle_event(self, event_name: str, data: Optional[dict] = None) -> None:
        node_id = self.EVENT_TO_NODE.get(event_name)
        if not node_id:
            return
        state = GraphNodeState.ERROR if "error" in event_name else GraphNodeState.ACTIVE
        if event_name.endswith("finished") or event_name.endswith("ended") or event_name == "jarvis.exito":
            state = GraphNodeState.COMPLETED
        if event_name == "jarvis.microphone_idle":
            state = GraphNodeState.IDLE
        self.model.update_node_state(node_id, state)
        self._pulse_related_edges(node_id)

    def _pulse_related_edges(self, node_id: str) -> None:
        for edge in self.model.edges:
            if edge.source == node_id or edge.target == node_id:
                edge.state = GraphNodeState.ACTIVE
                edge.last_pulse = time.time()


def _show_label(node: GraphNode, zoom: float) -> bool:
    if zoom >= 1.0:
        return True
    if zoom >= 0.55 and node.importance >= 0.6:
        return True
    return False


def _slug(value: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else ":" for ch in value).strip(":")
