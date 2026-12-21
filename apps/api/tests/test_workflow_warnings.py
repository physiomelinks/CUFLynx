"""CA's warnings about a workflow stay with the request that asked for them."""
import threading
import warnings

import workflow_manager


def test_two_requests_at_once_do_not_record_each_others_warnings():
    first_in, second_in, first_warned = (threading.Event() for _ in range(3))
    recorded = {}

    def first():
        with workflow_manager._ca_warnings("always") as caught:
            first_in.set()
            second_in.wait(0.3)  # the second must be kept out until this one ends
            warnings.warn("about the first")
            first_warned.set()
        recorded["first"] = [str(w.message) for w in caught]

    def second():
        first_in.wait(5)
        with workflow_manager._ca_warnings("always") as caught:
            second_in.set()
            first_warned.wait(5)
            warnings.warn("about the second")
        recorded["second"] = [str(w.message) for w in caught]

    threads = [threading.Thread(target=f) for f in (first, second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert recorded == {"first": ["about the first"], "second": ["about the second"]}
