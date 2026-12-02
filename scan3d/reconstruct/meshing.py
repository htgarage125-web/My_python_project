"""点群 → メッシュ (Poisson 曲面再構成)。被写体の切り出し・床の除去も行う。"""

from __future__ import annotations

import numpy as np
import open3d as o3d
import trimesh

from ..log import log


def focus_point(centers: np.ndarray, dirs: np.ndarray) -> np.ndarray:
    """全カメラの視線(光軸)に最も近い点 = 撮影者が注目していた被写体の中心。"""
    A = np.zeros((3, 3))
    b = np.zeros(3)
    for c, d in zip(centers, dirs):
        P = np.eye(3) - np.outer(d, d)
        A += P
        b += P @ c
    return np.linalg.lstsq(A, b, rcond=None)[0]


def clean_cloud(pc: o3d.geometry.PointCloud, voxel: float) -> o3d.geometry.PointCloud:
    pc = pc.voxel_down_sample(voxel)
    pc, _ = pc.remove_statistical_outlier(nb_neighbors=20, std_ratio=2.0)
    return pc


def crop_object(
    pc: o3d.geometry.PointCloud, center: np.ndarray, radius: float, up: np.ndarray, remove_ground: bool = True,
) -> tuple[o3d.geometry.PointCloud, np.ndarray | None]:
    """被写体周辺だけを残し、床を除去する。(点群, 床の法線 or None) を返す。"""
    pts = np.asarray(pc.points)
    keep = np.linalg.norm(pts - center, axis=1) < radius
    pc = pc.select_by_index(np.where(keep)[0])
    floor_normal = None
    if remove_ground and len(pc.points) > 500:
        plane = find_floor(pc, center, up, dist=radius * 0.01)
        if plane is not None:
            n, d = plane
            p = np.asarray(pc.points)
            above = p @ n + d > radius * 0.03
            log.info("床面を検出して除去 (%d 点)", int((~above).sum()))
            pc = pc.select_by_index(np.where(above)[0])
            floor_normal = n
    return pc, floor_normal


def remove_small_clusters(pc: o3d.geometry.PointCloud, voxel: float, keep_ratio: float = 0.05) -> o3d.geometry.PointCloud:
    """被写体本体から離れた小さな点のかたまり (床の残り・誤対応) を取り除く。"""
    if len(pc.points) < 1000:
        return pc
    pc, _ = pc.remove_radius_outlier(nb_points=8, radius=voxel * 2.5)
    labels = np.asarray(pc.cluster_dbscan(eps=voxel * 2.5, min_points=8))
    if labels.max() < 0:
        return pc
    sizes = np.bincount(labels[labels >= 0])
    good = np.where(sizes >= sizes.max() * keep_ratio)[0]
    keep = np.isin(labels, good)
    log.info("点群のノイズ除去: %d 点を削除", int((~keep).sum()))
    return pc.select_by_index(np.where(keep)[0])


def find_floor(pc: o3d.geometry.PointCloud, center: np.ndarray, up: np.ndarray, dist: float, tries: int = 4):
    """上方向に垂直で、被写体中心より下にある平面 (机・床) を RANSAC で探す。(n, d) または None。"""
    rest = pc
    total = len(pc.points)
    for _ in range(tries):
        if len(rest.points) < 100:
            break
        plane, inliers = rest.segment_plane(distance_threshold=dist, ransac_n=3, num_iterations=2000)
        n, d = np.asarray(plane[:3], dtype=float), float(plane[3])
        norm = np.linalg.norm(n)
        n, d = n / norm, d / norm
        if n @ up < 0:
            n, d = -n, -d
        if n @ up > 0.9 and n @ center + d > 0 and len(inliers) > 0.02 * total:
            # 物体の天面などを床と誤認しないよう、平面より下に点がほとんど無いことを確認
            below = (np.asarray(pc.points) @ n + d < -dist * 3).mean()
            if below < 0.05:
                return n, d

        rest = rest.select_by_index(inliers, invert=True)
    return None


def poisson_mesh(pc: o3d.geometry.PointCloud, depth: int = 9, density_trim: float = 0.06) -> trimesh.Trimesh:
    if not pc.has_normals():
        pc.estimate_normals()
        pc.orient_normals_consistent_tangent_plane(15)
    log.info("メッシュ化: Poisson (depth=%d, 点数 %d)", depth, len(pc.points))
    mesh, density = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(pc, depth=depth, linear_fit=True)
    density = np.asarray(density)
    mesh.remove_vertices_by_mask(density < np.quantile(density, density_trim))
    bbox = pc.get_axis_aligned_bounding_box()
    bbox = bbox.scale(1.05, bbox.get_center())
    mesh = mesh.crop(bbox)
    mesh.remove_degenerate_triangles()
    mesh.remove_unreferenced_vertices()
    colors = np.asarray(mesh.vertex_colors) if mesh.has_vertex_colors() else None
    tm = trimesh.Trimesh(
        vertices=np.asarray(mesh.vertices), faces=np.asarray(mesh.triangles),
        vertex_colors=(np.clip(colors, 0, 1) * 255).astype(np.uint8) if colors is not None and len(colors) else None,
        process=False,
    )
    return tm
