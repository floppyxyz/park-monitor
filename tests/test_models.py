"""Tests for the data model helpers."""

from custom_components.parking_payment_monitor.models import plate_key


def test_plate_key_normalizes_spelling() -> None:
    assert plate_key(" ko-ab 123 ") == "KOAB123"
    assert plate_key("KOAB123") == "KOAB123"
