import heapq

import numpy as np
import shapely

from .exposure import _hits
from .prepare import metres_per_unit

M_PER_MILE = 1609.344
SNAP_M = 0.5 * M_PER_MILE
STREAM_FTYPES = {"460", "558", "336", "STREAMRIVER", "ARTIFICIALPATH", "CANALDITCH"}


def stream_crossings(roads, streams, span_ft=200.0):
    if streams is None or len(streams) == 0 or len(roads) == 0:
        return None
    cols = {c.upper(): c for c in streams.columns}
    if "FTYPE" in cols:
        ftype = (
            streams[cols["FTYPE"]]
            .astype(str)
            .str.split(".")
            .str[0]
            .str.upper()
            .str.replace(r"[^A-Z0-9]", "", regex=True)
        )
        streams = streams[ftype.isin(STREAM_FTYPES) | ftype.isin(["", "NONE", "NAN"])]
    if len(streams) == 0:
        return None
    tree = shapely.STRtree(streams.geometry.values)
    r_i, s_i = tree.query(roads.geometry.values, predicate="intersects")
    if len(r_i) == 0:
        return None
    pts = shapely.intersection(roads.geometry.values[r_i], streams.geometry.values[s_i])
    pts = shapely.get_parts(shapely.get_parts(pts))
    pts = pts[shapely.get_type_id(pts) == 0]
    if len(pts) == 0:
        return None
    radius = span_ft * 0.3048 / 2 / metres_per_unit(roads.crs)
    zone = shapely.union_all(shapely.buffer(pts, radius, quad_segs=8))
    shapely.prepare(zone)
    return zone, len(pts)


class RoadNetwork:
    def __init__(self, roads, bridge=None, bridge_zone=None):
        mpu = metres_per_unit(roads.crs)
        lines = roads.geometry.values
        parts, part_of = shapely.get_parts(lines, return_index=True)
        pcoords, pidx = shapely.get_coordinates(parts, return_index=True)
        same = pidx[1:] == pidx[:-1]
        a, b = pcoords[:-1][same], pcoords[1:][same]
        road_of_edge = part_of[pidx[:-1][same]]
        grid = 0.5 / mpu
        keys = np.round(np.vstack([a, b]) / grid).astype(np.int64)
        uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
        inverse = inverse.ravel()
        u, v = inverse[: len(a)], inverse[len(a) :]
        length_m = np.hypot(*(b - a).T) * mpu
        keep = u != v
        self.u, self.v, self.w = u[keep], v[keep], length_m[keep]
        self.segments = shapely.linestrings(np.stack([a[keep], b[keep]], axis=1))
        self.road = road_of_edge[keep]
        self.n_roads = len(lines)
        self.on_bridge = np.zeros(len(self.u), bool) if bridge is None else np.asarray(bridge, bool)[self.road]
        self.bridge_zone = bridge_zone
        self.n = len(uniq)
        self.nodes = shapely.points(uniq * grid)
        self.tree = shapely.STRtree(self.nodes)
        self.mpu = mpu

    def blocked(self, extent, min_closure_ft=100.0):
        out = np.zeros(len(self.u), bool)
        if len(extent) == 0:
            return out
        hit = _hits(self.segments, extent) & ~self.on_bridge
        if not hit.any() or (min_closure_ft <= 0 and self.bridge_zone is None):
            return hit
        e_idx = np.flatnonzero(hit)
        tree = shapely.STRtree(extent.geometry.values)
        a, z = tree.query(self.segments[e_idx], predicate="intersects")
        pieces = shapely.intersection(self.segments[e_idx][a], extent.geometry.values[z])
        if self.bridge_zone is not None:
            near = shapely.intersects(pieces, self.bridge_zone)
            pieces[near] = shapely.difference(pieces[near], self.bridge_zone)
            keep = shapely.length(pieces) > 0
            a, pieces = a[keep], pieces[keep]
            wet = np.zeros(len(e_idx), bool)
            wet[a] = True
            hit[e_idx[~wet]] = False
            if min_closure_ft <= 0 or not hit.any():
                return hit
        road = self.road[e_idx][a]
        order = np.argsort(road, kind="stable")
        road, pieces = road[order], pieces[order]
        starts = np.flatnonzero(np.r_[True, road[1:] != road[:-1]])
        ends = np.r_[starts[1:], len(road)]
        need = min_closure_ft * 0.3048 / self.mpu
        grid = 0.001 / self.mpu
        closed_road = np.zeros(self.n_roads, bool)
        for s0, e0 in zip(starts, ends):
            if shapely.length(pieces[s0:e0]).sum() < need:
                continue
            merged = shapely.line_merge(shapely.union_all(pieces[s0:e0], grid_size=grid))
            if shapely.length(shapely.get_parts(merged)).max() >= need:
                closed_road[road[s0]] = True
        return hit & closed_road[self.road]

    def snap(self, points):
        if len(points) == 0 or self.n == 0:
            return np.full(len(points), -1)
        geoms = np.asarray(points)
        node = self.tree.nearest(geoms)
        dist = shapely.distance(geoms, self.nodes[node]) * self.mpu
        return np.where(dist <= SNAP_M, node, -1)

    def distance_to_nearest(self, sources, open_edges):
        sources = np.unique(sources[sources >= 0])
        if len(sources) == 0:
            return np.full(self.n, np.inf)
        u, v, w = self.u[open_edges], self.v[open_edges], self.w[open_edges]
        if len(u) == 0:
            dist = np.full(self.n, np.inf)
            dist[sources] = 0.0
            return dist
        try:
            from scipy.sparse import coo_matrix
            from scipy.sparse.csgraph import dijkstra
        except ImportError:
            return _dijkstra_heap(self.n, u, v, w, sources)
        lo, hi = np.minimum(u, v), np.maximum(u, v)
        order = np.lexsort((w, hi, lo))
        lo, hi, w = lo[order], hi[order], w[order]
        first = np.r_[True, (lo[1:] != lo[:-1]) | (hi[1:] != hi[:-1])]
        g = coo_matrix((w[first], (lo[first], hi[first])), shape=(self.n, self.n)).tocsr()
        return dijkstra(g, directed=False, indices=sources, min_only=True)


