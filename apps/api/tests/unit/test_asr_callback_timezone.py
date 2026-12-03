import pytest
from vectoriis.modules.speech import pipeline

@pytest.mark.parametrize('timestamp',['2026-10-15T18:00:00+00:00','2026-10-16T01:00:00+07:00'])
def test_micro_day_and_tomorrow_are_vietnamese(monkeypatch,timestamp):
    from vectoriis.modules.speech import catalog
    monkeypatch.setattr(catalog,'get_products',lambda:())
    result=pipeline.finalize_segments([dict(start=0,end=1,text='mai gọi lại',speaker='C',role_source='declared_customer_micro')],'test',1,0,timestamp)
    assert result['call_date']=='2026-10-16'
    assert result['callback']['date']=='2026-10-17'
    assert result['callback']['confirmation_status']=='unconfirmed'

def test_naive_timestamp_is_rejected_by_both_entry_points():
    with pytest.raises(ValueError,match='timezone'):
        pipeline.finalize_segments([], 'test', 0, 0, '2026-10-16T01:00:00')
    with pytest.raises(ValueError,match='timezone'):
        pipeline.transcribe_file(None,'test',None,'2026-10-16T01:00:00')
