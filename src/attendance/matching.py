"""Cosine matching with per-student aggregation and unknown-person rejection."""

from __future__ import annotations

import numpy as np


class Gallery:
    def __init__(self, rows: list[dict]):
        self.names = {int(row["student_id"]): row["name"] for row in rows}
        self.ids = np.asarray([row["student_id"] for row in rows], dtype=np.int64)
        vectors = [np.frombuffer(row["embedding"], dtype=np.float32).copy() for row in rows]
        self.vectors = np.stack(vectors) if vectors else np.empty((0, 512), dtype=np.float32)
        if len(self.vectors):
            self.vectors /= np.maximum(np.linalg.norm(self.vectors, axis=1, keepdims=True), 1e-8)

    def match(
        self,
        embedding: np.ndarray,
        threshold: float,
        margin: float,
    ) -> tuple[int | None, str, float]:
        if not len(self.ids):
            return None, "Unknown", 0.0
        embedding = np.asarray(embedding, dtype=np.float32)
        norm = float(np.linalg.norm(embedding))
        if embedding.shape != (512,) or not np.isfinite(embedding).all() or norm <= 1e-8:
            return None, "Unknown", 0.0
        similarities = self.vectors @ (embedding / norm)
        # Collapse multiple templates before checking ambiguity between DIFFERENT students.
        scores = sorted(
            (
                (float(np.max(similarities[self.ids == student_id])), int(student_id))
                for student_id in np.unique(self.ids)
            ),
            reverse=True,
        )
        best_score, student_id = scores[0]
        ambiguous = len(scores) > 1 and best_score - scores[1][0] < margin
        if best_score < threshold or ambiguous:
            return None, "Unknown", best_score
        return student_id, self.names[student_id], best_score