def _dijkstra_heap(n, u, v, w, sources):
    order = np.argsort(np.r_[u, v], kind="stable")
    frm, to, wt = np.r_[u, v][order], np.r_[v, u][order], np.r_[w, w][order]
    start = np.searchsorted(frm, np.arange(n + 1))
    dist = np.full(n, np.inf)
    heap = [(0.0, int(s)) for s in sources]
    for _, s in heap:
        dist[s] = 0.0
    heapq.heapify(heap)
    while heap:
        d, x = heapq.heappop(heap)
        if d > dist[x]:
            continue
        for k in range(start[x], start[x + 1]):
            nd = d + wt[k]
            y = to[k]
            if nd < dist[y]:
                dist[y] = nd
                heapq.heappush(heap, (nd, int(y)))
    return dist


def hospital_access(net, origins, hospitals, extents, events, min_closure_ft=100.0):
    o_node = net.snap(origins.geometry.values)
    h_node = net.snap(hospitals.geometry.values)
    all_open = np.ones(len(net.u), bool)

    def miles(dist_nodes):
        out = np.full(len(o_node), np.inf)
        ok = o_node >= 0
        out[ok] = dist_nodes[o_node[ok]] / M_PER_MILE
        return out

    result = {"base": miles(net.distance_to_nearest(h_node, all_open))}
    closed = {}
    for ev in events:
        flooded_h = _hits(hospitals.geometry.values, extents[ev.name])
        closed[ev.name] = int(flooded_h.sum())
        open_edges = ~net.blocked(extents[ev.name], min_closure_ft)
        result[ev.name] = miles(net.distance_to_nearest(np.where(flooded_h, -1, h_node), open_edges))
    result["unsnapped"] = int((o_node < 0).sum())
    return result, closed
