"""Unit tests for evidence-based vision confidence calibration.

The live human-review gate keys off valuation.confidence; these tests cover
only DetectedItem.confidence calibration (ranking/logging/future gating).
"""
from services.vision_service import calibrate_detection_confidence


def test_strong_cloud_vision_evidence_reaches_gate():
    score = calibrate_detection_confidence(
        "cloud_vision", api_score=0.80, brand="Sony", model="WH-1000XM4",
        text_span_count=3, has_bbox=True, category="Headphones")
    assert 0.85 <= score <= 0.95


def test_gemini_without_brand_or_model_stays_below_070():
    score = calibrate_detection_confidence("gemini", category="Electronics")
    assert 0.50 <= score < 0.70


def test_fallback_is_low():
    assert calibrate_detection_confidence("fallback") <= 0.45


def test_invalid_high_score_is_clamped():
    score = calibrate_detection_confidence(
        "cloud_vision", api_score=1.5, brand="Sony", model="X1",
        text_span_count=5, has_bbox=True, category="Electronics")
    assert score <= 0.95


def test_invalid_string_score_falls_back_safely():
    score = calibrate_detection_confidence("cloud_vision", api_score="high")
    assert 0.35 <= score <= 0.95


def test_scores_always_in_range():
    for source in ("cloud_vision", "gemini", "fallback", "unknown"):
        for api_score in (None, -1, 0, 0.5, 1, 2, "x"):
            score = calibrate_detection_confidence(source, api_score=api_score)
            assert 0.35 <= score <= 0.95
