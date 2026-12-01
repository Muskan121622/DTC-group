import cv2
import numpy as np

from app.evidence import EvidenceStore


def test_snapshot_and_clip_are_saved_inside_evidence_root(tmp_path):
    store = EvidenceStore(tmp_path / "evidence")
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    frame[:] = (20, 80, 120)

    snapshot = store.save_snapshot("camera-1", "event-1", frame)
    payload = store.encode_jpeg(frame)
    clip = store.save_clip("camera-1", "event-1", [payload, payload], 5)

    assert store.resolve(snapshot).exists()
    assert store.resolve(clip).exists()
    assert cv2.imread(str(store.resolve(snapshot))) is not None


def test_evidence_path_traversal_is_rejected(tmp_path):
    store = EvidenceStore(tmp_path / "evidence")
    try:
        store.resolve("../outside.jpg")
    except ValueError:
        return
    raise AssertionError("Path traversal should be rejected")
