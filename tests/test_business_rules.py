from datetime import datetime, timedelta, timezone
import pytest
from services.booking import calculate_amount, intervals_overlap

def test_calculate_amount_rounds_up_to_one_hour_minimum():
    start=datetime(2030,1,1,10,0,tzinfo=timezone.utc)
    end=start+timedelta(minutes=20)
    assert calculate_amount(150,start,end)==150.0

def test_calculate_amount_for_two_hours():
    start=datetime(2030,1,1,10,0,tzinfo=timezone.utc)
    assert calculate_amount(150,start,start+timedelta(hours=2))==300.0

def test_calculate_amount_rejects_invalid_interval():
    start=datetime(2030,1,1,10,0,tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        calculate_amount(150,start,start)

def test_intervals_overlap():
    start=datetime(2030,1,1,10,0,tzinfo=timezone.utc)
    assert intervals_overlap(start,start+timedelta(hours=2),start+timedelta(hours=1),start+timedelta(hours=3))
    assert not intervals_overlap(start,start+timedelta(hours=1),start+timedelta(hours=1),start+timedelta(hours=2))
