from datetime import datetime

from chat_analysis.metrics import compute
from chat_analysis.model import Message


def _m(i, author, h, mi):
    return Message(id=i, timestamp=datetime(2026, 12, 7, h, mi), author=author, text="x")


def test_reply_times_count_only_replies_to_the_other_person():
    msgs = [_m(1, "A", 10, 0), _m(2, "A", 10, 1), _m(3, "B", 10, 5), _m(4, "B", 10, 6),
            _m(5, "A", 10, 30), _m(6, "B", 10, 31), _m(7, "A", 13, 0), _m(8, "B", 13, 10)]
    per = compute(msgs)["per_author"]
    # B replies: 4 min (10:01 -> 10:05), 1 min, 10 min. B's own follow-up at 10:06 is ignored.
    assert per["B"]["median_reply_min"] == 4.0 and per["B"]["mean_reply_min"] == 5.0
    # A replies: 24 min (10:06 -> 10:30) and 149 min (10:31 -> 13:00). A's own follow-ups are ignored.
    assert per["A"]["median_reply_min"] == 86.5 and per["A"]["mean_reply_min"] == 86.5
