"""
    Tests for the portal predicate sandbox (MYT-253).

    The unbounded predicate runs in a child process that is killed after a
    short timeout.
"""

import os
import subprocess
import sys

from ccai.timetravel.pod.safeexpression import PREDICATE_MAX_LENGTH
from ccai.timetravel.pod.safeexpression import UnsafeExpressionError
from ccai.timetravel.pod.safeexpression import evaluate_predicate
from ccai.timetravel.pod.safeexpression import validate_expression


def _is_rejected(expression: str) -> bool:
    rejected = False
    try:
        validate_expression(expression=expression)
    except UnsafeExpressionError:
        rejected = True
    return rejected


def test_predicate_evaluation_is_bounded() -> None:
    """
        MYT-253: '9**9**9**9' must be rejected, not hang the thread that enters
        the portal.
    """
    code = (
        "from ccai.timetravel.pod.safeexpression import evaluate_predicate\n"
        "try:\n"
        "    evaluate_predicate(expression='9**9**9**9', global_ns={}, local_ns={})\n"
        "except Exception as x:\n"
        "    print('rejected', type(x).__name__)\n"
    )
    try:
        completed = subprocess.run([sys.executable, "-B", "-c", code], env=dict(os.environ),
                                   capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
        raise AssertionError("evaluate_predicate('9**9**9**9') still running after 5 s")

    assert b"rejected UnsafeExpressionError" in completed.stdout, completed.stdout + completed.stderr

    return


def test_predicate_rejects_huge_repetition() -> None:
    """
        MYT-253: "'a' * 10**12" must be rejected by validation rather than
        attempting a terabyte allocation.
    """
    raised = False
    try:
        evaluate_predicate(expression="'a' * 10**12 == 1", global_ns={}, local_ns={})
    except UnsafeExpressionError:
        raised = True
    except MemoryError:
        raise AssertionError("predicate attempted a 1 TB allocation (MemoryError)")

    assert raised, "predicate with unbounded repetition was accepted"

    return


def test_predicate_length_is_capped() -> None:
    """
        MYT-253: a predicate longer than PREDICATE_MAX_LENGTH is rejected.
    """
    long_predicate = "x == 1 or " * (PREDICATE_MAX_LENGTH // 10) + "x == 2"

    assert len(long_predicate) > PREDICATE_MAX_LENGTH
    assert _is_rejected(long_predicate)
    assert not _is_rejected("user_id == 7 and request.method == 'GET'")

    return
