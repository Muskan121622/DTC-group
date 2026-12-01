from vision.tracker import Detection, IoUTracker


def test_tracker_keeps_stable_id_for_overlapping_detections():
    tracker = IoUTracker(min_hits=1)
    first = tracker.update([Detection((0, 0, 50, 100), "person", 0.9)], 0.0)
    second = tracker.update([Detection((8, 0, 58, 100), "person", 0.92)], 0.25)

    assert first[0].id == second[0].id
    assert second[0].hits == 2


def test_tracker_drops_old_tracks_and_issues_a_new_id():
    tracker = IoUTracker(min_hits=1, max_age=2)
    first = tracker.update([Detection((0, 0, 50, 100), "person", 0.9)], 0.0)
    tracker.update([], 1.0)
    tracker.update([], 2.0)
    tracker.update([], 3.0)
    second = tracker.update([Detection((0, 0, 50, 100), "person", 0.9)], 4.0)

    assert second[0].id != first[0].id
