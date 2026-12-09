"""In-run prediction batch alignment for the existing PyTorch classifier.

Indexes identify positions in the loaded test input, not persistent database
row IDs. The pipeline is still responsible for preserving order within a
single call. Batch envelopes prevent multiprocessing result-order ambiguity.
"""


def indexed_prediction_batch(start, expected_count, predictions):
    if type(start) is not int or start < 0:
        raise ValueError("invalid prediction batch start")
    if type(expected_count) is not int or expected_count <= 0:
        raise ValueError("invalid prediction batch count")
    if not isinstance(predictions, list) or len(predictions) != expected_count:
        raise ValueError("PREDICTION_BATCH_COUNT_MISMATCH")
    return start, predictions


def restore_prediction_order(expected_spans, batches):
    """Require exactly one returned batch per expected contiguous span."""
    expected = {}
    offset = 0
    for start, count in expected_spans:
        if (type(start) is not int or start != offset
                or type(count) is not int or count <= 0):
            raise ValueError("invalid expected prediction spans")
        expected[start] = count
        offset += count
    received = {}
    for batch in batches:
        if not isinstance(batch, (tuple, list)) or len(batch) != 2:
            raise ValueError("invalid prediction batch envelope")
        start, predictions = batch
        if type(start) is not int or start not in expected or start in received:
            raise ValueError("PREDICTION_BATCH_ID_MISMATCH")
        indexed_prediction_batch(start, expected[start], predictions)
        received[start] = predictions
    if received.keys() != expected.keys():
        raise ValueError("PREDICTION_BATCH_MISSING")
    ordered = []
    for start in expected:
        ordered.extend(received[start])
    return ordered
