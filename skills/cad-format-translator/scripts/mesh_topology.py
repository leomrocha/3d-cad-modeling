"""Vertex connectivity of indexed triangular meshes."""
from collections import defaultdict


def reachable(adjacency, start):
    seen = {start}
    pending = [start]
    while pending:
        for node in adjacency[pending.pop()]:
            if node not in seen:
                seen.add(node)
                pending.append(node)
    return seen


def noncycle_vertex_links(faces):
    """Return vertices whose incident triangles do not form one link cycle."""
    links = defaultdict(list)
    for a, b, c in faces:
        for vertex, x, y in ((a, b, c), (b, c, a), (c, a, b)):
            links[vertex].append((x, y))
    singular = set()
    for vertex, edges in links.items():
        link = defaultdict(set)
        for x, y in edges:
            link[x].add(y)
            link[y].add(x)
        if any(len(adjacent) != 2 for adjacent in link.values()) or len(reachable(link, edges[0][0])) != len(link):
            singular.add(vertex)
    return singular
